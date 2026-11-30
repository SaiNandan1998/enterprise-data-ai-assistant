"""Self-correction loop with a scripted LLM: first answer is broken, second is fixed."""

from assistant.config import get_settings
from assistant.llm.base import LLMClient, LLMResponse
from assistant.observability.tracing import Trace
from assistant.sql.semantic import load_semantic_model
from assistant.sql.text_to_sql import FewShotRetriever, TextToSQL, extract_sql
from assistant.sql.warehouse import Warehouse


class ScriptedLLM(LLMClient):
    name = "scripted"

    def __init__(self, replies):
        self.replies, self.prompts = list(replies), []

    def complete(self, system, user, **kw):
        self.prompts.append(user)
        return LLMResponse(self.replies.pop(0), "scripted", 10, 5)


def make(llm):
    s = get_settings()
    return TextToSQL(
        llm, Warehouse(s.duckdb_path), load_semantic_model(s.semantic_model_path), FewShotRetriever(s.few_shots_path)
    )


def test_extract_sql_from_fence():
    assert extract_sql("Here:\n```sql\nSELECT 1\n```") == "SELECT 1"


def test_self_corrects_after_execution_error():
    llm = ScriptedLLM(
        [
            "```sql\nSELECT nonexistent_col FROM marts.dim_accounts\n```",
            "```sql\nSELECT COUNT(*) AS n FROM marts.dim_accounts\n```",
        ]
    )
    out = make(llm).run("how many accounts?", Trace("q"))
    assert out.error is None and out.result.rows[0][0] == 400
    assert [a["status"] for a in out.attempts] == ["error", "ok"]
    assert "PREVIOUS ATTEMPT" in llm.prompts[1] and "nonexistent_col" in llm.prompts[1]


def test_safety_violation_is_not_retried():
    llm = ScriptedLLM(["```sql\nDROP TABLE marts.dim_accounts\n```", "unused"])
    out = make(llm).run("drop it", Trace("q"))
    assert out.blocked and len(out.attempts) == 1


def test_few_shot_retrieval_is_relevant():
    fs = FewShotRetriever(get_settings().few_shots_path)
    assert "breach" in fs.top("SLA breach rate by priority", 1)[0]["question"].lower()


def test_anthropic_client_retries_when_budget_exhausted_before_text():
    from unittest.mock import MagicMock

    from assistant.config import Settings
    from assistant.llm.providers import AnthropicClient

    c = AnthropicClient.__new__(AnthropicClient)
    c.model, c.s = "m", Settings()
    empty = MagicMock(content=[MagicMock(type="thinking", text="")], stop_reason="max_tokens")
    empty.usage.input_tokens, empty.usage.output_tokens = 10, 4096
    ok = MagicMock(content=[MagicMock(type="text", text="answer")], stop_reason="end_turn")
    ok.usage.input_tokens, ok.usage.output_tokens = 10, 900
    c.client = MagicMock()
    c.client.messages.create.side_effect = [empty, ok]
    r = c.complete("sys", "q")
    assert r.text == "answer" and r.output_tokens == 4996
    assert c.client.messages.create.call_args_list[1].kwargs["max_tokens"] == 8192
