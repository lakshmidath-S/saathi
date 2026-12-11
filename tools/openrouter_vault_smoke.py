"""Rehearse Saathi's document extraction with one generated synthetic image."""

from __future__ import annotations

import argparse
import getpass
import io
import json
import re
import os
import sys
import time

import httpx
from PIL import Image, ImageDraw
from pydantic import ValidationError

from saathi.models import RawVisionPageResponse
from saathi.vault.documents import DocumentLimits
from saathi.vault.extraction import validate_page_candidates
from saathi.vault.pages import prepare_document_pages
from saathi.vault.registry import FieldRegistry
from saathi.workers.router import DOCUMENT_EXTRACTION_SCHEMA, document_extraction_prompt

ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "openrouter/free"
EXPECTED = {"full_name": "SAATHI TEST HOLDER", "pincode": "001234"}


def is_free_model(model: str) -> bool:
    return model == DEFAULT_MODEL or model.endswith(":free")


def synthetic_request(model: str) -> dict:
    """Prepare the built-in page with Saathi's normal renderer and definitions."""
    with Image.new("RGB", (230, 80), "white") as document:
        draw = ImageDraw.Draw(document)
        draw.text((10, 14), f"Applicant Name: {EXPECTED['full_name']}", fill="black")
        draw.text((10, 44), f"PIN Code: {EXPECTED['pincode']}", fill="black")
        with document.resize((920, 320), Image.Resampling.LANCZOS) as enlarged:
            encoded = io.BytesIO()
            enlarged.save(encoded, format="PDF")
    _, (page,) = prepare_document_pages(
        encoded.getvalue(), display_name="synthetic.pdf", reported_mime="application/pdf", limits=DocumentLimits()
    )
    return openrouter_page_request(model, page.vision_image_b64, FieldRegistry().list_definitions())


def openrouter_page_request(model, image_b64, definitions) -> dict:
    return {
        "model": model,
        "temperature": 0,
        "stream": False,
        "max_tokens": 4096,
        "provider": {"require_parameters": True},
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "document_extraction", "strict": True, "schema": DOCUMENT_EXTRACTION_SCHEMA},
        },
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": document_extraction_prompt(definitions)},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
            ],
        }],
    }


class CompletionError(ValueError):
    """Safe to display. Messages never contain model output or page values."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def parse_completion(response: httpx.Response) -> RawVisionPageResponse:
    try:
        body = response.json()
    except ValueError:
        raise CompletionError("invalid_envelope", "OpenRouter returned a non-JSON HTTP response.") from None
    if not isinstance(body, dict) or body.get("error"):
        raise CompletionError("provider_error", "OpenRouter reported an upstream provider error.")
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise CompletionError("no_choice", "OpenRouter returned no completion for this page.")
    choice = choices[0]
    message = choice.get("message")
    reason = choice.get("finish_reason")
    if reason == "content_filter" or (isinstance(message, dict) and message.get("refusal")):
        raise CompletionError("refused", "The hosted model declined to extract this page.")
    if reason == "length":
        raise CompletionError("output_limit", "The hosted model reached its output limit before finishing the page.")
    if reason != "stop":
        raise CompletionError("incomplete", "The hosted model stopped without a completed answer.")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, list) and all(isinstance(p, dict) and p.get("type") == "text"
                                         and isinstance(p.get("text"), str) for p in content):
        content = "".join(p["text"] for p in content)
    if not isinstance(content, str) or not content.strip():
        raise CompletionError("empty_content", "The hosted model returned no extraction text.")
    content = content.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", content, re.IGNORECASE | re.DOTALL)
    if fenced:
        content = fenced.group(1)
    try:
        data = json.loads(content)
    except (ValueError, RecursionError):
        raise CompletionError("invalid_json", "The hosted model returned malformed JSON for this page.") from None
    try:
        return RawVisionPageResponse.model_validate(data)
    except ValidationError:
        raise CompletionError("invalid_schema", "The hosted model returned JSON with missing or invalid extraction fields.") from None


def evaluate(response: httpx.Response) -> tuple[int, int, int, int]:
    """Compare the validated page proposals with the printed answer key."""
    raw = parse_completion(response)
    candidates = validate_page_candidates(
        raw, doc_id="fixture", display_name="synthetic.pdf", page_number=1, registry=FieldRegistry()
    )
    seen = {c.target_key for c in candidates if c.target_key in EXPECTED}
    correct = {
        c.target_key for c in candidates
        if c.target_key in EXPECTED and c.value == EXPECTED[c.target_key] and not c.requires_edit
    }
    # Count duplicates, unexpected fields and filtered proposals as extra.
    return len(correct), len(seen - correct), len(EXPECTED) - len(seen), len(raw.candidates) - len(seen)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="Render and prepare the fixture offline.")
    mode.add_argument("--live", action="store_true", help="Send the synthetic page once to a free OpenRouter model.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Use openrouter/free (default) or an explicit :free vision model.")
    args = parser.parse_args(argv)
    if not is_free_model(args.model):
        parser.error("Use openrouter/free or a model ID ending in :free for this rehearsal.")
    payload = synthetic_request(args.model)
    if args.dry_run:
        print("Dry run complete. Prepared 1 synthetic page and the extraction schema. Requests sent: 0.")
        return 0

    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key and sys.stdin.isatty():
        try:
            key = getpass.getpass("OpenRouter API key (hidden): ").strip()
        except (EOFError, KeyboardInterrupt):
            return 2
    if not key:
        print("A live run needs OPENROUTER_API_KEY or a key entered at the terminal prompt.", file=sys.stderr)
        return 2

    start = time.monotonic()
    try:
        response = httpx.post(
            ENDPOINT, headers={"Authorization": f"Bearer {key}"}, json=payload, timeout=90.0, follow_redirects=False
        )
    except (httpx.HTTPError, UnicodeError):
        print("OpenRouter transport failed. Check connectivity and the API key format.", file=sys.stderr)
        return 2
    if response.status_code != 200:
        hints = {
            401: "Check the API key.",
            402: "The free request was refused. Check the key's account balance and limits in OpenRouter.",
            404: "No matching free endpoint was found for this image and JSON schema. Try again later.",
            429: "The free endpoint or account is rate-limited. Retry after the limit resets.",
        }
        hint = hints.get(response.status_code, "Request unsuccessful.")
        print(f"OpenRouter HTTP {response.status_code}. {hint}", file=sys.stderr)
        return 2
    try:
        correct, wrong, missing, extra = evaluate(response)
    except CompletionError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    passed = correct == len(EXPECTED) and extra == 0
    print(f"Hosted synthetic extraction {'PASS' if passed else 'FAIL'}. "
          f"Correct {correct}/{len(EXPECTED)}, wrong {wrong}, missing {missing}, extra {extra}. "
          f"Request time {time.monotonic() - start:.2f}s.")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
