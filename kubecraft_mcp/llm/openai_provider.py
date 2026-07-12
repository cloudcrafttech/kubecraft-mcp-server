"""OpenAI provider — drives the function-calling loop with streaming."""

from __future__ import annotations

import json
import logging
from typing import AsyncIterator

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

logger = logging.getLogger("kubecraft-mcp.llm.openai")

_MAX_TOOL_LOOPS = 12


class OpenAIProvider(LLMProvider):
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
            yield ProviderError(message="OpenAI provider is not configured. Set OPENAI_API_KEY.")
            yield TurnDone(stop_reason="not_configured")
            return

        try:
            from openai import AsyncOpenAI
        except ImportError as exc:
            yield ProviderError(message=f"openai SDK not installed: {exc}")
            yield TurnDone(stop_reason="error")
            return

        client = AsyncOpenAI(
            api_key=self.config.api_key,
            base_url=self.config.base_url or None,
        )

        oai_messages = _to_openai_messages(system_prompt, messages)

        loops = 0
        while loops < _MAX_TOOL_LOOPS:
            loops += 1

            try:
                stream = await client.chat.completions.create(
                    model=self.config.model or "gpt-4o",
                    messages=oai_messages,
                    tools=tools,
                    stream=True,
                )
            except Exception as exc:
                logger.exception("OpenAI request failed")
                yield ProviderError(message=f"OpenAI API error: {exc}")
                yield TurnDone(stop_reason="error")
                return

            assistant_text_parts: list[str] = []
            tool_calls_acc: dict[int, dict] = {}  # index -> {id, name, arguments_str}
            finish_reason: str | None = None

            try:
                async for chunk in stream:
                    choice = chunk.choices[0] if chunk.choices else None
                    if not choice:
                        continue
                    delta = choice.delta

                    if delta and delta.content:
                        assistant_text_parts.append(delta.content)
                        yield TextDelta(text=delta.content)

                    if delta and getattr(delta, "tool_calls", None):
                        for tc in delta.tool_calls:
                            idx = tc.index
                            slot = tool_calls_acc.setdefault(
                                idx, {"id": "", "name": "", "arguments": ""},
                            )
                            if getattr(tc, "id", None):
                                slot["id"] = tc.id
                            if tc.function and tc.function.name:
                                slot["name"] = tc.function.name
                            if tc.function and tc.function.arguments:
                                slot["arguments"] += tc.function.arguments

                    if choice.finish_reason:
                        finish_reason = choice.finish_reason

            except Exception as exc:
                logger.exception("OpenAI stream iteration failed")
                yield ProviderError(message=f"OpenAI stream error: {exc}")
                yield TurnDone(stop_reason="error")
                return

            # No tool calls — turn complete
            if not tool_calls_acc:
                yield TurnDone(stop_reason=finish_reason or "stop")
                return

            # Append assistant message (with tool_calls) to the thread
            tool_calls_payload = []
            for idx in sorted(tool_calls_acc.keys()):
                slot = tool_calls_acc[idx]
                tool_calls_payload.append({
                    "id": slot["id"] or f"call_{idx}",
                    "type": "function",
                    "function": {
                        "name": slot["name"],
                        "arguments": slot["arguments"] or "{}",
                    },
                })

            oai_messages.append({
                "role": "assistant",
                "content": "".join(assistant_text_parts) or None,
                "tool_calls": tool_calls_payload,
            })

            # Execute each tool, emit events, and append tool messages
            for tc_payload in tool_calls_payload:
                tool_id = tc_payload["id"]
                tool_name = tc_payload["function"]["name"]
                try:
                    arguments = json.loads(tc_payload["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    arguments = {}

                yield ToolUseStart(id=tool_id, tool_name=tool_name, arguments=arguments)

                result = await tool_executor(
                    tool_name=tool_name,
                    arguments=arguments,
                    tool_use_id=tool_id,
                )
                yield result

                # OpenAI tool messages take a string content. Truncate for safety.
                content_text = result.output_text or "(empty)"
                if result.error:
                    content_text = f"Error: {result.error}"
                if len(content_text) > 32_000:
                    content_text = content_text[:16_000] + "\n... [truncated] ...\n" + content_text[-16_000:]
                if result.output_image_b64:
                    content_text += "\n\n(A PNG image was rendered and shown in the UI.)"
                if result.output_html_b64:
                    content_text += "\n\n(Interactive 3D HTML rendered in the UI.)"

                oai_messages.append({
                    "role": "tool",
                    "tool_call_id": tool_id,
                    "content": content_text,
                })

        yield ProviderError(message=f"Tool-use loop exceeded {_MAX_TOOL_LOOPS} iterations.")
        yield TurnDone(stop_reason="max_tool_loops")


def _to_openai_messages(system_prompt: str, messages: list[ChatMessage]) -> list[dict]:
    out: list[dict] = []
    if system_prompt:
        out.append({"role": "system", "content": system_prompt})
    for m in messages:
        if m.role == "system":
            continue
        out.append({"role": m.role, "content": m.content})
    return out
