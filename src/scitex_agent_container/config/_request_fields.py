"""Request fields a provider declares its server does not support.

``provider.omit_request_fields`` names fields the harness must NEVER put on
the wire for that provider — not on the first request, not on a retry.
Example: an OpenAI-compatible vLLM server whose model accepts
``reasoning_effort`` only in a model-specific vocabulary; sending the
harness' own default (``medium``) earns an HTTP 400 and a recovery round
trip. Declaring the field omitted lets the server's default apply from the
first request.

Only fields SAC can actually enforce in a harness are admitted. Each entry
in :data:`OMITTABLE_REQUEST_FIELDS` is backed by a rendered harness setting
that was verified against a request-capturing server; anything else is a
load error rather than a silent no-op.
"""

from __future__ import annotations

from collections.abc import Sequence

__all__ = [
    "OMITTABLE_REQUEST_FIELDS",
    "omit_request_fields_errors",
    "parse_omit_request_fields",
]

# reasoning_effort: Hermes (chat-completions, custom provider) renders it as
# ``model_overrides.custom.<model>.supports_reasoning: false`` — the agent then
# resolves an unset effort to "no reasoning config" and the custom profile
# emits neither ``reasoning_effort`` nor any other reasoning field.
OMITTABLE_REQUEST_FIELDS: tuple[str, ...] = ("reasoning_effort",)


def omit_request_fields_errors(raw: object, path: str) -> list[str]:
    """Shape errors for an ``omit_request_fields`` value at ``path``."""
    if isinstance(raw, str) or not isinstance(raw, Sequence):
        return [
            f"{path} must be a list of field names "
            f"(supported: {list(OMITTABLE_REQUEST_FIELDS)}), got "
            f"{type(raw).__name__}."
        ]
    errors: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, str) or not item.strip():
            errors.append(f"{path}[{index}] must be a non-empty string, got {item!r}.")
            continue
        name = item.strip()
        if name not in OMITTABLE_REQUEST_FIELDS:
            errors.append(
                f"{path}[{index}]={name!r} is not a request field SAC can omit. "
                f"Supported: {list(OMITTABLE_REQUEST_FIELDS)}."
            )
        elif name in seen:
            errors.append(f"{path} repeats {name!r}.")
        seen.add(name)
    return errors


def parse_omit_request_fields(raw: object, path: str) -> tuple[str, ...]:
    """Validated, de-duplicated field names; raises ``ValueError`` on bad input."""
    if raw is None:
        return ()
    errors = omit_request_fields_errors(raw, path)
    if errors:
        raise ValueError("; ".join(errors))
    return tuple(str(item).strip() for item in raw)  # type: ignore[union-attr]
