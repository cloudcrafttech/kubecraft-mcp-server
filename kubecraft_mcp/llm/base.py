"""Provider-agnostic abstractions: ProviderConfig, LLMProvider ABC, streaming events."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import AsyncIterator, Optional


@dataclass
class ProviderConfig:
    """Per-provider config resolved from environment variables."""

    name: str
    api_key: Optional[str] = None
    model: Optional[str] = None
    base_url: Optional[str] = None
    deployment: Optional[str] = None  # Azure-specific
    api_version: Optional[str] = None  # Azure-specific
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_env(cls, name: str) -> "ProviderConfig":
        n = name.lower()
        if n in ("anthropic", "claude"):
            return cls(
                name="anthropic",
                api_key=os.environ.get("ANTHROPIC_API_KEY"),
                model=os.environ.get("KUBECRAFT_LLM_MODEL", "claude-sonnet-4-6"),
                base_url=os.environ.get("ANTHROPIC_BASE_URL"),
            )
        if n in ("openai", "gpt"):
            return cls(
                name="openai",
                api_key=os.environ.get("OPENAI_API_KEY"),
                model=os.environ.get("KUBECRAFT_LLM_MODEL", "gpt-4o"),
                base_url=os.environ.get("OPENAI_BASE_URL"),
            )
        if n in ("azure", "azure-openai"):
            return cls(
                name="azure-openai",
                api_key=os.environ.get("AZURE_OPENAI_KEY") or os.environ.get("AZURE_OPENAI_API_KEY"),
                base_url=os.environ.get("AZURE_OPENAI_ENDPOINT"),
                deployment=os.environ.get("AZURE_OPENAI_DEPLOYMENT"),
                api_version=os.environ.get("AZURE_OPENAI_API_VERSION", "2024-08-01-preview"),
                model=os.environ.get("KUBECRAFT_LLM_MODEL")
                    or os.environ.get("AZURE_OPENAI_DEPLOYMENT", "gpt-4o"),
            )
        raise ValueError(f"Unknown provider {name!r}")

    def is_configured(self) -> bool:
        if self.name == "azure-openai":
            return bool(self.api_key and self.base_url and self.deployment)
        return bool(self.api_key)


# ── Streaming event types (provider-neutral, converted to SSE on the wire) ─────

@dataclass
class TextDelta:
    """Incremental text token from the assistant."""
    text: str


@dataclass
class ToolUseStart:
    """LLM has started invoking a tool. id is the provider tool_use id."""
    id: str
    tool_name: str
    arguments: dict


@dataclass
class ToolUseResult:
    """Server has finished executing the tool; result is the rendered output."""
    id: str
    tool_name: str
    output_text: str
    output_image_b64: Optional[str] = None  # PNG base64
    output_html_b64: Optional[str] = None   # HTML base64 (3D topology)
    files: list[dict] = field(default_factory=list)  # downloadable artifacts: [{label, url, size?}]
    error: Optional[str] = None
    gated: bool = False  # True when the Pro gate blocked the call; output_text is the upgrade prompt


@dataclass
class TurnDone:
    """Final event signaling the assistant turn is complete."""
    stop_reason: Optional[str] = None
    usage: Optional[dict] = None


@dataclass
class ProviderError:
    """Non-fatal provider error surfaced to the UI."""
    message: str


StreamEvent = TextDelta | ToolUseStart | ToolUseResult | TurnDone | ProviderError


# ── Provider ABC ───────────────────────────────────────────────────────────────

@dataclass
class ChatMessage:
    """Internal canonical representation of a chat message."""
    role: str  # "user" | "assistant" | "system"
    content: str
    # If the assistant called tools in this turn, store them for re-issue:
    tool_calls: list[dict] = field(default_factory=list)
    tool_results: list[dict] = field(default_factory=list)


class LLMProvider(ABC):
    """Provider interface — produces a stream of StreamEvent for one turn."""

    config: ProviderConfig

    @abstractmethod
    async def stream_turn(
        self,
        system_prompt: str,
        messages: list[ChatMessage],
        tools: list[dict],
        tool_executor,  # async callable: (tool_name, arguments) -> ToolUseResult
    ) -> AsyncIterator[StreamEvent]:
        """Run one assistant turn (potentially multiple tool calls), yielding events.

        Implementations must drive the tool-use loop themselves: emit ToolUseStart,
        invoke tool_executor, emit ToolUseResult, feed result back to the model,
        and continue until a stop_reason of 'end_turn' (or equivalent) is reached.
        """
        ...

    def display_name(self) -> str:
        """Human-readable provider name for the header badge."""
        return {
            "anthropic": "Claude",
            "openai": "OpenAI",
            "azure-openai": "Azure OpenAI",
        }.get(self.config.name, self.config.name)
