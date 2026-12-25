"""Console bootstrap that protects image builds from ``PYTHONPATH`` shadowing.

This package is deliberately separate from :mod:`scitex_agent_container`.
The console script can therefore import this installed bootstrap before a
stale checkout on ``PYTHONPATH`` selects the SAC package that performs the
build.  All non-build commands pass straight through (:mod:`._cli`).

One command leaves earlier. Every agent runs ``event ingest KIND`` as a hook on
every tool call, and loading the CLI cost far more than the line it writes. For
exactly that command only the event log module is loaded, without the CLI and
without the ``__init__`` of the packages around it. Whatever does not fit goes
through the CLI, so nothing here may import more than ``sys`` at the top.
"""

import sys

_EVENT_KINDS = ("pretool", "posttool", "prompt", "stop", "other")

_FROM_CLI = (
    "ImageBuildSourceMismatch",
    "_load_cli",
    "assert_image_build_source_authority",
)

#: Variables that decide which file an event goes to. ``config.yaml`` can set
#: defaults for them (``spec.fleet_default_env``), and only the CLI applies those.
_LOG_VARIABLES = ("SCITEX_DIR", "SCITEX_AGENT_CONTAINER_AGENT", "CLAUDE_AGENT_ID")


def _event_kind(argv):
    """KIND if ``argv`` is exactly ``event ingest KIND``, else an empty string."""
    if len(argv) != 3 or argv[:2] != ["event", "ingest"]:
        return ""
    kind = argv[2].lower()
    return kind if kind in _EVENT_KINDS else ""


def _add_package(name, path=None):
    """Register package ``name`` without running its ``__init__``."""
    for finder in sys.meta_path:
        spec = finder.find_spec(name, path)
        if spec is not None:
            break
    package = type(sys)(name)
    package.__path__ = list(spec.submodule_search_locations)
    sys.modules[name] = package
    return package


def _load_ingest():
    """The function that stores an event, or None if the CLI has to do it."""
    before = set(sys.modules)
    if before & {"scitex_config", "scitex_agent_container"}:
        return None
    # stx-allow: fallback (reason: another layout of a package only means that the CLI stores the event, as it always did; stdin is still unread here)
    try:
        config = _add_package("scitex_config")
        ecosystem = _add_package("scitex_config._ecosystem", config.__path__)
        from scitex_config._ecosystem import _local_state

        ecosystem.local_state = _local_state
        settings = _local_state.path("agent-container", "config.yaml")
        text = settings.read_text() if settings.exists() else ""
        if not any(name in text for name in _LOG_VARIABLES):
            _add_package("scitex_agent_container")
            from scitex_agent_container._state.event_log import ingest_stdin

            return ingest_stdin
    except Exception:
        pass
    for name in set(sys.modules) - before:
        if name.startswith(("scitex_config", "scitex_agent_container")):
            del sys.modules[name]
    return None


def __getattr__(name):
    """Resolve the console object without importing SAC before the guard."""
    if name == "cli_entry_point":
        kind = _event_kind(sys.argv[1:])
        ingest = _load_ingest() if kind else None
        if ingest is None:
            from ._cli import _load_cli

            command = _load_cli()
        else:
            command = lambda: ingest(kind)  # noqa: E731
        # Kept, because ``from ... import cli_entry_point`` asks twice.
        globals()[name] = command
        return command
    if name in _FROM_CLI:
        module = f"{__name__}._cli"
        __import__(module)
        return getattr(sys.modules[module], name)
    raise AttributeError(name)


__all__ = [
    "ImageBuildSourceMismatch",
    "assert_image_build_source_authority",
    "cli_entry_point",
]
