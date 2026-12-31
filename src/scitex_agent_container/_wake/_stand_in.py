"""A small program with the input box of Claude Code or of Codex; no model behind it.

``python -I _stand_in.py claude|codex FOLDER [KEPT]``, in a window of tmux. It shows
every text it was sent above its box and adds it as one JSON line to ``FOLDER/sent``.
``KEPT`` is a text that somebody typed there and did not send. While ``FOLDER/deaf``
exists it ignores Enter; while ``FOLDER/busy`` exists it looks as if it worked.

Drawn after Claude Code 2.1.358 and Codex 0.180.0. A real program can change; this one
then still looks as before.
"""

import json
import os
import sys
import tty

BEGIN, END = "\x1b[200~", "\x1b[201~"


def rows_of(kind, history, box, busy):
    rule = "─" * 60
    if kind == "claude":
        head = ["✻ Wandering… (12s · ↓ 815 tokens)"] if busy else []
        box = box or "\x1b[2mTry a suggestion\x1b[0m"
        end = [rule, f"❯\u00a0{box}", rule, "  ⏵⏵ bypass permissions on"]
        return [f"❯ {text}" for text in history] + head + end
    head = ["• Working (12s • esc to interrupt)"] if busy else []
    # While it works and holds text, Codex shows a grey hint in place of its footer.
    footer = "  GPT-6.2 Sol medium · /work"
    if busy and box:
        footer = "\x1b[2m  tab to queue message\x1b[0m"
    box = box.replace("\n", "\r\n  ") or "\x1b[2mAsk Codex to do anything\x1b[0m"
    end = ["", f"\x1b[1m›\x1b[0m {box}", "", footer]
    return [f"› {text}" for text in history] + head + end


def in_the_box(kind, pasted, number):
    """What the box shows in place of a paste."""
    if kind == "claude" and "\n" in pasted:
        return f"[Pasted text #{number} +{pasted.count(chr(10))} lines]"
    if kind == "codex" and len(pasted) > 1000:
        return f"[Pasted Content {len(pasted)} chars]"
    return pasted


def main(kind, folder, kept=""):
    tty.setraw(0)
    os.write(1, b"\x1b[?2004h")
    text = shown = kept
    history, pastes, waiting = [], 0, b""
    while True:
        busy = os.path.exists(os.path.join(folder, "busy"))
        above = [sent.replace("\n", "\r\n") for sent in history]
        rows = rows_of(kind, above, shown, busy)
        os.write(1, ("\x1b[H\x1b[2J" + "\r\n".join(rows)).encode())
        waiting += os.read(0, 65536)
        if waiting.startswith(BEGIN.encode()) and END.encode() not in waiting:
            continue
        keys, waiting = waiting.decode("utf-8", "replace"), b""
        while keys:
            if keys.startswith(BEGIN):
                pasted, _, keys = keys[len(BEGIN) :].partition(END)
                pastes += 1
                text += pasted
                shown += in_the_box(kind, pasted, pastes)
                continue
            key, keys = keys[0], keys[1:]
            if key != "\r":
                text, shown = text + key, shown + key
            elif text and not os.path.exists(os.path.join(folder, "deaf")):
                with open(os.path.join(folder, "sent"), "a", encoding="utf-8") as file:
                    file.write(json.dumps(text) + "\n")
                history.append(text)
                text = shown = ""


if __name__ == "__main__":
    main(*sys.argv[1:])
