"""Run Saathi's Vault UI locally with a temporary profile and free OpenRouter extraction."""

import getpass
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import uvicorn

from saathi.api.server import create_app
from saathi.config import ROOT_DIR, default_workers
from saathi.models import FieldDefinition, RawVisionPageResponse
from saathi.vault.provider import LocalVaultProvider
from saathi.vault.store import InMemoryKeyProvider
from saathi.workers.router import VisionExtractionError
from tools.openrouter_vault_smoke import CompletionError, DEFAULT_MODEL, ENDPOINT, is_free_model, openrouter_page_request, parse_completion


class OpenRouterDocumentVision:
    document_provider = DEFAULT_MODEL

    def __init__(self, api_key: str, model: str):
        if not is_free_model(model):
            raise ValueError("Choose openrouter/free or a model ID ending in :free.")
        self.model = model
        self._api_key = api_key

    async def extract_document_page(
        self, page_image_b64: str, field_definitions: Sequence[FieldDefinition], *, timeout_s: float
    ) -> RawVisionPageResponse:
        payload = openrouter_page_request(self.model, page_image_b64, field_definitions)
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                for attempt in range(2):
                    response = await client.post(
                        ENDPOINT, json=payload, headers={"Authorization": f"Bearer {self._api_key}"}
                    )
                    if response.status_code != 200:
                        break
                    try:
                        return parse_completion(response)
                    except CompletionError as exc:
                        if exc.code not in {"output_limit", "invalid_json", "invalid_schema", "empty_content"}:
                            raise VisionExtractionError(str(exc), code=exc.code) from None
                        if attempt:
                            raise VisionExtractionError(
                                f"{exc} Two attempts failed. Try a different free vision model.", code=exc.code
                            ) from None
                        payload["max_tokens"] = 8192
                        payload["messages"][0]["content"][0]["text"] += (
                            '\nReturn only {"candidates": [...]} with short evidence excerpts. '
                            'Use {"candidates": []} if there are no visible profile facts.'
                        )
        except httpx.TimeoutException:
            raise VisionExtractionError("OpenRouter timed out. Retry failed pages.", code="timeout") from None
        except httpx.HTTPError:
            raise VisionExtractionError("Could not reach OpenRouter.", code="host_unreachable") from None
        hints = {
            401: "Check the API key used to start this demo.",
            402: "Check your key and free account limits.",
            404: "No compatible free vision endpoint is available. Retry later.",
            429: "The free endpoint is rate-limited. Retry later.",
        }
        hint = hints.get(response.status_code, "The provider could not complete this page.")
        raise VisionExtractionError(f"OpenRouter HTTP {response.status_code}. {hint}", code="worker_error")


def demo_app(api_key: str, directory: Path, model: str = DEFAULT_MODEL):
    vault = LocalVaultProvider(
        router=OpenRouterDocumentVision(api_key, model), profile_path=directory / "profile.enc",
        key_provider=InMemoryKeyProvider(),
    )
    app = create_app(vault_provider=vault, workers=default_workers(), worker_settings_path=directory / "workers.json")
    app.state.orchestrator.base_server_url = "http://127.0.0.1:8011"
    return app


def main() -> int:
    if not (ROOT_DIR / "frontend/dist/index.html").is_file():
        print("Build the UI first with npm --prefix frontend run build.", file=sys.stderr)
        return 2
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key and sys.stdin.isatty():
        key = getpass.getpass("OpenRouter API key (hidden): ").strip()
    if not key:
        print("Enter an OpenRouter key in a terminal or set OPENROUTER_API_KEY.", file=sys.stderr)
        return 2
    model = DEFAULT_MODEL
    if sys.stdin.isatty():
        while True:
            try:
                model = input(f"OpenRouter vision model [{DEFAULT_MODEL}]: ").strip() or DEFAULT_MODEL
            except (EOFError, KeyboardInterrupt):
                return 2
            if is_free_model(model):
                break
            print("Choose openrouter/free or a free vision model ID ending in :free.", file=sys.stderr)
    os.environ["SAATHI_PORTAL_URL"] = "/sim-portal"
    with TemporaryDirectory(prefix="saathi-vault-demo-") as directory:
        print(f"Document extraction model: {model}")
        print("Open http://127.0.0.1:8011 and choose Vault. Upload synthetic files only.", flush=True)
        uvicorn.run(demo_app(key, Path(directory), model), host="127.0.0.1", port=8011, access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
