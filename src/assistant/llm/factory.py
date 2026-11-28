from __future__ import annotations

from assistant.config import Settings
from assistant.llm.base import LLMClient


def get_llm(s: Settings) -> LLMClient:
    match s.llm_provider:
        case "mock":
            from assistant.llm.mock import MockLLM

            return MockLLM()
        case "anthropic":
            from assistant.llm.providers import AnthropicClient

            return AnthropicClient(s)
        case "openai":
            from assistant.llm.providers import OpenAIClient

            return OpenAIClient(s)
        case "bedrock":
            from assistant.llm.providers import BedrockClient

            return BedrockClient(s)
        case "ollama":
            from assistant.llm.providers import OllamaClient

            return OllamaClient(s)
    raise ValueError(f"Unknown LLM provider {s.llm_provider}")
