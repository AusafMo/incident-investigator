"""Slack delivery with the official `slack_sdk` client.

Points at slack.com when a bot token is configured; otherwise at the local synthetic Slack, which
serves the same Web API endpoints. The client is synchronous, so calls run in a worker thread.
"""

import asyncio
from typing import Any

from slack_sdk import WebClient


class SlackNotifier:
    def __init__(self, *, token: str, channel: str, base_url: str | None = None) -> None:
        self.channel = channel
        self.client = WebClient(token=token, base_url=base_url or WebClient.BASE_URL)

    async def post(self, text: str, *, blocks: list[dict[str, Any]] | None = None,
                   thread_ts: str | None = None) -> str:
        response = await asyncio.to_thread(self.client.chat_postMessage, channel=self.channel, text=text,
                                           blocks=blocks, thread_ts=thread_ts)
        return response["ts"]

    async def update(self, ts: str, text: str, *, blocks: list[dict[str, Any]] | None = None) -> None:
        await asyncio.to_thread(self.client.chat_update, channel=self.channel, ts=ts, text=text, blocks=blocks)
