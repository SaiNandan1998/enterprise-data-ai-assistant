"""Concrete LLM providers. SDKs are imported lazily so only the one you use must be installed."""

from __future__ import annotations

import json

import httpx

from assistant.config import Settings
from assistant.llm.base import LLMClient, LLMResponse


class AnthropicClient(LLMClient):
    name = "anthropic"

    def __init__(self, s: Settings):
        import anthropic

        self.client = anthropic.Anthropic(api_key=s.anthropic_api_key or None)
        self.model = s.llm_model or "claude-sonnet-5-5"
        self.s = s

    def complete(self, system, user, *, max_tokens=None, temperature=None):
        # Current Anthropic models/SDK (v2+) no longer take sampling parameters such as temperature,
        # so only the arguments the API accepts are sent; determinism comes from the prompts instead.
        budget = max_tokens or self.s.llm_max_tokens
        tokens_in = tokens_out = 0
        for _ in range(2):  # if the budget ran out before any visible text, retry once with double
            r = self.client.messages.create(
                model=self.model,
                system=system,
                messages=[{"role": "user", "content": user}],
                max_tokens=budget,
            )
            text = "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", "") == "text")
            u = getattr(r, "usage", None)
            tokens_in += getattr(u, "input_tokens", 0) or 0
            tokens_out += getattr(u, "output_tokens", 0) or 0
            if text.strip() or getattr(r, "stop_reason", "") != "max_tokens":
                break
            budget *= 2
        return LLMResponse(text, self.model, tokens_in, tokens_out)


class OpenAIClient(LLMClient):
    name = "openai"

    def __init__(self, s: Settings):
        from openai import OpenAI

        self.client = OpenAI(api_key=s.openai_api_key or None)
        self.model = s.llm_model or "gpt-4o-mini"
        self.s = s

    def complete(self, system, user, *, max_tokens=None, temperature=None):
        r = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            max_tokens=max_tokens or self.s.llm_max_tokens,
            temperature=self.s.llm_temperature if temperature is None else temperature,
        )
        u = r.usage
        return LLMResponse(
            r.choices[0].message.content or "", self.model, u.prompt_tokens if u else 0, u.completion_tokens if u else 0
        )


class BedrockClient(LLMClient):
    """Amazon Bedrock via the Converse API (works for Claude, Llama, Mistral, Titan...)."""

    name = "bedrock"

    def __init__(self, s: Settings):
        import boto3

        self.client = boto3.client("bedrock-runtime", region_name=s.aws_region)
        self.model = s.llm_model or "anthropic.claude-3-5-sonnet-20240620-v1:0"
        self.s = s

    def complete(self, system, user, *, max_tokens=None, temperature=None):
        r = self.client.converse(
            modelId=self.model,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": user}]}],
            inferenceConfig={
                "maxTokens": max_tokens or self.s.llm_max_tokens,
                "temperature": self.s.llm_temperature if temperature is None else temperature,
            },
        )
        text = "".join(c.get("text", "") for c in r["output"]["message"]["content"])
        u = r.get("usage", {})
        return LLMResponse(text, self.model, u.get("inputTokens", 0), u.get("outputTokens", 0))


class OllamaClient(LLMClient):
    """Local open-source models (llama3.1, qwen2.5-coder, ...) through Ollama's REST API."""

    name = "ollama"

    def __init__(self, s: Settings):
        self.base = s.ollama_base_url.rstrip("/")
        self.model = s.llm_model or "llama3.1"
        self.s = s

    def complete(self, system, user, *, max_tokens=None, temperature=None):
        payload = {
            "model": self.model,
            "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {
                "temperature": self.s.llm_temperature if temperature is None else temperature,
                "num_predict": max_tokens or self.s.llm_max_tokens,
            },
        }
        r = httpx.post(f"{self.base}/api/chat", json=payload, timeout=120)
        r.raise_for_status()
        d = r.json()
        return LLMResponse(d["message"]["content"], self.model, d.get("prompt_eval_count", 0), d.get("eval_count", 0))


def parse_json(text: str) -> dict:
    """Extract the first JSON object from an LLM reply (tolerates code fences / prose)."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"No JSON object in: {text[:200]}")
    return json.loads(text[start : end + 1])
