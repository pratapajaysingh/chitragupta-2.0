"""Exercise the held-out command with an in-process provider response."""
from contextlib import asynccontextmanager
import json
import os
import sys

from openai.resources.chat.completions import AsyncCompletions
from openai.types.chat import ChatCompletion

from app import llm
from scripts import benchmark_semantics


def test_held_out_cli_budget_covers_every_frozen_case(monkeypatch, tmp_path):
    @asynccontextmanager
    async def local_slot(key):
        yield

    async def respond(self, **kwargs):
        return ChatCompletion.model_validate({
            "id": "test", "created": 0, "model": "test", "object": "chat.completion",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": '{"items":[],"assessments":[]}',
            }}],
        })

    # The CLI writes process settings. Give this invocation its own environment.
    monkeypatch.setattr(os, "environ", {
        **os.environ, "LLM_BASE_URL": "http://127.0.0.1:1/v1", "LLM_MODEL": "test",
        "LLM_API_KEY": "test", "JWT_SECRET": "test", "MASTER_KEY": "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=",
    })
    monkeypatch.setattr(llm, "_slot", local_slot)
    monkeypatch.setattr(AsyncCompletions, "create", respond)
    output, log = tmp_path / "results.json", tmp_path / "calls.jsonl"
    monkeypatch.setattr(sys, "argv", [
        "benchmark_semantics", "--cohort", "held-out", "--output", str(output), "--call-log", str(log),
    ])

    benchmark_semantics.main()

    result = json.loads(output.read_text())
    calls = result["calls"]
    assert len(calls) == result["request_limit"] == 19
    assert result["successful_calls"] == 19 and result["halt"] is None
    sent = [case_id for call in calls for case_id in call["case_ids"]]
    labelled = [case["id"] for section in (
        "contexts", "withheld_window_replay", "comparisons", "written_to_media",
    ) for case in result[section]]
    assert sorted(sent) == sorted(labelled)
    records = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(records) == 2 * len(calls)
