"""Phase 3.2 — rolling conversation summary.

When the input-token cost of a long thread exceeds a threshold, compress
older turns into a structured summary so subsequent turns send a much
smaller history to the model.

Activated by ``KUBECRAFT_ROLLING_SUMMARY=N`` (N = char threshold; e.g.
60000 ≈ 15k tokens). Unset / 0 = disabled. Summarizer model defaults to
Haiku 4.5 to keep the compression cheap; override with
``KUBECRAFT_SUMMARY_MODEL``.

The schema preserved in the summary (per spec §7 risk register):
- key entities mentioned (pod names, namespaces, etc.)
- open questions the user has asked but not yet had answered
- last user intent

Spec: docs/specs/2026-05-08-mcp-cost-optimization-design.md §7
"""

from __future__ import annotations

import logging
import os
from typing import Optional

from .base import ChatMessage

logger = logging.getLogger("kubecraft-mcp.llm.rolling_summary")


def _threshold_chars() -> Optional[int]:
    raw = os.environ.get("KUBECRAFT_ROLLING_SUMMARY", "").strip()
    if not raw:
        return None
    try:
        n = int(raw)
        return n if n > 0 else None
    except ValueError:
        return None


def _summary_model() -> str:
    return os.environ.get(
        "KUBECRAFT_SUMMARY_MODEL", "claude-haiku-4-5-20251001"
    ).strip() or "claude-haiku-4-5-20251001"


def _conversation_size_chars(messages: list[ChatMessage]) -> int:
    return sum(len(m.content or "") for m in messages)


_KEEP_RECENT_TURNS = 3  # always keep the last 3 user/assistant pairs verbatim
_SUMMARY_PROMPT = (
    "You are summarizing an older portion of a Kubernetes-operations chat so "
    "the next turn can use a smaller context. Produce a tight summary covering:\n"
    "  - Key entities mentioned (cluster names, namespaces, pod names, tools used)\n"
    "  - Open questions the user has asked that are not yet answered\n"
    "  - The user's last established intent\n"
    "Maximum 250 words. Plain prose, no bullets."
)


async def maybe_compress_history(
    messages: list[ChatMessage],
    api_key: str,
) -> list[ChatMessage]:
    """If the rolling-summary threshold is exceeded, replace older turns with
    a single summary message and return the compressed history. Otherwise
    return ``messages`` unchanged.

    The Anthropic API call is wrapped in try/except — a failed summary leaves
    the history untouched rather than dropping it on the floor.
    """
    threshold = _threshold_chars()
    if threshold is None:
        return messages
    if _conversation_size_chars(messages) < threshold:
        return messages
    if len(messages) <= _KEEP_RECENT_TURNS * 2:
        # Conversation is over the threshold but too short to safely truncate
        # (would only leave noise). Let prompt caching handle this case.
        return messages

    older = messages[: -(_KEEP_RECENT_TURNS * 2)]
    recent = messages[-(_KEEP_RECENT_TURNS * 2):]

    older_text = "\n\n".join(
        f"[{m.role}] {m.content}" for m in older if m.content
    )
    if not older_text.strip():
        return messages

    try:
        from anthropic import AsyncAnthropic
        client = AsyncAnthropic(api_key=api_key)
        msg = await client.messages.create(
            model=_summary_model(),
            max_tokens=600,
            system=_SUMMARY_PROMPT,
            messages=[{"role": "user", "content": older_text}],
        )
        summary_text = "".join(
            getattr(b, "text", "") for b in msg.content
            if getattr(b, "type", "") == "text"
        ).strip()
    except Exception:
        logger.debug("rolling-summary compression failed; using full history", exc_info=True)
        return messages

    if not summary_text:
        return messages

    summary_msg = ChatMessage(
        role="user",
        content=(
            "[Rolling summary of earlier conversation, replacing "
            f"{len(older)} prior messages]\n\n{summary_text}"
        ),
    )
    return [summary_msg] + recent
