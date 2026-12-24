"""The built-in tools of a sealed agent: ``spec.sandbox.tools``, and Codex.

The network seal has to allow the model's own host. Claude Code also offers
tools that work through that host: publishing a page, messaging another
session, starting a cloud agent. For the proxy they look like model calls, so
only the harness can keep them away. Measured 2026-12-23 in a sealed run: 35
``claude-artifacts`` tools and ``RemoteTrigger`` were on offer.

A list of allowed tools, not of forbidden ones: a new Claude Code version may
add a tool nobody has thought of.

Codex has no such list, so there the known ones are switched off. Measured
2026-12-24 with 0.159.2 and 0.179.0 and a ChatGPT login: ``web__run``,
``image_gen__imagegen``, the apps endpoint and the plugin catalogue were on offer,
and none of them with :func:`sealed_codex_flags`. After a Codex update, look again.
"""

from __future__ import annotations

import re
from typing import Any

__all__ = [
    "parse_tools",
    "sealed_codex_flags",
    "sealed_tool_flags",
    "validate_tools",
]

_TOOL_NAME = re.compile(r"^[A-Z][A-Za-z]*$")
#: Loads tools that are not in the list, so it would undo it.
_OPENS_THE_LIST = frozenset({"ToolSearch"})
#: Built into Claude Code, so ``--strict-mcp-config`` alone may not remove it.
_BUILTIN_SERVERS = ("mcp__claude-artifacts",)
#: Codex features that work through the model's own host. Codex ignores a name
#: it does not know, so the list may cover several versions.
_CODEX_REMOTE_FEATURES = (
    "apps",
    "browser_use",
    "browser_use_external",
    "computer_use",
    "image_generation",
    "in_app_browser",
    "plugin_sharing",
    "plugins",
    "remote_plugin",
    "skill_mcp_dependency_install",
    "tool_suggest",
    "tui_multi_backend",
)
_OWNED_FLAGS = ("--tools", "--allowedTools", "--allowed-tools")


def parse_tools(raw: Any) -> tuple[str, ...]:
    """``sandbox.tools`` as a tuple; ``()`` when it is absent."""
    if raw is None:
        return ()
    if not isinstance(raw, list) or not raw:
        raise ValueError(
            "spec.sandbox.tools must be a non-empty list of tool names, "
            "e.g. [Bash, Read, Write]"
        )
    for item in raw:
        if not isinstance(item, str) or not _TOOL_NAME.match(item):
            raise ValueError(
                f"spec.sandbox.tools: {item!r} is not a built-in tool name such as Read"
            )
        if item in _OPENS_THE_LIST:
            raise ValueError(
                f"spec.sandbox.tools: {item} can load tools that are not in the list"
            )
    return tuple(dict.fromkeys(raw))


def validate_tools(config: Any) -> None:
    """A sealed Claude Code agent names its tools; no other harness does."""
    if not hasattr(config, "harness"):
        return  # unit-test stand-in
    from ..config._harness_lookup import canonical_harness

    name = getattr(config, "name", "?")
    tools = config.sandbox.tools
    if canonical_harness(str(config.harness)) != "anthropic":
        if tools:
            raise ValueError(
                f"{name}: spec.sandbox.tools works only for Claude Code; this "
                "harness would ignore it"
            )
        return
    if not tools:
        raise ValueError(
            f"{name}: a sealed Claude Code agent needs spec.sandbox.tools, the "
            "list of built-in tools it may use, e.g. [Bash, Read, Write]. Some "
            "tools reach the outside through the model's own host, past the "
            "network seal"
        )
    for flag in [str(f) for f in getattr(config.claude, "flags", None) or []]:
        if flag.split("=", 1)[0] in _OWNED_FLAGS:
            raise ValueError(
                f"{name}: spec.claude.flags sets {flag}, which spec.sandbox.tools "
                "controls"
            )


def sealed_tool_flags(config: Any) -> list[str]:
    """Claude Code options that leave only the declared tools; ``[]`` unsealed."""
    sandbox = getattr(config, "sandbox", None)
    if sandbox is None:
        return []
    return [
        "--tools=" + ",".join(sandbox.tools),
        "--strict-mcp-config",
        "--disallowedTools=" + ",".join(_BUILTIN_SERVERS),
    ]


def sealed_codex_flags(config: Any) -> list[str]:
    """Codex options that take away the tools of the model's host; ``[]`` unsealed.

    With full access, which sac sets, Codex searches the live web by default.
    """
    if getattr(config, "sandbox", None) is None:
        return []
    flags = ["-c", 'web_search="disabled"']
    for feature in _CODEX_REMOTE_FEATURES:
        flags += ["-c", f"features.{feature}=false"]
    return flags
