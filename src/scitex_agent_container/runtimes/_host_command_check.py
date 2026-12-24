"""Hook: a host command passes the same hooks as a Bash command.

Hooks that check commands are registered for the tool ``Bash``. sac's
``host_exec_local`` runs a command too, outside the container, and none of them
saw it. This hook hands the command to each of them in the form they know.

* Before the command (PreToolUse) it passes a refusal on.
* After it (PostToolUse) it passes on what they change in the output, such as a
  masked secret.

sac copies this file to ``~/.claude/sac/`` and registers it there. It uses only
the standard library, because the sac inside an image can be older than the one
that writes the settings.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOOL = "Bash"
SHELLS = {"bash", "sh", "dash", "zsh"}


def command_text(argv: list[str]) -> str:
    """The command as one would type it; ``bash -c TEXT`` is just TEXT."""
    if len(argv) > 2 and Path(argv[0]).name in SHELLS:
        for i, word in enumerate(argv[1:-1], start=1):
            if re.fullmatch(r"-[a-z]*c", word):
                return argv[i + 1]
    return shlex.join(argv)


def _matches(matcher: object, tool: str) -> bool:
    if matcher in (None, "", "*"):
        return True
    return re.fullmatch(str(matcher), tool) is not None


def bash_hooks(settings: list[Path], own_tool: str, event_name: str) -> list[dict]:
    """Hooks that would see ``Bash`` and that the host tool itself misses."""
    found: list[dict] = []
    for path in settings:
        if not path.is_file():
            continue
        groups = json.loads(path.read_text(encoding="utf-8")).get("hooks", {})
        for group in groups.get(event_name, []):
            matcher = group.get("matcher")
            if _matches(matcher, TOOL) and not _matches(matcher, own_tool):
                found += [h for h in group["hooks"] if h.get("type") == "command"]
    return found


def _run(hook: dict, payload: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-c", hook["command"]],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=hook.get("timeout", 60),
    )


def refusal(hook: dict, payload: dict) -> str:
    """Why this hook refuses the command, or an empty string."""
    done = _run(hook, payload)
    if done.returncode == 2:
        return done.stderr.strip() or f"refused by {hook['command']}"
    if done.returncode != 0 or not done.stdout.lstrip().startswith("{"):
        return ""
    answer = json.loads(done.stdout)
    own = answer.get("hookSpecificOutput", {})
    if own.get("permissionDecision") == "deny":
        return own.get("permissionDecisionReason") or f"refused by {hook['command']}"
    if answer.get("decision") == "block":
        return answer.get("reason") or f"refused by {hook['command']}"
    return ""


def check(hooks: list[dict], payload: dict) -> int:
    """Refuse the command if one of the hooks does."""
    with ThreadPoolExecutor(max_workers=8) as pool:
        reasons = [r for r in pool.map(lambda h: refusal(h, payload), hooks) if r]
    if not reasons:
        return 0
    sys.stderr.write("\n".join(["Host command refused.", *reasons]) + "\n")
    return 2


def _host_answer(text: str) -> dict | None:
    """sac's answer with the result of a command, or None for any other text."""
    try:
        answer = json.loads(text)
    except ValueError:
        return None
    if isinstance(answer, dict) and isinstance(answer.get("result"), dict):
        return answer
    return None


def rewrite(hooks: list[dict], payload: dict, response: object) -> int:
    """Print the output as the hooks change it; print nothing if they do not.

    The answer is not always sac's JSON: Claude Code moves a call that takes
    longer than two minutes to the background and answers with a sentence. The
    hooks then see that text as the output.
    """
    blocks = response if isinstance(response, list) else [{"text": response}]
    text = "".join(b.get("text") or "" for b in blocks)
    answer = _host_answer(text)
    result = answer["result"] if answer else {"stdout": text}
    seen = {k: result.get(k) or "" for k in ("stdout", "stderr")}
    now, notes = dict(seen), []
    for hook in hooks:
        bash_answer = {**now, "interrupted": False, "isImage": False}
        done = _run(hook, {**payload, "tool_response": bash_answer})
        if done.returncode != 0 or not done.stdout.lstrip().startswith("{"):
            continue
        own = json.loads(done.stdout).get("hookSpecificOutput", {})
        changed = own.get("updatedToolOutput")
        if isinstance(changed, dict):
            now = {k: changed.get(k, now[k]) for k in now}
            notes.append(own.get("additionalContext", ""))
    if now == seen:
        return 0
    result.update(now)
    out = {
        "hookEventName": "PostToolUse",
        "updatedToolOutput": (
            json.dumps(answer, ensure_ascii=False) if answer else result["stdout"]
        ),
        "additionalContext": "\n".join(n for n in notes if n),
    }
    sys.stdout.write(json.dumps({"hookSpecificOutput": out}) + "\n")
    return 0


def main() -> int:
    event = json.load(sys.stdin)
    given = event["tool_input"]
    here = Path(event.get("cwd") or ".")
    settings = [
        Path.home() / ".claude" / "settings.json",
        here / ".claude" / "settings.json",
        here / ".claude" / "settings.local.json",
    ]
    payload = {
        **event,
        "tool_name": TOOL,
        "cwd": given.get("cwd") or str(here),
        # The host tool has a time limit of its own and no background mode, so
        # a hook that only asks for the background has nothing to refuse.
        "tool_input": {
            "command": command_text(given["argv"]),
            "run_in_background": True,
        },
    }
    name = event["hook_event_name"]
    hooks = bash_hooks(settings, event["tool_name"], name)
    if name == "PostToolUse":
        return rewrite(hooks, payload, event.get("tool_response"))
    return check(hooks, payload)


if __name__ == "__main__":
    # stx-allow: fallback (reason: a check that cannot decide must refuse. Any other exit code than 2 would let the command run unchecked.)
    try:
        code = main()
    except Exception as exc:
        sys.stderr.write(f"The host command could not be checked: {exc!r}\n")
        code = 2
    raise SystemExit(code)
