"""Validation for ``spec.claude.provider`` — string form + dict form.

Extracted from :mod:`config._validation` to keep that file under the
project's 512-line cap and to keep the three provider-axis modules
(:mod:`_provider_registry`, :mod:`_provider_types`,
:mod:`_provider_validation`) cohesive.

ADR-0011 extension (operator directive 2026-05-28 msg 6783):
``spec.claude.provider`` now accepts a registered string identifier
(``provider: mimo``) in addition to the existing
``{base_url, auth_token_env}`` dict form. The string form is resolved
through :mod:`_provider_registry`; unknown names surface a loud error
listing the registered providers.

The dict form rule is unchanged: an incomplete dict override would
silently fall back to Anthropic at runtime, which we refuse to allow.
"""

from __future__ import annotations

from collections.abc import Mapping

from ._provider_types import is_credential_header


def validate_provider(provider_block: object) -> list[str]:
    """Validate ``spec.claude.provider`` (vendor backend override).

    Accepts:

    * **string** — a registered provider name (see
      :mod:`config._provider_registry`). Unknown names surface a loud
      error listing the registered providers.
    * **dict** ``{base_url, auth_token_env}`` — existing shape; both
      fields must be non-empty strings.
    * anything else (absent, explicit-null) → no errors (provider
      feature unused).
    """
    if isinstance(provider_block, str):
        from ._provider_registry import list_providers, resolve_provider

        if resolve_provider(provider_block) is None:
            known = ", ".join(list_providers())
            return [
                f"spec.claude.provider='{provider_block}' is not a registered "
                f"provider name. Known providers: {known}. To add a new "
                "backend, append it to PROVIDERS in "
                "scitex_agent_container/config/_provider_registry.py."
            ]
        return []
    if not isinstance(provider_block, dict):
        return []
    errors: list[str] = []
    if "identity_file" in provider_block:
        identity_file = provider_block.get("identity_file")
        if not isinstance(identity_file, str) or not identity_file.strip():
            errors.append(
                "spec.claude.provider.identity_file must be a non-empty string "
                f"(a host path to the serving side's JSON), got {identity_file!r}"
            )
    if "omit_request_fields" in provider_block:
        from ._request_fields import omit_request_fields_errors

        errors += omit_request_fields_errors(
            provider_block.get("omit_request_fields"),
            "spec.claude.provider.omit_request_fields",
        )
    native = provider_block.get("hermes_provider", "")
    if isinstance(native, str) and native.strip():
        if provider_block.get("omit_request_fields"):
            errors.append(
                "spec.claude.provider.omit_request_fields is not enforceable "
                "for a native hermes_provider (Hermes' own provider profile "
                "decides the wire fields); declare a base_url endpoint instead."
            )
        # Native Hermes provider shape: {hermes_provider, auth_token_env}.
        # base_url must be absent/empty (Hermes owns the endpoint), the key
        # name is still required (Hermes resolves it from the agent env).
        if provider_block.get("base_url"):
            errors.append(
                "spec.claude.provider.base_url must be empty when "
                "hermes_provider is set (Hermes owns the endpoint)."
            )
        val = provider_block.get("auth_token_env")
        if not isinstance(val, str) or not val:
            errors.append(
                "spec.claude.provider.auth_token_env is required and must "
                "be non-empty when hermes_provider is set."
            )
        return errors
    for field_name in ("base_url", "auth_token_env"):
        val = provider_block.get(field_name)
        if val is None or val == "":
            errors.append(
                f"spec.claude.provider.{field_name} is required and must be "
                "non-empty when spec.claude.provider is declared."
            )
        elif not isinstance(val, str):
            errors.append(
                f"spec.claude.provider.{field_name} must be a string, got "
                f"{type(val).__name__}"
            )
    # PR #319 (lead msg a456b610 2026-06-06): optional allowed_tools
    # whitelist. If present it MUST be a list of non-empty strings;
    # anything else is a loud config error (silent type-coercion would
    # let a yaml string-not-list propagate into ClaudeAgentOptions.tools
    # and downstream the CLI / SDK would fail in less actionable ways).
    if "allowed_tools" in provider_block:
        raw = provider_block.get("allowed_tools")
        if not isinstance(raw, list):
            errors.append(
                "spec.claude.provider.allowed_tools must be a list of "
                f"strings, got {type(raw).__name__}"
            )
        else:
            for idx, item in enumerate(raw):
                if not isinstance(item, str) or not item:
                    errors.append(
                        f"spec.claude.provider.allowed_tools[{idx}] must be a "
                        f"non-empty string, got {item!r}"
                    )
    if "extra_headers" in provider_block:
        raw_headers = provider_block.get("extra_headers")
        if not isinstance(raw_headers, Mapping):
            errors.append(
                "spec.claude.provider.extra_headers must be a mapping of "
                f"header names to strings, got {type(raw_headers).__name__}"
            )
        else:
            seen_names: set[str] = set()
            for name, value in raw_headers.items():
                if (
                    not isinstance(name, str)
                    or not name
                    or any(character in name for character in "\r\n:")
                ):
                    errors.append(
                        "spec.claude.provider.extra_headers contains invalid "
                        f"header name {name!r}"
                    )
                    continue
                folded = name.casefold()
                if is_credential_header(name):
                    errors.append(
                        "spec.claude.provider.extra_headers must not contain "
                        f"credential header {name!r}; use auth_token_env"
                    )
                if folded in seen_names:
                    errors.append(
                        "spec.claude.provider.extra_headers repeats "
                        f"case-insensitive header {name!r}"
                    )
                seen_names.add(folded)
                if (
                    not isinstance(value, str)
                    or not value
                    or "\r" in value
                    or "\n" in value
                ):
                    errors.append(
                        f"spec.claude.provider.extra_headers.{name} must be a "
                        "non-empty string without newlines"
                    )
    return errors


def provider_is_active(provider_block: object) -> bool:
    """Return ``True`` when ``provider_block`` declares an active backend
    override.

    Used by the validator's mutual-exclusion check against
    ``spec.claude.account``. Tracks the same "active" semantics as the
    runtime side: a registered string-form name with a non-null
    ``base_url`` in the registry, OR a dict with both fields set.

    A registered name whose registry entry has ``base_url=None`` (e.g.
    ``"anthropic"`` — the "use the default OAuth backend" sentinel) is
    NOT active; it is parser-equivalent to ``provider: ~``.
    """
    if isinstance(provider_block, str):
        from ._provider_registry import resolve_provider

        entry = resolve_provider(provider_block)
        if entry is None:
            return False
        return bool(entry.get("base_url"))
    return isinstance(provider_block, dict)


__all__ = ["validate_provider", "provider_is_active"]
