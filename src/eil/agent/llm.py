"""Model interface: Claude via the Anthropic Messages API, or a deterministic stand-in for tests."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

DEFAULT_MODEL = "claude-opus-5-5"


@dataclass
class LLMResponse:
    content: list[dict[str, Any]]
    stop_reason: str
    input_tokens: int
    output_tokens: int
    model: str


class LLM(Protocol):
    async def respond(self, *, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse: ...


class ClaudeLLM:
    """Claude with native tool use. One request per loop step; the agent owns the loop."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        max_tokens: int = 16000,
        effort: str = "medium",
        timeout_s: float = 120.0,
        client: Any = None,
    ):
        import anthropic  # imported here so tests never need the package configured

        self.client = client or anthropic.AsyncAnthropic(timeout=timeout_s, max_retries=2)
        self.model, self.max_tokens, self.effort = model, max_tokens, effort

    async def respond(self, *, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse:
        resp = await self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            tools=tools,
            messages=messages,
            output_config={"effort": self.effort},
            cache_control={"type": "ephemeral"},  # tools + system prompt are identical on every call
        )
        usage = resp.usage
        input_tokens = (
            (usage.input_tokens or 0)
            + (usage.cache_read_input_tokens or 0)
            + (usage.cache_creation_input_tokens or 0)
        )
        return LLMResponse(
            content=[b.model_dump(mode="json", exclude_none=True) for b in resp.content],
            stop_reason=resp.stop_reason or "",
            input_tokens=input_tokens,
            output_tokens=usage.output_tokens or 0,
            model=resp.model,
        )


Step = Sequence[dict[str, Any]] | Callable[[list[dict]], Sequence[dict[str, Any]]]


@dataclass
class ScriptedLLM:
    """Deterministic stand-in for Claude. Each step returns content blocks, optionally computed from
    the conversation so far (e.g. reading the last tool results). Free, offline and repeatable."""

    steps: list[Step]
    input_tokens_per_call: int = 1500
    output_tokens_per_call: int = 200
    calls: list[list[dict]] = field(default_factory=list)

    async def respond(self, *, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse:
        self.calls.append(list(messages))
        if len(self.calls) > len(self.steps):
            raise RuntimeError("ScriptedLLM ran out of steps")
        step = self.steps[len(self.calls) - 1]
        content = list(step(messages) if callable(step) else step)
        stop = "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn"
        return LLMResponse(content, stop, self.input_tokens_per_call, self.output_tokens_per_call, "scripted")


def tool_use(name: str, tool_input: dict, block_id: str) -> dict[str, Any]:
    return {"type": "tool_use", "id": block_id, "name": name, "input": tool_input}


def text(value: str) -> dict[str, Any]:
    return {"type": "text", "text": value}
