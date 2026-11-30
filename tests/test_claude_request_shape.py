"""ClaudeLLM builds a valid Messages API request and parses the response, without a network call.

An httpx mock transport stands in for the API. This checks our request (model, system prompt,
translated tools, effort, caching) and response handling (tool_use blocks, usage). It does not
check how the real API or model responds: that is the live suite's job.
"""

import json

import anthropic
import anyio
import httpx2 as httpx

from eil.agent.llm import DEFAULT_MODEL, ClaudeLLM
from eil.agent.prompts import CLARIFY_TOOL, SYSTEM_PROMPT

CANNED = {
    "id": "msg_test",
    "type": "message",
    "role": "assistant",
    "model": DEFAULT_MODEL,
    "content": [
        {"type": "text", "text": "Checking totals."},
        {
            "type": "tool_use",
            "id": "toolu_01",
            "name": "expense_summary",
            "input": {"start_date": "2025-01-01", "end_date": "2025-12-31"},
        },
    ],
    "stop_reason": "tool_use",
    "stop_sequence": None,
    "usage": {
        "input_tokens": 1200,
        "output_tokens": 80,
        "cache_read_input_tokens": 3000,
        "cache_creation_input_tokens": 0,
    },
}


def test_request_and_response_round_trip():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=CANNED)

    client = anthropic.AsyncAnthropic(
        api_key="test-not-a-key", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    llm = ClaudeLLM(client=client)
    resp = anyio.run(
        lambda: llm.respond(
            system=SYSTEM_PROMPT, messages=[{"role": "user", "content": "q"}], tools=[CLARIFY_TOOL]
        )
    )
    body = seen["body"]
    assert seen["path"] == "/v1/messages"
    assert body["model"] == "claude-opus-5-5" and body["system"] == SYSTEM_PROMPT
    assert body["tools"] == [CLARIFY_TOOL] and body["output_config"] == {"effort": "medium"}
    assert body["cache_control"] == {"type": "ephemeral"}
    assert "tool_choice" not in body and "thinking" not in body  # defaults: auto tools, adaptive thinking
    assert resp.stop_reason == "tool_use" and resp.content[1]["name"] == "expense_summary"
    assert (resp.input_tokens, resp.output_tokens) == (4200, 80)
