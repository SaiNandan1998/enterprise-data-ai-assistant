from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class LLMClient(ABC):
    """Minimal provider-agnostic chat interface."""

    name: str = "base"

    @abstractmethod
    def complete(
        self, system: str, user: str, *, max_tokens: int | None = None, temperature: float | None = None
    ) -> LLMResponse: ...
