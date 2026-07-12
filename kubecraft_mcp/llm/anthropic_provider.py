"""Anthropic Claude provider — drives the tool_use loop with streaming."""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from typing import AsyncIterator

from kubecraft_mcp.observability import make_cost_event, record_cost_event

from .rolling_summary import maybe_compress_history

from .base import (
    ChatMessage,
    LLMProvider,
    ProviderConfig,
    ProviderError,
    StreamEvent,
    TextDelta,
    ToolUseResult,
    ToolUseStart,
    TurnDone,
)

logger = logging.getLogger("kubecraft-mcp.llm.anthropic")

_DEFAULT_MAX_TOOL_LOOPS = 12
_DEFAULT_MAX_TOKENS = 4096


def _env_int(name: str, default: int) -> int:
    """Read a positive int from env var; fall back to ``default`` on missing
    or malformed input. Phase 1 knobs are intentionally lenient to fail-safe."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        v = int(raw)
        return v if v > 0 else default
    except ValueError:
        return default


def _max_tokens() -> int:
    """Per-call max_tokens cap (Phase 1 §5).

    Override via ``KUBECRAFT_MAX_TOKENS``. Spec-recommended task-classified
    caps (when classification lands in Phase 3): routing 256, extraction 512,
    synthesis 1500, debugging 4000.
    """
    return _env_int("KUBECRAFT_MAX_TOKENS", _DEFAULT_MAX_TOKENS)


def _max_tool_loops() -> int:
    """Maximum agent-loop iterations before forced termination (Phase 1 §5).

    Override via ``KUBECRAFT_MAX_TOOL_LOOPS``. Hitting this ceiling caps the
    blast radius of pathological loops; pair with duplicate-call detection
    (see ``_is_duplicate_call``) for fast detection.
    """
    return _env_int("KUBECRAFT_MAX_TOOL_LOOPS", _DEFAULT_MAX_TOOL_LOOPS)


def _is_duplicate_call(prev_sig: str | None, tool_uses: list[dict]) -> bool:
    """Signal a hard loop: the model just requested the exact same single
    tool with the exact same args as the previous iteration. Multi-tool
    iterations are not flagged — those legitimately repeat tool names with
    different args."""
    if prev_sig is None or len(tool_uses) != 1:
        return False
    tu = tool_uses[0]
    sig = f"{tu['name']}|{json.dumps(tu.get('input') or {}, sort_keys=True, separators=(',', ':'))}"
    return sig == prev_sig


def _call_signature(tool_uses: list[dict]) -> str | None:
    """Stable single-call signature for duplicate detection. None when not
    a single-tool iteration."""
    if len(tool_uses) != 1:
        return None
    tu = tool_uses[0]
    return f"{tu['name']}|{json.dumps(tu.get('input') or {}, sort_keys=True, separators=(',', ':'))}"


def _cheap_router_enabled() -> bool:
    """Phase 3.1: route post-first iterations to a cheaper model.

    Activated by ``KUBECRAFT_ROUTER=cheap`` (any other value, including unset,
    keeps a single model for all iterations). Override the cheap model via
    ``KUBECRAFT_ROUTER_TOOL_MODEL`` (default ``claude-haiku-4-5-20251001``).

    Heuristic: the first LLM call in a turn establishes intent and benefits
    from the full model; subsequent iterations are mostly "interpret these
    tool_results, decide what's next" — work that Haiku does competently for
    a fraction of the cost. The final synthesis text on a one-shot answer
    still uses the full model because there's no second iteration.

    Trade-off: if Haiku misjudges a multi-step plan, total tool calls may
    increase. The eval harness tracks tool_efficiency to surface this.
    """
    return os.environ.get("KUBECRAFT_ROUTER", "").strip().lower() == "cheap"


def _cheap_router_model() -> str:
    return os.environ.get(
        "KUBECRAFT_ROUTER_TOOL_MODEL", "claude-haiku-4-5-20251001"
    ).strip() or "claude-haiku-4-5-20251001"


def _thinking_config() -> dict | None:
    """Phase 1 §5: extended thinking is OFF by default — burns output tokens.

    Override via ``KUBECRAFT_THINKING``:
      - unset / off / 0 / false → no extended thinking (default; matches current behavior)
      - on / 1 / true           → enable extended thinking with budget from
                                  ``KUBECRAFT_THINKING_BUDGET`` (default 2000)
      - auto                    → reserved for Phase 3 task-classified routing;
                                  treated as off for now

    When enabled, ``max_tokens`` must exceed the thinking budget — the caller
    handles that via ``_max_tokens()`` returning a higher cap.
    """
    raw = os.environ.get("KUBECRAFT_THINKING", "").strip().lower()
    if raw in ("on", "1", "true", "yes"):
        budget = _env_int("KUBECRAFT_THINKING_BUDGET", 2000)
        return {"type": "enabled", "budget_tokens": budget}
    return None


def _prompt_cache_enabled() -> bool:
    """Phase 1 prompt-caching feature flag (off by default; opt-in ramp).

    See docs/specs/2026-05-08-mcp-cost-optimization-design.md §5. Validate via
    the cost ledger's cache_creation_input_tokens / cache_read_input_tokens
    fields — if both stay zero, the cache breakpoints aren't placed correctly.
    """
    return os.environ.get("KUBECRAFT_PROMPT_CACHE", "").strip().lower() in ("1", "true", "yes", "on")


def _apply_cache_breakpoints(
    system_prompt: str,
    tools: list[dict],
) -> tuple[list[dict] | str, list[dict]]:
    """Transform system + tools to use ephemeral cache_control breakpoints.

    Caches:
      - the system prompt (one breakpoint)
      - the tool registry (breakpoint on the *last* tool, which retroactively
        caches all preceding tools per Anthropic's order-dependent caching)

    Returns (system, tools) ready to pass to messages.stream. If anything looks
    off (no tools, malformed entries) we return the originals untouched — the
    cost ledger will show zero cache hits and the operator can investigate.
    """
    if not tools:
        return system_prompt, tools

    cached_system = [
        {
            "type": "text",
            "text": system_prompt,
            "cache_control": {"type": "ephemeral"},
        }
    ]

    # Mutating the caller's list would surprise callers; make a shallow copy
    # and replace the last entry with a copy that has cache_control attached.
    cached_tools = list(tools)
    last = dict(cached_tools[-1])
    last["cache_control"] = {"type": "ephemeral"}
    cached_tools[-1] = last

    return cached_system, cached_tools


class AnthropicProvider(LLMProvider):
    def __init__(self, config: ProviderConfig):
        self.config = config

    async def stream_turn(
        self,
        system_prompt: str,
        messages: list[ChatMessage],
        tools: list[dict],
        tool_executor,
    ) -> AsyncIterator[StreamEvent]:
        if not self.config.is_configured():
            yield ProviderError(
                message="Anthropic provider is not configured. Set ANTHROPIC_API_KEY.",
            )
            yield TurnDone(stop_reason="not_configured")
            return

        try:
            from anthropic import AsyncAnthropic
        except ImportError as exc:
            yield ProviderError(message=f"anthropic SDK not installed: {exc}")
            yield TurnDone(stop_reason="error")
            return

        client = AsyncAnthropic(
            api_key=self.config.api_key,
            base_url=self.config.base_url or None,
        )

        # Phase 3.2: optionally compress older history into a summary message
        # before converting to the Anthropic wire format. Errors fall back to
        # the original history untouched (see rolling_summary.py).
        messages = await maybe_compress_history(messages, self.config.api_key)

        # Convert internal ChatMessage list to Anthropic message format
        anthropic_messages = _to_anthropic_messages(messages)

        # Phase 1: optionally inject prompt-cache breakpoints. Done once per
        # turn so all loop iterations share the same cached prefix.
        cache_active = _prompt_cache_enabled()
        if cache_active:
            try:
                system_for_call, tools_for_call = _apply_cache_breakpoints(system_prompt, tools)
            except Exception:
                logger.debug("prompt-cache transform failed; falling back", exc_info=True)
                system_for_call, tools_for_call = system_prompt, tools
                cache_active = False
        else:
            system_for_call, tools_for_call = system_prompt, tools

        session_id = uuid.uuid4().hex[:12]
        max_tokens_cap = _max_tokens()
        max_loops_cap = _max_tool_loops()
        thinking_cfg = _thinking_config()
        # When thinking is enabled, ``max_tokens`` must exceed the budget. Bump
        # it upward if the operator set max_tokens too low for thinking to fit.
        if thinking_cfg is not None:
            min_for_thinking = thinking_cfg["budget_tokens"] + 1024
            if max_tokens_cap < min_for_thinking:
                max_tokens_cap = min_for_thinking
        prev_call_signature: str | None = None

        loops = 0
        while loops < max_loops_cap:
            loops += 1

            # Streaming completion
            assistant_text_parts: list[str] = []
            tool_uses: list[dict] = []  # collected tool_use blocks
            turn_id = uuid.uuid4().hex[:12]
            call_started = time.monotonic()
            primary_model = self.config.model or "claude-sonnet-4-6"
            # Phase 3.1: post-first iterations route to the cheap model when
            # the router is enabled. The first iteration always uses the
            # primary model so intent classification doesn't get cut-rate.
            model_name = (
                _cheap_router_model()
                if (loops > 1 and _cheap_router_enabled())
                else primary_model
            )

            stream_kwargs: dict = {
                "model": model_name,
                "max_tokens": max_tokens_cap,
                "system": system_for_call,
                "messages": anthropic_messages,
                "tools": tools_for_call,
            }
            if thinking_cfg is not None:
                stream_kwargs["thinking"] = thinking_cfg

            try:
                async with client.messages.stream(**stream_kwargs) as stream:
                    async for event in stream:
                        et = getattr(event, "type", "")
                        if et == "content_block_delta":
                            delta = getattr(event, "delta", None)
                            dt = getattr(delta, "type", "") if delta else ""
                            if dt == "text_delta":
                                t = getattr(delta, "text", "") or ""
                                if t:
                                    assistant_text_parts.append(t)
                                    yield TextDelta(text=t)
                            elif dt == "input_json_delta":
                                # Accumulated in the final message; we read it below.
                                pass
                        # We don't yield ToolUseStart here because input is partial.
                        # Wait for the final message to get complete tool_use blocks.

                    final_msg = await stream.get_final_message()

            except Exception as exc:
                logger.exception("Anthropic stream failed")
                _emit_cost_event(
                    session_id=session_id,
                    turn_id=turn_id,
                    model=model_name,
                    duration_ms=(time.monotonic() - call_started) * 1000,
                    final_msg=None,
                    tool_names=[],
                    tool_payload_bytes=0,
                    stop_reason="error",
                    error=True,
                    cache_active=cache_active,
                )
                yield ProviderError(message=f"Anthropic API error: {exc}")
                yield TurnDone(stop_reason="error")
                return

            # Inspect final_msg.content for tool_use blocks
            assistant_blocks = []
            for block in final_msg.content:
                bt = getattr(block, "type", None)
                if bt == "text":
                    assistant_blocks.append({"type": "text", "text": block.text})
                elif bt == "tool_use":
                    tool_uses.append({
                        "id": block.id,
                        "name": block.name,
                        "input": block.input,
                    })
                    assistant_blocks.append({
                        "type": "tool_use",
                        "id": block.id,
                        "name": block.name,
                        "input": block.input,
                    })

            stop_reason = getattr(final_msg, "stop_reason", None)

            tool_input_bytes = sum(
                len(json.dumps(tu["input"] or {}, separators=(",", ":")))
                for tu in tool_uses
            )

            if not tool_uses:
                # No tool calls — turn complete
                _emit_cost_event(
                    session_id=session_id,
                    turn_id=turn_id,
                    model=model_name,
                    duration_ms=(time.monotonic() - call_started) * 1000,
                    final_msg=final_msg,
                    tool_names=[],
                    tool_payload_bytes=0,
                    stop_reason=stop_reason or "end_turn",
                    error=False,
                    cache_active=cache_active,
                )
                yield TurnDone(
                    stop_reason=stop_reason or "end_turn",
                    usage=_extract_usage(final_msg),
                )
                return

            # Record the LLM call that *requested* these tools.
            _emit_cost_event(
                session_id=session_id,
                turn_id=turn_id,
                model=model_name,
                duration_ms=(time.monotonic() - call_started) * 1000,
                final_msg=final_msg,
                tool_names=[tu["name"] for tu in tool_uses],
                tool_payload_bytes=tool_input_bytes,
                stop_reason=stop_reason or "tool_use",
                error=False,
                cache_active=cache_active,
            )

            # Phase 1 §5: hard-stop a recursive loop where the model asks for
            # the exact same single tool with identical args twice in a row.
            # Multi-tool iterations bypass this guard since they legitimately
            # repeat tool names with varying inputs.
            if _is_duplicate_call(prev_call_signature, tool_uses):
                yield ProviderError(
                    message=(
                        f"Duplicate tool call detected ({tool_uses[0]['name']}); "
                        "stopping to prevent runaway loop."
                    ),
                )
                yield TurnDone(stop_reason="duplicate_call")
                return
            prev_call_signature = _call_signature(tool_uses)

            # Append assistant turn (with tool_use blocks) to the running thread
            anthropic_messages.append({
                "role": "assistant",
                "content": assistant_blocks,
            })

            # Execute every requested tool, emit events, and build tool_result blocks
            tool_result_blocks: list[dict] = []
            for tu in tool_uses:
                yield ToolUseStart(
                    id=tu["id"],
                    tool_name=tu["name"],
                    arguments=tu["input"] or {},
                )
                result = await tool_executor(
                    tool_name=tu["name"],
                    arguments=tu["input"] or {},
                    tool_use_id=tu["id"],
                )
                yield result

                # Build content for tool_result — text + (optionally) image
                content_blocks = []
                if result.error:
                    content_blocks.append({"type": "text", "text": f"Error: {result.error}"})
                else:
                    txt = result.output_text or "(empty)"
                    # Truncate to keep context manageable
                    if len(txt) > 32_000:
                        txt = txt[:16_000] + "\n... [truncated] ...\n" + txt[-16_000:]
                    content_blocks.append({"type": "text", "text": txt})
                    if result.output_image_b64:
                        content_blocks.append({
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": result.output_image_b64,
                            },
                        })
                    # HTML can't go inline to Claude — note it instead
                    if result.output_html_b64:
                        content_blocks.append({
                            "type": "text",
                            "text": "(Interactive 3D HTML rendered to the UI; not embedded in this transcript.)",
                        })

                tool_result_blocks.append({
                    "type": "tool_result",
                    "tool_use_id": tu["id"],
                    "content": content_blocks,
                    "is_error": bool(result.error),
                })

            # Append the user turn carrying tool_results, then loop for the next assistant turn
            anthropic_messages.append({
                "role": "user",
                "content": tool_result_blocks,
            })

        # Hit the loop limit
        yield ProviderError(
            message=f"Tool-use loop exceeded {max_loops_cap} iterations; stopping.",
        )
        yield TurnDone(stop_reason="max_tool_loops")


def _to_anthropic_messages(messages: list[ChatMessage]) -> list[dict]:
    """Convert canonical ChatMessage list to Anthropic message format.

    System messages are stripped — the caller passes system_prompt separately.
    """
    out: list[dict] = []
    for m in messages:
        if m.role == "system":
            continue
        if m.role in ("user", "assistant"):
            out.append({"role": m.role, "content": m.content})
    return out


def _extract_usage(msg) -> dict:
    """Pull token usage from a final message if available.

    Captures the cache & thinking fields the cost ledger needs in addition to
    plain input/output tokens.
    """
    if msg is None:
        return {}
    try:
        u = getattr(msg, "usage", None)
        if not u:
            return {}
        return {
            "input_tokens": getattr(u, "input_tokens", 0) or 0,
            "output_tokens": getattr(u, "output_tokens", 0) or 0,
            "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
            "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
            # Anthropic exposes server_tool_use / cache_creation under `extra` on some SDK versions
            # and surfaces extended-thinking output via `output_tokens` already; if a future SDK
            # adds a dedicated thinking field, we read it here too.
            "thinking_tokens": getattr(u, "thinking_tokens", 0) or 0,
        }
    except Exception:
        return {}


def _emit_cost_event(
    *,
    session_id: str,
    turn_id: str,
    model: str,
    duration_ms: float,
    final_msg,
    tool_names: list[str],
    tool_payload_bytes: int,
    stop_reason: str,
    error: bool,
    cache_active: bool = False,
) -> None:
    """Construct and persist a CostEvent for one Anthropic API call."""
    try:
        usage = _extract_usage(final_msg) if final_msg is not None else {}
        ev = make_cost_event(
            session_id=session_id,
            turn_id=turn_id,
            provider="anthropic",
            model=model,
            duration_ms=duration_ms,
            stop_reason=stop_reason,
            error=error,
        )
        ev.input_tokens = int(usage.get("input_tokens", 0))
        ev.output_tokens = int(usage.get("output_tokens", 0))
        ev.cache_creation_input_tokens = int(usage.get("cache_creation_input_tokens", 0))
        ev.cache_read_input_tokens = int(usage.get("cache_read_input_tokens", 0))
        ev.thinking_tokens = int(usage.get("thinking_tokens", 0))
        ev.tool_calls = len(tool_names)
        ev.tool_names = tool_names
        ev.tool_payload_bytes = int(tool_payload_bytes)
        ev.extra["cache_active"] = bool(cache_active)
        record_cost_event(ev)
    except Exception:
        # Cost ledger must never break the chat path.
        logger.debug("cost ledger emit failed", exc_info=True)
