"""Multi-provider LLM bridge for the chat UI.

Translates the MCP tool surface into provider-specific tool_use formats and
orchestrates streaming chat completions with tool calls. Provider selection
is driven by KUBECRAFT_LLM_PROVIDER (anthropic | openai | azure-openai).
"""

from __future__ import annotations

import os
from typing import Optional

from .base import LLMProvider, ProviderConfig

_DEFAULT_PROVIDER = "anthropic"


def get_provider(
    name: Optional[str] = None,
    config: Optional[ProviderConfig] = None,
) -> LLMProvider:
    """Resolve the active LLM provider, defaulting to KUBECRAFT_LLM_PROVIDER env."""
    name = (name or os.environ.get("KUBECRAFT_LLM_PROVIDER") or _DEFAULT_PROVIDER).lower()

    if name in ("anthropic", "claude"):
        from .anthropic_provider import AnthropicProvider
        return AnthropicProvider(config or ProviderConfig.from_env("anthropic"))
    if name in ("openai", "gpt"):
        from .openai_provider import OpenAIProvider
        return OpenAIProvider(config or ProviderConfig.from_env("openai"))
    if name in ("azure", "azure-openai"):
        from .azure_provider import AzureOpenAIProvider
        return AzureOpenAIProvider(config or ProviderConfig.from_env("azure-openai"))

    raise ValueError(
        f"Unknown LLM provider: {name!r}. "
        "Supported: anthropic | openai | azure-openai. "
        "Set KUBECRAFT_LLM_PROVIDER to override."
    )


def list_supported_providers() -> list[str]:
    """Return the list of provider identifiers the bridge can resolve."""
    return ["anthropic", "openai", "azure-openai"]


__all__ = ["LLMProvider", "ProviderConfig", "get_provider", "list_supported_providers"]
