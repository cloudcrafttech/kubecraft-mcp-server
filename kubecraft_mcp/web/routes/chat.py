"""POST /api/v1/ask — SSE chat with full LLM tool-orchestration loop.

Wire format follows operate-ui's expectations: named SSE events with JSON payloads.

Events emitted:
  - session     {sessionId, messageId}            : assigned/echoed at the start
  - text        {text}                            : assistant text delta
  - tool_start  {id, name, arguments}             : LLM invokes a tool
  - tool_result {id, name, output_text, image_b64?, html_b64?, error?}
  - error       {message}                          : provider/runtime error (non-fatal)
  - done        {stopReason, usage?}              : turn complete
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from kubecraft_mcp.llm import get_provider
from kubecraft_mcp.llm.base import (
    ChatMessage,
    ProviderError,
    TextDelta,
    ToolUseResult,
    ToolUseStart,
    TurnDone,
)
from kubecraft_mcp.llm.tool_bridge import (
    mcp_tools_to_anthropic,
    mcp_tools_to_openai,
)
from kubecraft_mcp.web.storage import get_storage
from kubecraft_mcp.web.tool_runner import execute_tool, list_available_tools

logger = logging.getLogger("kubecraft-mcp.web.chat")

router = APIRouter()


_SYSTEM_PROMPT_TEMPLATE = """You are KubeCraft, an expert Kubernetes operator built into a Model Context Protocol \
server. You have direct read/write access to the user's Kubernetes cluster via {tool_count}+ specialized tools \
covering: cluster discovery, workloads, diagnostics, visualization (Mermaid/PNG/3D), security posture \
(RBAC/PSS/Trivy), GitOps (ArgoCD/Flux/Tekton), GPU/accelerators, advanced storage (CSI/snapshots), \
advanced networking (service mesh/CNI/CoreDNS/reachability), Helm, cost analysis, and OpenShift.

Guidelines:
- Use tools to ground every claim in real cluster state — never guess.
- For "show me / draw / visualize" requests, prefer the render_* tools (PNG) and render_3d_topology \
(interactive HTML).
- For destructive operations (scale, restart, delete, apply), default to dry_run=True unless the \
user explicitly confirms.
- When a tool returns a large table, summarize the key insights instead of repeating every row.
- If a tool requires a CRD that isn't installed, the tool returns a friendly message — relay it.
- Cite the exact tool name and arguments you used in your response so the user can audit your work.

