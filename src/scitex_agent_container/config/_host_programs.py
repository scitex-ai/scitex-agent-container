"""``spec.host_programs`` — the host programs an agent may start.

An agent whose group may use ``POST /v1/host_exec`` can start any host
command. This optional field narrows that to named programs::

    spec:
      host_programs:
        - [bash, /home/me/bin/send.sh]
        - [python3, /home/me/bin/anywhere.py]

Field absent = no narrowing. ``[]`` = no host command at all. Each entry is
the beginning of an argv: a request is permitted when its first elements are
exactly the elements of one entry. Further elements are the program's own
arguments. Nothing is joined, expanded or resolved.

An entry must name ONE program. ``[bash]`` or ``[ssh]`` names all of them, so
:func:`host_program_problems` refuses such entries. The name lists below catch
mistakes; they cannot know every program that starts others (``git``,
``find -exec``, ``make``). Whoever writes the list judges those.

Pure functions, except that a path in a program position is looked up once to
see whether it is a link to a shell or launcher. The listener's side is
:mod:`.._listen._host_exec_programs`.
"""

from __future__ import annotations

import json
import os
import re

__all__ = [
    "FIELD",
    "decode_host_programs",
    "encode_host_programs",
    "host_program_problems",
    "parse_host_programs",
    "permits",
]

FIELD = "spec.host_programs"

#: They run whatever script they are given: the script must be named.
_INTERPRETERS = frozenset(
    "sh bash dash ash ksh mksh zsh fish csh tcsh pwsh python pypy ipython perl "
    "ruby node nodejs deno bun php lua luajit tclsh wish expect guile r rscript "
    "julia octave awk gawk mawk nawk osascript".split()
)

#: They run whatever command follows them, here or elsewhere. No argument
#: makes such an entry narrow, e.g. ``ssh host /x.sh ';' rm`` runs ``rm``.
_LAUNCHERS = frozenset(
    "env ssh mosh sudo doas su runuser pkexec xargs parallel systemd-run "
    "systemd-inhibit nohup setsid nice ionice chrt taskset timeout time stdbuf "
    "unbuffer script watch flock strace ltrace gdb chroot unshare nsenter "
    "setpriv capsh busybox toybox exec eval command tmux screen at batch "
    "docker podman nerdctl apptainer singularity kubectl srun sbatch salloc "
    "npx uv uvx pipx poetry conda mamba micromamba rtk".split()
)


def _kind(name: str) -> str:
    base = re.sub(r"[-.\d]+$", "", os.path.basename(name).lower())
    if base in _LAUNCHERS:
        return "launcher"
    return "interpreter" if base in _INTERPRETERS else ""


def _program_kind(program: str) -> str:
    """Classify by name, then by the name of the file a link points to."""
    kind = _kind(program)
    if kind or not os.path.isabs(program):
        return kind
    return _kind(os.path.realpath(program))


def _path_problem(element: str) -> str:
    if element.startswith("~"):
        return "'~' is not expanded; write the absolute path"
    if ".." in element.split("/"):
        return "a path with '..' is refused; write the path it leads to"
    if element.startswith("./"):
        return "a relative path is refused; write the absolute path"
    if element.startswith("/") and (
        element.startswith("//") or os.path.normpath(element) != element
    ):
        return f"write the path in its plain form, {_plain(element)!r}"
    return ""


def _plain(path: str) -> str:
    return "/" + os.path.normpath(path).lstrip("/")


def _entry_problem(entry: object) -> str:
    if not isinstance(entry, list):
        return "must be a list of argv elements, e.g. [bash, /path/send.sh]"
    if not entry:
        return "is empty, which would permit every program"
    for element in entry:
        if not isinstance(element, str) or not element.strip():
            return f"has an element that is no non-empty string: {element!r}"
        problem = _path_problem(element)
        if problem:
            return f"element {element!r}: {problem}"
    program = entry[0]
    if "/" in program and not os.path.isabs(program):
        return f"element {program!r}: a program is a bare name or an absolute path"
    kind = _program_kind(program)
    if kind == "launcher":
        return (
            f"{program!r} runs any command given to it, so this entry would "
            "permit every program. Name the program itself, or put the call "
            "into a script and name that script"
        )
    if kind == "interpreter" and (len(entry) < 2 or not os.path.isabs(entry[1])):
        return (
            f"{program!r} runs any script given to it, so the next element "
            "must be the absolute path of one script (no option such as -c "
            f"or -m), e.g. [{os.path.basename(program)}, /path/to/script]"
        )
    return ""


def host_program_problems(value: object) -> list[str]:
    """Error texts for a WRITTEN field value; empty = valid."""
    if not isinstance(value, list):
        return [
            f"{FIELD} must be a list of programs, got {type(value).__name__}. "
            "Remove the field for no restriction; write [] for no host command."
        ]
    problems = ((i, _entry_problem(entry)) for i, entry in enumerate(value))
    return [f"{FIELD}[{i}] {problem}." for i, problem in problems if problem]


def parse_host_programs(spec: dict) -> list[list[str]] | None:
    """The list in force, or ``None`` when the field is absent.

    ``None`` (no restriction) and ``[]`` (nothing permitted) are opposites. A
    field written without a value is an error, not a third meaning. Raises
    :class:`ValueError` on any invalid value.
    """
    if "host_programs" not in spec:
        return None
    value = spec["host_programs"]
    problems = host_program_problems(value)
    if problems:
        raise ValueError(" ".join(problems))
    return [list(entry) for entry in value]


def permits(programs: list[list[str]], argv: list[str]) -> bool:
    """True iff ``argv`` begins with exactly the elements of one entry."""
    return any(argv[: len(entry)] == entry for entry in programs)


def encode_host_programs(programs: list[list[str]] | None) -> str:
    """Text for the policy row. ``""`` = the spec has no list."""
    if programs is None:
        return ""
    return json.dumps(parse_host_programs({"host_programs": programs}))


def decode_host_programs(raw: str) -> list[list[str]] | None:
    """Reverse of :func:`encode_host_programs`; raises on a damaged value."""
    if raw == "":
        return None
    return parse_host_programs({"host_programs": json.loads(raw)})
