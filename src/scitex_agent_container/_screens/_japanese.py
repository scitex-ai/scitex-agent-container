"""The lines of the alarm in Japanese.

The memory and the output stay English; only the finished line is put into other
words. A phrase that is missing here stays English, so nothing is lost.
"""

from __future__ import annotations

import re

_PHRASES = (
    # What a session stands at.
    (r"stands at the usage-limit menu", "利用上限のメニューで止まっています"),
    (
        r"asks for a permission, nothing was granted",
        "許可を求めて止まっています。許可はしていません",
    ),
    (
        r"asked for a permission (\d+) times within an hour, nothing was granted",
        r"1時間に\1回、許可を求めました。許可はしていません",
    ),
    (
        r"stands at the question how to resume its conversation",
        "会話の再開方法を選ぶ画面で止まっています",
    ),
    (
        r"stands at a question that sac does not answer",
        "sac が答えない質問で止まっています",
    ),
    (
        r"stopped at its usage limit, no menu is open",
        "利用上限で止まっています。メニューは開いていません",
    ),
    (r"no sign of life for (\d+) min", r"\1分間、動きがありません"),
    # That it is over.
    (r"shows signs of life again", "再び動いています"),
    (r"works again", "作業を再開しました"),
    (
        r"the question is gone, it is not busy now",
        "質問は消えました。今は作業していません",
    ),
    (r"its session is gone", "セッションがなくなりました"),
    # What sac did.
    (
        r"sac closed the usage-limit menu, but it does not work yet",
        "利用上限のメニューを閉じましたが、まだ作業していません",
    ),
    (r"the key that sac sent did not help", "sac のキー操作では変わりませんでした"),
    (
        r"no key was sent, somebody scrolls there",
        "画面がスクロール中のため、キーは送っていません",
    ),
    (r"would close the menu with Esc if it has quota", "残量があれば Esc で閉じます"),
    (r"would answer No", "「いいえ」と答えます"),
    (r"would choose the full session", "会話全体の再開を選びます"),
    # Agents that finished.
    (
        r"idle again after (\d+) messages, it needs new work",
        r"\1回声をかけましたが、また手が空いています。新しい仕事が必要です",
    ),
    (
        r"idle for (\d+) min, the message to go on was not taken",
        r"\1分間手が空いています。続けるよう伝える文は届きませんでした",
    ),
    (
        r"idle for (\d+) min, sac told it to go on",
        r"\1分間手が空き、続けるよう伝えました",
    ),
    (r"idle for (\d+) min, would tell it to go on", r"\1分間手が空いています"),
    (
        r"idle for (\d+) min, it needs new work",
        r"\1分間手が空いています。新しい仕事が必要です",
    ),
    (
        r"idle for (\d+) min, nothing could be typed now",
        r"\1分間手が空いています。今は入力できませんでした",
    ),
    (r"at its prompt, how long is not known", "入力待ちです。いつからかは不明です"),
    (
        r"Claude Code is not the running program there, nothing was typed",
        "Claude Code が動いていないため、何も入力していません",
    ),
    (r"shows the same pane as another session", "別のセッションと同じ画面です"),
    (r"could not be told to go on: ", "続けるよう伝えられませんでした: "),
    # Its account and its traces.
    (r"its account is not known", "アカウントは不明です"),
    (r"account (\S+): quota not asked", r"アカウント \1: 残量は未確認"),
    (
        r"account (\S+): its quota is not known, no stored login",
        r"アカウント \1: 残量は不明(保存されたログインなし)",
    ),
    (r"account (\S+): ok", r"アカウント \1: 利用可"),
    (r"account (\S+): not usable now", r"アカウント \1: 今は利用不可"),
    (r"account (\S+): not known", r"アカウント \1: 不明"),
    (r"(\d+)% used", r"\1% 使用済み"),
    (r"resets in (-?\d+) h", r"\1時間後に回復"),
    (r"transcript unknown", "会話記録は不明"),
    (r"transcript (\d+) min ago", r"会話記録は\1分前"),
    (r"status file (\d+) min ago", r"状況ファイルは\1分前"),
    (r"\((\d+) min\)", r"(\1分)"),
)


def in_japanese(line: str) -> str:
    """``name: what a person must hear`` with the second part in Japanese."""
    name, colon, text = line.partition(": ")
    for english, japanese in _PHRASES:
        text = re.sub(english, japanese, text)
    return name + colon + text


__all__ = ["in_japanese"]
