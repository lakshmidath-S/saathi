"""Offline tests of the optional, synthetic-only hosted vision rehearsal."""

import base64
import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import httpx

from saathi.vault.registry import FieldRegistry
from saathi.workers.router import DOCUMENT_EXTRACTION_SCHEMA, document_extraction_prompt
from tools import openrouter_vault_smoke as smoke


def proposal(key, value):
    return {"key": key, "value": value, "source_label": key, "evidence": f"{key} {value}"}


def completion(candidates):
    content = json.dumps({"candidates": candidates})
    return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": content}}]})


class OpenRouterSmokeTests(unittest.TestCase):
    def test_dry_run_prepares_locally_without_request_or_key(self):
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), patch.object(httpx, "post") as post, \
             patch("getpass.getpass") as secret, redirect_stdout(output):
            self.assertEqual(smoke.main(["--dry-run"]), 0)
        post.assert_not_called()
        secret.assert_not_called()
        self.assertIn("Requests sent: 0", output.getvalue())

    def test_live_uses_shared_contract_and_checks_answers(self):
        output = io.StringIO()
        response = completion([proposal(key, value) for key, value in smoke.EXPECTED.items()])
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "SYNTHETIC-KEY"}), \
             patch.object(httpx, "post", return_value=response) as post, redirect_stdout(output):
            self.assertEqual(smoke.main(["--live"]), 0)
        post.assert_called_once()
        url, = post.call_args.args
        args = post.call_args.kwargs
        self.assertEqual(url, "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(args["headers"], {"Authorization": "Bearer SYNTHETIC-KEY"})
        self.assertFalse(args["follow_redirects"])
        payload = args["json"]
        self.assertEqual(payload["model"], "openrouter/free")
        self.assertTrue(payload["provider"]["require_parameters"])
        self.assertEqual(payload["response_format"]["json_schema"]["schema"], DOCUMENT_EXTRACTION_SCHEMA)
        instruction, image = payload["messages"][0]["content"]
        self.assertEqual(instruction["text"], document_extraction_prompt(FieldRegistry().list_definitions()))
        self.assertNotIn(smoke.EXPECTED["full_name"], instruction["text"])
        prefix, b64 = image["image_url"]["url"].split(",", 1)
        self.assertEqual(prefix, "data:image/png;base64")
        self.assertTrue(base64.b64decode(b64, validate=True).startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn("Correct 2/2", output.getvalue())
        self.assertNotIn("SYNTHETIC-KEY", output.getvalue())
        self.assertNotIn(smoke.EXPECTED["pincode"], output.getvalue())

    def test_live_distinguishes_missing_wrong_and_extra_values(self):
        cases = [
            ([proposal("pincode", "1234")], "Correct 0/2, wrong 1, missing 1, extra 0"),
            ([proposal(k, v) for k, v in smoke.EXPECTED.items()] + [proposal("gender", "Fixture")],
             "Correct 2/2, wrong 0, missing 0, extra 1"),
        ]
        for items, counts in cases:
            with self.subTest(counts), patch.dict(os.environ, {"OPENROUTER_API_KEY": "FIXTURE"}), \
                 patch.object(httpx, "post", return_value=completion(items)), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(smoke.main(["--live"]), 1)
                self.assertIn(counts, output.getvalue())

    def test_provider_errors_and_invalid_content_are_redacted(self):
        marker = "PRIVATE ERROR BODY"
        responses = [
            httpx.Response(401, text=marker),
            httpx.Response(200, json={"choices": []}),
            httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": marker}}]}),
            httpx.Response(200, json={"choices": [{"finish_reason": "length", "message": {"content": "{}"}}]}),
        ]
        for response in responses:
            with self.subTest(response), patch.dict(os.environ, {"OPENROUTER_API_KEY": "SECRET-CANARY"}), \
                 patch.object(httpx, "post", return_value=response) as post, redirect_stderr(io.StringIO()) as error:
                self.assertEqual(smoke.main(["--live"]), 2)
                post.assert_called_once()
                self.assertNotIn(marker, error.getvalue())
                self.assertNotIn("SECRET-CANARY", error.getvalue())

    def test_missing_key_and_arbitrary_inputs_cannot_send_requests(self):
        with patch.dict(os.environ, {}, clear=True), patch("sys.stdin.isatty", return_value=False), \
             patch.object(httpx, "post") as post, redirect_stderr(io.StringIO()):
            self.assertEqual(smoke.main(["--live"]), 2)
            for args in ([], ["--live", "--dry-run"], ["--live", "some-file.pdf"],
                         ["--live", "--model", "qwen/qwen3-vl-8b-instruct"]):
                with self.subTest(args), self.assertRaises(SystemExit):
                    smoke.main(args)
            post.assert_not_called()


class DemoIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_demo_settings_and_auth_errors_stay_in_demo(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import AsyncMock
        from tools.openrouter_vault_demo import demo_app
        from saathi.workers.router import VisionExtractionError

        with TemporaryDirectory() as tmp:
            app = demo_app("sample-test-key", Path(tmp), "fixture/vision:free")
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    snapshot = (await client.get("/api/vault")).json()
                    self.assertEqual(snapshot["document_provider"], "openrouter/free")
                    self.assertNotIn("sample-test-key", str(snapshot))
                    response = await client.put("/api/workers/machine-2", json={"enabled": False})
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue((Path(tmp) / "workers.json").is_file())
                with patch.object(httpx.AsyncClient, "post", new_callable=AsyncMock) as post:
                    post.return_value = httpx.Response(429, text="PRIVATE UPSTREAM ERROR")
                    router = app.state.vault.extractor.router
                    with self.assertRaises(VisionExtractionError) as caught:
                        await router.extract_document_page("testpage", [], timeout_s=1)
                    self.assertIn("429", str(caught.exception))
                    self.assertNotIn("PRIVATE", str(caught.exception))
                    post.assert_awaited_once()
                    self.assertEqual(post.await_args.kwargs["json"]["model"], "fixture/vision:free")


class DemoModelPromptTests(unittest.TestCase):
    def test_interactive_demo_passes_selected_free_model_to_server(self):
        from tools import openrouter_vault_demo as demo

        for entries, expected in [([""], "openrouter/free"), (["paid/model", "fixture/vision:free"], "fixture/vision:free")]:
            with self.subTest(entries=entries), patch.dict(os.environ, {"OPENROUTER_API_KEY": "fixture"}), \
                 patch("sys.stdin.isatty", return_value=True), patch("builtins.input", side_effect=entries) as prompt, \
                 patch.object(demo, "demo_app") as build, patch.object(demo.uvicorn, "run"), \
                 redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(demo.main(), 0)
                self.assertEqual(prompt.call_count, len(entries))
                self.assertEqual(build.call_args.args[2], expected)

    def test_lab_uses_ollama_even_with_openrouter_key(self):
        from saathi.api.server import create_app
        from saathi.config import default_workers
        from saathi.workers.router import WorkerRouter

        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "fixture"}):
            lab = create_app(workers=default_workers())
            vision = lab.state.vault.extractor.router
            self.assertIsInstance(vision, WorkerRouter)
            self.assertEqual(vision.document_provider, "ollama")


class CompletionHandlingTests(unittest.TestCase):
    def test_complete_wrapped_json_and_text_parts_still_require_the_extraction_schema(self):
        payload = {"candidates": [proposal("pincode", "001234")]}
        fence = chr(96) * 3
        for content in [f"{fence}json\n{json.dumps(payload)}\n{fence}",
                        [{"type": "text", "text": json.dumps(payload)}]]:
            response = httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": content}}]})
            self.assertEqual(smoke.parse_completion(response).candidates[0].value, "001234")
        self.assertEqual(smoke.parse_completion(completion([])).candidates, [])

    def test_errors_identify_stage_and_never_echo_model_content(self):
        marker = "PRIVATE-CANARY"
        cases = [
            ({"error": {"message": marker}}, "provider_error"),
            ({"choices": []}, "no_choice"),
        ]
        for reason, msg, code in [
            ("length", {"content": marker}, "output_limit"),
            ("content_filter", {"content": marker}, "refused"),
            ("stop", {"refusal": marker}, "refused"),
            ("stop", {"content": ""}, "empty_content"),
            ("stop", {"content": marker}, "invalid_json"),
            ("stop", {"content": "{}"}, "invalid_schema"),
            ("stop", {"content": json.dumps({"candidates": [{"key": marker}]})}, "invalid_schema"),
        ]:
            cases.append(({"choices": [{"finish_reason": reason, "message": msg}]}, code))
        for body, code in cases:
            with self.subTest(code=code), self.assertRaises(smoke.CompletionError) as caught:
                smoke.parse_completion(httpx.Response(200, json=body))
            self.assertEqual(caught.exception.code, code)
            self.assertNotIn(marker, str(caught.exception))


class RetryHandlingTests(unittest.IsolatedAsyncioTestCase):
    async def test_demo_bounds_retries_and_preserves_explicit_refusals(self):
        from unittest.mock import AsyncMock
        from tools.openrouter_vault_demo import OpenRouterDocumentVision
        from saathi.workers.router import VisionExtractionError

        router = OpenRouterDocumentVision("fixture-key", "openrouter/free")
        for reason, code, attempts in [("stop", "invalid_json", 2), ("content_filter", "refused", 1)]:
            response = httpx.Response(200, json={"choices": [{"finish_reason": reason, "message": {"content": "CANARY"}}]})
            with self.subTest(reason=reason), patch.object(httpx.AsyncClient, "post", new_callable=AsyncMock) as post:
                post.return_value = response
                with self.assertRaises(VisionExtractionError) as caught:
                    await router.extract_document_page("fixture-page", [], timeout_s=5)
                self.assertEqual(caught.exception.code, code)
                self.assertNotIn("CANARY", str(caught.exception))
                self.assertEqual(post.await_count, attempts)
