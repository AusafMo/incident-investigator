"""Which Slack channel a report goes to: on-call, or a private review channel in shadow mode.

With no bot token every message stays on the local synthetic Slack (saved under runs/<id>/slack.json), on a
channel named for the mode, so shadow routing can be checked offline.
"""

import logging
from dataclasses import dataclass

from incident_investigator.config import Settings

SYNTHETIC_ON_CALL, SYNTHETIC_REVIEW = "C-INCIDENTS", "C-REVIEW"
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SlackRoute:
    channel: str
    token: str | None  # None: the local synthetic Slack
    shadow: bool
    note: str = ""

    @property
    def real(self) -> bool:
        return self.token is not None

    @property
    def mode(self) -> str:
        return "shadow" if self.shadow else "on_call"


def _token(settings: Settings) -> str | None:
    token = settings.slack_bot_token.get_secret_value() if settings.slack_bot_token else ""
    return token or None


def report_route(settings: Settings) -> SlackRoute:
    """Fails closed: shadow mode with no review channel keeps reports local rather than posting to on-call."""
    token = _token(settings)
    if settings.report_mode == "shadow":
        if token and settings.slack_shadow_channel_id:
            return SlackRoute(settings.slack_shadow_channel_id, token, shadow=True)
        note = ("REPORT_MODE=shadow but SLACK_SHADOW_CHANNEL_ID is not set: reports stay on the local synthetic "
                "Slack and are not sent to the on-call channel") if token else ""
        if note:
            log.warning(note)
        return SlackRoute(SYNTHETIC_REVIEW, None, shadow=True, note=note)
    if token and settings.slack_channel_id:
        return SlackRoute(settings.slack_channel_id, token, shadow=False)
    return SlackRoute(SYNTHETIC_ON_CALL, None, shadow=False)


def review_route(settings: Settings) -> SlackRoute | None:
    """The daily review goes to the review channel when there is one, otherwise on-call; None without a token."""
    token = _token(settings)
    channel = settings.slack_shadow_channel_id or settings.slack_channel_id
    if not token or not channel:
        return None
    return SlackRoute(channel, token, shadow=channel == settings.slack_shadow_channel_id)
