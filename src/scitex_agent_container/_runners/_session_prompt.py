"""Send a prompt to the Claude SDK and recognise the result that answers it.

Claude also starts turns by itself, for example when a background command ends
or was lost in a restart. Such a turn has its own result, which can arrive
before the answer to our prompt. Taking the first result would return an empty
or a wrong reply, and shift every later reply by one.

So each prompt carries a uuid, and a result names the prompts it took in
(``claude_agent_sdk.types.MessageOrigin`` documents this).
"""

from __future__ import annotations

import uuid
from typing import Any, AsyncIterator

__all__ = ["answers", "receive_until_answer", "send_prompt"]


async def send_prompt(client: Any, text: str) -> str:
    """Send ``text`` as a user message; return the uuid it was sent with."""
    prompt_id = str(uuid.uuid4())

    async def message() -> AsyncIterator[dict]:
        yield {
            "type": "user",
            "message": {"role": "user", "content": text},
            "parent_tool_use_id": None,
            "uuid": prompt_id,
        }

    await client.query(message())
    return prompt_id


def answers(result: Any, prompt_id: str) -> bool:
    """False only for the result of a turn that did not take in our prompt.

    A result that names no prompts and no origin comes from an older CLI, where
    ours is the only turn we can assume.
    """
    named = getattr(result, "user_message_uuids", None) or []
    if prompt_id in (*named, getattr(result, "user_message_uuid", None)):
        return True
    origin = getattr(result, "origin", None) or {}
    return origin.get("kind", "human") == "human"


async def receive_until_answer(
    client: Any, prompt_id: str, result_type: type
) -> AsyncIterator[Any]:
    """Every message up to and including the result that answers the prompt."""
    answered = False
    while not answered:
        # receive_response() ends at ANY result; ending without one means that
        # the stream itself has ended.
        answered = True
        async for msg in client.receive_response():
            if isinstance(msg, result_type):
                answered = answers(msg, prompt_id)
            yield msg
