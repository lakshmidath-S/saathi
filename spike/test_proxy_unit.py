"""Offline unit checks for T1.1 recording_proxy.py and common.py (no browser/LLM required)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from pydantic_ai.messages import ToolCallPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.function import AgentInfo, FunctionModel

from browser_use import Agent
from spike.common import (
    VERIFIED_REPL_HELPERS,
    build_browser,
    build_llm,
    build_scripted_model,
    default_judge_flag,
    is_scripted_mode,
)
from spike.recording_proxy import (
    ProxyConfig,
    _RunningServer,
    create_mock_upstream_app,
    create_proxy_app,
    format_log_summary,
    inspect_request_payload,
    join_upstream_url,
    parse_canaries_env,
)


class RecordingProxyUnitTests(unittest.TestCase):
    def test_join_upstream_url_avoids_duplicate_v1(self) -> None:
        self.assertEqual(
            join_upstream_url("http://127.0.0.1:11434/v1", "/v1/chat/completions"),
            "http://127.0.0.1:11434/v1/chat/completions",
        )
        self.assertEqual(
            join_upstream_url("http://127.0.0.1:11434", "/v1/chat/completions", "a=1"),
            "http://127.0.0.1:11434/v1/chat/completions?a=1",
        )
        self.assertEqual(
            join_upstream_url("http://127.0.0.1:11434/v1/", "/models"),
            "http://127.0.0.1:11434/v1/models",
        )

    def test_inspect_request_payload_roles_images_canaries(self) -> None:
        body = json.dumps(
            {
                "model": "qwen3:14b",
                "messages": [
                    {"role": "system", "content": "sys"},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "hello SECRET_VAL_123"},
                            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,abc"}},
                        ],
                    },
                ],
            }
        ).encode("utf-8")
        meta = inspect_request_payload(body, {"can_secret": "SECRET_VAL_123", "other": "NOPE"})
        self.assertEqual(meta["model"], "qwen3:14b")
        self.assertEqual(meta["message_roles"], ["system", "user"])
        self.assertTrue(meta["has_images"])
        self.assertEqual(meta["image_count"], 1)
        self.assertTrue(meta["canary_hit"])
        self.assertEqual(meta["canary_matches"], ["can_secret"])

    def test_parse_canaries_env(self) -> None:
        self.assertEqual(
            parse_canaries_env("email=a@b.test, token_only"),
            {"email": "a@b.test", "canary_1": "token_only"},
        )

    def test_proxy_forwards_to_mock_and_redacts_secrets_in_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "proxy.jsonl"
            mock_srv = _RunningServer(create_mock_upstream_app(target_url="http://127.0.0.1:8000/sim-portal"))
            upstream_base = mock_srv.start()
            cfg = ProxyConfig(
                upstream_url=f"{upstream_base}/v1",
                log_path=log_path,
                canaries={"pii": "CANARY_SECRET_XYZ"},
            )
            proxy_srv = _RunningServer(create_proxy_app(cfg))
            proxy_base = proxy_srv.start()
            try:
                resp = httpx.post(
                    f"{proxy_base}/v1/chat/completions",
                    headers={"Authorization": "Bearer super-secret-key-999"},
                    json={
                        "model": "qwen3:14b",
                        "messages": [{"role": "user", "content": "Check CANARY_SECRET_XYZ"}],
                    },
                    timeout=10.0,
                )
                self.assertEqual(resp.status_code, 200)
                data = resp.json()
                self.assertIn("choices", data)

                raw_log = log_path.read_text(encoding="utf-8")
                self.assertNotIn("CANARY_SECRET_XYZ", raw_log)
                self.assertNotIn("super-secret-key-999", raw_log)
                entries = [json.loads(line) for line in raw_log.splitlines() if line.strip()]
                self.assertEqual(len(entries), 1)
                self.assertEqual(entries[0]["canary_matches"], ["pii"])
                self.assertEqual(entries[0]["response_status"], 200)
                self.assertIn("pii", format_log_summary(log_path))
            finally:
                proxy_srv.stop()
                mock_srv.stop()

    def test_common_builders_and_telemetry_flag(self) -> None:
        self.assertEqual(os.environ.get("ANONYMIZED_TELEMETRY"), "false")
        with patch.dict(
            os.environ,
            {
                "SPIKE_MODEL": "",
                "SPIKE_LLM_BASE_URL": "http://127.0.0.1:11434/v1",
                "SPIKE_LLM_MODEL": "qwen3:14b",
                "SPIKE_LLM_API_KEY": "ollama",
            },
            clear=False,
        ):
            llm = build_llm(proxy_base_url="http://127.0.0.1:8787/v1")
            self.assertEqual(llm.model, "qwen3:14b")
            self.assertEqual(llm.base_url, "http://127.0.0.1:8787/v1")

        b_local = build_browser(allowed_domains=["127.0.0.1"])
        self.assertEqual(b_local.kind, "chromium")
        b_cdp = build_browser(cdp_url="http://127.0.0.1:9222", keep_alive=True)
        self.assertEqual(b_cdp.kind, "cdp")
        self.assertTrue(b_cdp.keep_alive)

    def test_scripted_model_mode_and_repl_helpers(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SPIKE_MODEL", None)
            self.assertFalse(is_scripted_mode())
            self.assertTrue(default_judge_flag())

        with patch.dict(os.environ, {"SPIKE_MODEL": "scripted"}, clear=False):
            self.assertTrue(is_scripted_mode())
            self.assertFalse(default_judge_flag())
            llm = build_llm(
                scripted_turns=[
                    ("python", {"code": "print(page_info())"}),
                    ("finish", {"success": True, "result": "ok"}),
                ]
            )
            self.assertIsInstance(llm, FunctionModel)
            agent = Agent(
                task="scripted test",
                llm=llm,
                browser=build_browser(cdp_url="http://127.0.0.1:9222"),
                judge=default_judge_flag(),
            )
            self.assertIs(agent.llm, llm)
            self.assertFalse(agent.judge)

        model, seen = build_scripted_model(
            ("python", {"code": "x = 1"}),
            [("python", {"code": "y = 2"}), ("python", {"code": "z = 3"})],
            lambda msgs, _info: ("finish", {"success": True, "result": str(len(msgs))}),
        )
        dummy_info = AgentInfo(
            function_tools=[],
            allow_text_output=True,
            output_tools=[],
            model_settings={},
            model_request_parameters=ModelRequestParameters(),
            instructions=None,
        )
        r1 = model.function([], dummy_info)
        r2 = model.function(["m1"], dummy_info)
        r3 = model.function(["m1", "m2"], dummy_info)
        self.assertEqual(len(seen), 3)
        self.assertIsInstance(r1.parts[0], ToolCallPart)
        self.assertEqual(r1.parts[0].tool_name, "python")
        self.assertEqual(len(r2.parts), 2)
        self.assertEqual(r3.parts[0].tool_name, "finish")
        with self.assertRaises(AssertionError):
            model.function(["extra"], dummy_info)

        self.assertIn("page_info", VERIFIED_REPL_HELPERS)
        self.assertIn("goto_url", VERIFIED_REPL_HELPERS)
        self.assertIn("fill_input", VERIFIED_REPL_HELPERS)
        self.assertIn("screenshot", VERIFIED_REPL_HELPERS)
        self.assertIn("checkpoint", VERIFIED_REPL_HELPERS)
        self.assertNotIn("title", VERIFIED_REPL_HELPERS)
        self.assertNotIn("report_run", VERIFIED_REPL_HELPERS)


if __name__ == "__main__":
    unittest.main()
