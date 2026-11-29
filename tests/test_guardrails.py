"""tests/test_guardrails.py — number post-check, OpenCity backoff, and Basic Auth tests."""
from __future__ import annotations

import io
import json
import os
import urllib.error
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import agent
from connectors import opencity
from main import app


def _make_msg(content=None, tool_calls=None):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tool_calls))]
    )


def _make_tc(name, args_dict, cid="call_1"):
    return SimpleNamespace(
        id=cid, function=SimpleNamespace(name=name, arguments=json.dumps(args_dict))
    )


def test_verify_numbers_against_tools():
    tc_log = [{
        "tool": "city_budget_overview",
        "args": {},
        "result": {"found": True, "corporations": [{"corporation": "GBA Total", "allocation_cr": 20216.0}]},
    }]
    ok, bad = agent._verify_numbers_against_tools("1. GBA Total is ₹20,216 Cr.", tc_log)
    assert ok and bad == []

    ok, bad = agent._verify_numbers_against_tools("GBA Total is ₹999 Cr.", tc_log)
    assert not ok and bad == ["999"]

    ok, bad = agent._verify_numbers_against_tools("The mayor was elected in 2024.", [])
    assert not ok and bad == ["2024"]

    ok, bad = agent._verify_numbers_against_tools(agent._OFF_TOPIC_REFUSAL, [])
    assert ok and bad == []


def test_openai_route_regenerates_then_falls_back(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    unpub_obs = {
        "found": False,
        "published": False,
        "corporations": [],
        "message": "No verified budget data published yet.",
    }
    with patch("agent.call_tool", return_value=unpub_obs):
        fake_client = MagicMock()
        fake_client.chat.completions.create.side_effect = [
            _make_msg(tool_calls=[_make_tc("city_budget_overview", {})]),
            _make_msg(content="Total is ₹999 Cr."),
            _make_msg(content="Still ₹888 Cr."),
        ]
        with patch("openai.OpenAI", return_value=fake_client):
            _, ans, _ = agent._openai_route("budget?")
            assert "999" not in ans and "888" not in ans
            assert "No verified budget data" in ans


def test_opencity_exponential_backoff_on_429():
    calls = []

    class FakeResp:
        def __init__(self, data): self._d = data
        def read(self): return self._d
        def __enter__(self): return self
        def __exit__(self, *a): pass

    def fake_urlopen(req, timeout=20):
        calls.append(req.get_header("User-agent"))
        if len(calls) < 3:
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, io.BytesIO(b""))
        return FakeResp(b'{"success": true}')

    with patch("urllib.request.urlopen", side_effect=fake_urlopen), patch("time.sleep"):
        out = opencity._http_get("https://example.com", max_retries=3, backoff_base=0.01)
        assert out == b'{"success": true}'
        assert len(calls) == 3


def test_basic_auth_on_ingest_and_review(monkeypatch):
    monkeypatch.setenv("ADMIN_USER", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "testpass123")
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/provenance").status_code == 200
    assert client.get("/ingest").status_code == 401
    assert client.get("/review").status_code == 401
    assert client.get("/ingest", auth=("admin", "wrong")).status_code == 401
    assert client.get("/ingest", auth=("admin", "testpass123")).status_code == 200
    assert client.get("/review", auth=("admin", "testpass123")).status_code == 200