Response style:
- Be concise. Do not restate the user's question or paraphrase tool inputs back at them.
- Do not summarize prior tool output unless the user explicitly asks for a summary.
- Lead with the answer; supporting detail comes after.
"""


class AskRequest(BaseModel):
    question: str
    sessionId: Optional[str] = None
    context: Optional[dict] = None


def _sse_event(event: str, data: dict | str) -> bytes:
    """Format a single SSE event block."""
    payload = json.dumps(data) if not isinstance(data, str) else data
    return f"event: {event}\ndata: {payload}\n\n".encode("utf-8")


@router.post("/api/v1/ask")
async def ask(req: AskRequest, request: Request) -> StreamingResponse:
    """Stream an assistant turn with tool orchestration as SSE events."""
    storage = get_storage()
    await storage.init()

    session_id = req.sessionId or str(uuid.uuid4())
    user_message_id = str(uuid.uuid4())
    assistant_message_id = str(uuid.uuid4())

    # Persist the user message immediately
    await storage.create_session(session_id, title=_derive_title(req.question))
    await storage.add_message(
        message_id=user_message_id,
        session_id=session_id,
        role="user",
        content=req.question,
    )

    # Build conversation history from storage
    history = await storage.list_messages(session_id)
    chat_messages: list[ChatMessage] = [
        ChatMessage(role=m["role"], content=m["content"]) for m in history
    ]

    # Pick provider + format tools accordingly. The user's prompt is passed to the
    # tool selector so it can pick a relevant subset under provider tool-count caps
    # (OpenAI/Azure cap at 128; Anthropic is unrestricted).
    provider = get_provider()
    mcp_tools = list_available_tools()
    selector_prompt = _build_selector_prompt(req.question, history)
    if provider.config.name == "anthropic":
        tool_defs = mcp_tools_to_anthropic(mcp_tools, user_prompt=selector_prompt)
    else:
        tool_defs = mcp_tools_to_openai(
            mcp_tools,
            user_prompt=selector_prompt,
            provider=provider.config.name,
        )
    logger.info(
        "Tool subset for %s: %d/%d tools",
        provider.config.name, len(tool_defs), len(mcp_tools),
    )

    # Render the system prompt with the live tool count so the assistant's
    # self-description doesn't drift as we add/remove tools.
    system_prompt = _SYSTEM_PROMPT_TEMPLATE.format(tool_count=len(mcp_tools))

    async def event_stream():
        # Emit session header
        yield _sse_event("session", {
            "sessionId": session_id,
            "messageId": assistant_message_id,
        })

        assistant_text_parts: list[str] = []
        tool_invocations: list[dict] = []
        stop_reason: Optional[str] = None

        async def tool_executor(tool_name: str, arguments: dict, tool_use_id: str):
            t0 = time.monotonic()
            result = await execute_tool(tool_name, arguments, tool_use_id)
            duration_ms = (time.monotonic() - t0) * 1000
            await storage.add_audit(
                tool_name=tool_name,
                arguments=arguments,
                duration_ms=duration_ms,
                error=bool(result.error),
                error_message=result.error,
                session_id=session_id,
            )
            return result

        try:
            async for event in provider.stream_turn(
                system_prompt=system_prompt,
                messages=chat_messages,
                tools=tool_defs,
                tool_executor=tool_executor,
            ):
                if await request.is_disconnected():
                    logger.info("Client disconnected, stopping stream")
                    return

                if isinstance(event, TextDelta):
                    assistant_text_parts.append(event.text)
                    yield _sse_event("text", {"text": event.text})

                elif isinstance(event, ToolUseStart):
                    tool_invocations.append({
                        "id": event.id,
                        "name": event.tool_name,
                        "arguments": event.arguments,
                        "status": "running",
                    })
                    yield _sse_event("tool_start", {
                        "id": event.id,
                        "name": event.tool_name,
                        "arguments": event.arguments,
                    })

                elif isinstance(event, ToolUseResult):
                    # Update the recorded invocation
                    for ti in tool_invocations:
                        if ti["id"] == event.id:
                            ti["status"] = "error" if event.error else "ok"
                            ti["outputText"] = event.output_text
                            if event.output_image_b64:
                                ti["imageB64"] = event.output_image_b64
                            if event.output_html_b64:
                                ti["htmlB64"] = event.output_html_b64
                            if event.files:
                                ti["files"] = event.files
                            if event.error:
                                ti["error"] = event.error
                            break
                    yield _sse_event("tool_result", {
                        "id": event.id,
                        "name": event.tool_name,
                        "outputText": event.output_text,
                        "imageB64": event.output_image_b64,
                        "htmlB64": event.output_html_b64,
                        "files": event.files,
                        "error": event.error,
                    })

                elif isinstance(event, ProviderError):
                    yield _sse_event("error", {"message": event.message})

                elif isinstance(event, TurnDone):
                    stop_reason = event.stop_reason
                    yield _sse_event("done", {
                        "stopReason": event.stop_reason,
                        "usage": event.usage or {},
                    })
                    break

        except asyncio.CancelledError:
            logger.info("Stream cancelled by client")
            raise
        except Exception as exc:
            logger.exception("Chat stream failed unexpectedly")
            yield _sse_event("error", {"message": f"Server error: {exc}"})
            yield _sse_event("done", {"stopReason": "error"})

        # Persist the final assistant message
        try:
            await storage.add_message(
                message_id=assistant_message_id,
                session_id=session_id,
                role="assistant",
                content="".join(assistant_text_parts),
                tool_invocations=tool_invocations,
            )
        except Exception:
            logger.exception("Failed to persist assistant message")

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # disable proxy buffering (nginx etc.)
        },
    )


def _derive_title(question: str, max_len: int = 60) -> str:
    """First-line, capped — used as the session title in the sidebar."""
    line = (question or "New chat").strip().splitlines()[0]
    return line[:max_len] + ("…" if len(line) > max_len else "")


def _build_selector_prompt(current_question: str, history: list[dict], max_chars: int = 4000) -> str:
    """Concatenate the current question with the last few user messages from history.

    The tool selector classifies categories from this text. Including a bit of
    history helps when the user follows up with a short prompt like "now show
    me which ones are broken" — the previous turn's keywords still steer routing.
    """
    parts: list[str] = [current_question or ""]
    for m in reversed(history[-6:]):  # last ~3 turns of user+assistant
        if m.get("role") == "user":
            parts.append(m.get("content", ""))
    blob = "\n".join(parts)
    return blob[:max_chars]
