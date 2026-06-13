# `synthesis_model` — Format Specification

## Format

**Type:** plain string (model identifier accepted by the active provider / proxy)

**Source of truth:** `extensions/python/monologue_end/_50_synthesize_skill.py`
→ `call_synthesis_model()` lines 328–359.

## How it is used

```python
override_name = str(config.get("synthesis_model") or "").strip()
if not override_name:
    return await agent.call_utility_model(system=prompt, message="")

cfg = dict(get_utility_model_config(agent) or {})
cfg["name"] = override_name           # <-- only the name is overridden
model_config = build_model_config(cfg, models.ModelType.CHAT)
model = models.get_chat_model(
    model_config.provider,
    model_config.name,
    model_config=model_config,
    **model_config.build_kwargs(),
)
```

The plugin clones the **active utility model configuration** (provider, API base,
API key, kwargs, etc.) and replaces only the `name` field with the value from
`synthesis_model`.

This means:

- **Provider is inherited** from the agent's utility model — you cannot switch
  providers via this field.
- **API base / credentials are inherited** — no need to re-specify them.
- **Only the model identifier changes.**

## What counts as a valid value?

The value must be whatever the active provider / proxy accepts in the `model`
field.

That may be:

- a bare foundation-model name like `gpt-4o-mini`
- a provider-routed or proxy-routed identifier like `cx/gpt-5.4`
- a local model identifier like `llama3.1:8b`

So the practical rule is:

> Set `synthesis_model` to the exact model identifier your active model endpoint accepts.

## Proxy-specific identifiers

In some LiteLLM deployments, the routable model name includes a namespace or
route prefix. That is valid if the proxy itself treats it as the real model id.

This environment was live-validated with:

```json
"synthesis_model": "cx/gpt-5.4"
```

The model accepted that identifier and returned a valid synthesis response.

## Empty default (`""`)

When `synthesis_model` is empty (the default), the extension calls
`agent.call_utility_model(...)` directly — i.e. it uses the active utility model
as-is, with no override.

## Failure behaviour

If the override path raises any exception (model not available with the active
provider, build error, runtime error during the call), the extension silently
falls back to `agent.call_utility_model(...)`. Synthesis never hard-fails on
model selection.

## Examples

| Use case                                           | `synthesis_model` value             |
|----------------------------------------------------|-------------------------------------|
| Use the active utility model (recommended default) | `""`                                |
| Override to a proxy-routed model id                | `"cx/gpt-5.4"`                      |
| Override to a cheaper OpenAI model                 | `"gpt-4o-mini"`                     |
| Override to a cheaper Anthropic model              | `"claude-3-5-haiku-20241022"`       |
| Override to a Groq model                           | `"llama-3.1-70b-versatile"`         |
| Override to a local Ollama model                   | `"llama3.1:8b"`                     |

The model name must be valid for the **provider already configured as the
utility model**. If your utility model is routed through LiteLLM or another
proxy, `synthesis_model` may be a proxy-specific identifier rather than a bare
foundation-model name.

## Why a single text field instead of structured (provider/model/api_key)?

The `_model_config` plugin exposes a structured `provider + name + api_base + api_key`
shape because it owns the *primary* model selection. `skill_synthesizer` only
performs a **name override** on top of an already-configured model, so a single
text field matches the actual semantics of the codebase. Exposing a structured
shape would imply capabilities the call site does not have.

## Recommendation

Leave `synthesis_model` empty unless you have a specific reason to use a
separate model for skill synthesis.

If you do override it, use the exact identifier your active provider / proxy
expects at the `model` field — including any route prefix, if that is how the
proxy exposes the model.
