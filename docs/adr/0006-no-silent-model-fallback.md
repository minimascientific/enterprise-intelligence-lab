# ADR 0006: No silent model fallback; refusals and errors end the run without figures

**Status:** accepted, 2026-11-30

## Context
The Anthropic API offers server-side fallbacks that re-run a refused request on another model.

## Decision
Not enabled. A `refusal` stop reason ends the run as `model_refused`. API errors, a
`max_tokens` cut-off and transport failures end it as `error`. In every case the user gets no
figures. This follows Agentic Reliability Lab ADR 0002.

## Consequences
Each answer and each acceptance result can be attributed to one model and prompt version
(`model` and `prompt_version` are recorded in the run). Revisit if refusals are seen on
legitimate finance questions in the live suite.
