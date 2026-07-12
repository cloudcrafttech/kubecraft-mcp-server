"""Azure OpenAI provider — same loop as OpenAI but with deployment-based model and azure_endpoint."""

from __future__ import annotations

import logging
from typing import AsyncIterator

from .base import (
    ChatMessage,
    LLMProvider,
    ProviderConfig,
    ProviderError,
    StreamEvent,
    TextDelta,
    TurnDone,
)
from .openai_provider import _to_openai_messages

logger = logging.getLogger("kubecraft-mcp.llm.azure")

_MAX_TOOL_LOOPS = 12


class AzureOpenAIProvider(LLMProvider):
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
                message="Azure OpenAI is not configured. "
                        "Set AZURE_OPENAI_KEY, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT.",
            )
            yield TurnDone(stop_reason="not_configured")
            return

        try:
            from openai import AsyncAzureOpenAI
        except ImportError as exc:
            yield ProviderError(message=f"openai SDK (Azure) not installed: {exc}")
            yield TurnDone(stop_reason="error")
            return

        client = AsyncAzureOpenAI(
            api_key=self.config.api_key,
            azure_endpoint=self.config.base_url,
            api_version=self.config.api_version or "2024-08-01-preview",
        )

        # Reuse OpenAI loop with deployment-as-model
        from .openai_provider import OpenAIProvider as _OAI

        # Subclass for one-off run
        class _AzureRun(_OAI):
            async def stream_turn(_self, *args, **kwargs):
                # Replace the model-side model name with the deployment id, but
                # since we already construct the client above, just delegate.
                async for ev in _OAI.stream_turn(_self, *args, **kwargs):
                    yield ev

        # Easiest path: import the OpenAI loop's body inline.
        # We swap client + model below.

        import json
        oai_messages = _to_openai_messages(system_prompt, messages)
        loops = 0
        while loops < _MAX_TOOL_LOOPS:
            loops += 1
            try:
                stream = await client.chat.completions.create(
                    model=self.config.deployment or self.config.model or "gpt-4o",
                    messages=oai_messages,
                    tools=tools,
                    stream=True,
                )
            except Exception as exc:
                logger.exception("Azure OpenAI request failed")
                yield ProviderError(message=f"Azure OpenAI error: {exc}")
                yield TurnDone(stop_reason="error")
                return

            assistant_text_parts: list[str] = []
            tool_calls_acc: dict[int, dict] = {}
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
                logger.exception("Azure OpenAI stream iteration failed")
                yield ProviderError(message=f"Azure OpenAI stream error: {exc}")
                yield TurnDone(stop_reason="error")
                return

            if not tool_calls_acc:
                yield TurnDone(stop_reason=finish_reason or "stop")
                return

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

            from .base import ToolUseStart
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
