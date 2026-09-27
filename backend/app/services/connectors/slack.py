"""Slack connector: KIO's weekly report and approved review summaries, in a channel.

Three ways in, and only the first is offered to customers (ADR-0015):

* **oauth** - the Connect button. Slack installs KIO's app into the workspace and hands back
  a bot token; the user then picks a channel from a list. Nothing is pasted by hand.
* **webhook** - paste one incoming-webhook URL. Kept for development and for connections made
  before OAuth existed.
* **bot** - a pasted bot token plus a channel. Same reason.

The only thing it reads is the list of public channels, so the user can pick one. It never
reads messages and cannot act on the workspace beyond posting KIO's own output.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import httpx

from app.core.resilience import RetryPolicy, breakers, retry_async
from app.services.connectors.base import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorUnavailable,
    Notification,
    NotifyingConnector,
    Resource,
)

log = logging.getLogger(__name__)

T = TypeVar("T")

SLACK_API = "https://slack.com/api"
TIMEOUT = 15.0

# Slack's own error codes, translated into something a person can act on.
_FRIENDLY = {
    "invalid_auth": "Slack rejected the token. Paste a fresh bot token from your Slack app.",
    "account_inactive": "That Slack token belongs to a disabled app or workspace.",
    "token_revoked": "That Slack token was revoked. Reinstall the app and reconnect.",
    "not_in_channel": (
        "The bot is not in that channel. In Slack, run /invite @your-bot in the channel and "
        "try again."
    ),
    "channel_not_found": "No such channel. Check the name, and that the bot can see it.",
    "is_archived": "That channel is archived.",
    "missing_scope": "The Slack app is missing the chat:write scope. Add it and reinstall.",
    "no_permission": "The Slack app is not allowed to post there.",
    "rate_limited": "Slack is rate limiting KIO. It will be retried.",
}

# Incoming webhooks do not answer in JSON. They return a short code in the body, and they
# use 5xx for configuration problems that no amount of retrying will fix - so the body is
# what decides whether an error is permanent, not the status line.
_WEBHOOK_ERRORS = {
    "messages_tab_disabled": (
        "That webhook points at the app's direct-message tab, which is switched off. Either "
        "turn on App Home -> Messages Tab in your Slack app, or create the webhook against a "
        "real channel."
    ),
    "no_service": "That webhook no longer exists. Create a new one in Slack.",
    "no_service_id": "That webhook no longer exists. Create a new one in Slack.",
    "no_team": "That Slack workspace is no longer reachable with this webhook.",
    "team_disabled": "That Slack workspace is disabled.",
    "channel_is_archived": "That webhook's channel is archived.",
    "action_prohibited": "Slack blocked this webhook - check the app's permissions.",
    "invalid_payload": "Slack could not read the message KIO sent.",
    "invalid_token": "That webhook URL is not valid any more.",
}


# Codes that mean the credential itself is gone. Only reconnecting fixes these.
_AUTH_DEAD = frozenset(
    {"invalid_auth", "token_revoked", "account_inactive", "not_authed", "token_expired"}
)
MAX_CHANNELS = 1000


def _friendly(code: str) -> str:
    return _FRIENDLY.get(code, f"Slack refused the request ({code}).")


class SlackConnector(NotifyingConnector):
    provider = "slack"

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        # Injected in tests so no test ever touches the network.
        self._transport = transport
        self._breaker = breakers.get("slack", failure_threshold=4, recovery_timeout=60.0)
        self._retry = RetryPolicy(attempts=3, base_delay=0.5, max_delay=4.0)

    # ---------------------------------------------------------------- transport
    async def _post_api(
        self,
        method: str,
        token: str,
        body: dict[str, Any] | None = None,
        *,
        query: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call a Slack Web API method. Slack answers 200 with ok:false, so status is not enough.

        Read methods such as conversations.list take query parameters, not a JSON body, so
        `query` sends a GET; everything else posts JSON.
        """

        async def once() -> dict[str, Any]:
            headers = {"Authorization": f"Bearer {token}"}
            async with httpx.AsyncClient(timeout=TIMEOUT, transport=self._transport) as client:
                if query is not None:
                    res = await client.get(f"{SLACK_API}/{method}", headers=headers, params=query)
                else:
                    res = await client.post(
                        f"{SLACK_API}/{method}", headers=headers, json=body or {}
                    )
            if res.status_code == 429:
                raise ConnectorUnavailable(_friendly("rate_limited"))
            if res.status_code >= 500:
                raise ConnectorUnavailable("Slack is unavailable right now.")
            data: dict[str, Any] = res.json()
            if not data.get("ok"):
                code = str(data.get("error", "unknown"))
                if code in _AUTH_DEAD:
                    raise ConnectorAuthError(
                        "Slack rejected the access token - it was revoked or has expired. "
                        "Reconnect Slack."
                    )
                # A bad token or a missing channel will not fix itself on a retry.
                raise (ConnectorUnavailable if code == "rate_limited" else ConnectorError)(
                    _friendly(code)
                )
            return data

        return await self._call(once)

    async def _post_webhook(self, url: str, payload: dict[str, Any]) -> None:
        async def once() -> None:
            async with httpx.AsyncClient(timeout=TIMEOUT, transport=self._transport) as client:
                res = await client.post(url, json=payload)
            if res.status_code == 200:
                return
            body = (res.text or "").strip()
            known = _WEBHOOK_ERRORS.get(body)
            if known:  # a settings problem: retrying it just wastes the rate limit
                raise ConnectorError(known)
            if res.status_code == 404:
                raise ConnectorError("That webhook URL no longer exists. Create a new one.")
            if res.status_code == 429 or res.status_code >= 500:
                raise ConnectorUnavailable("Slack is unavailable right now.")
            raise ConnectorError(f"Slack rejected the webhook request ({body or res.status_code}).")

        await self._call(once)

    async def _call(self, fn: Callable[[], Awaitable[T]]) -> T:
        """Run through the retry policy and the Slack circuit breaker."""
        try:
            return await retry_async(
                fn,
                policy=self._retry,
                retry_on=(ConnectorUnavailable, httpx.HTTPError),
                breaker=self._breaker,
            )
        except ConnectorError:
            raise
        except httpx.HTTPError as exc:
            log.warning("slack request failed: %s", type(exc).__name__)
            raise ConnectorUnavailable("Could not reach Slack.") from exc

    # ---------------------------------------------------------------- interface
    async def verify(self, credentials: dict[str, str]) -> str:
        mode = credentials.get("mode")
        if mode == "webhook":
            url = credentials.get("webhook_url", "")
            if not url.startswith("https://hooks.slack.com/"):
                raise ConnectorError("That does not look like a Slack incoming-webhook URL.")
            await self._post_webhook(
                url, {"text": "KIO is connected. This channel will receive your reports."}
            )
            return credentials.get("target_label") or "Slack webhook"

        if mode == "oauth":
            # Just installed: prove the token works, post nothing until a channel is picked.
            auth = await self._post_api("auth.test", credentials.get("bot_token", ""), {})
            return str(auth.get("team") or credentials.get("team_name") or "Slack")

        if mode == "bot":
            token = credentials.get("bot_token", "")
            channel = (credentials.get("channel") or "").strip()
            if not token.startswith("xoxb-"):
                raise ConnectorError("A Slack bot token starts with xoxb-.")
            if not channel:
                raise ConnectorError("Pick the channel KIO should post in.")
            auth = await self._post_api("auth.test", token, {})
            await self._post_api(
                "chat.postMessage",
                token,
                {
                    "channel": channel,
                    "text": "KIO is connected. This channel will receive your reports.",
                },
            )
            team = auth.get("team") or "Slack"
            return f"{team} · {channel if channel.startswith('#') else '#' + channel}"

        raise ConnectorError("Unknown Slack connection type.")

    async def notify(self, credentials: dict[str, str], note: Notification) -> None:
        blocks = _blocks(note)
        fallback = f"{note.title}\n{note.text}"
        mode = credentials.get("mode")
        if mode == "webhook":
            await self._post_webhook(
                credentials["webhook_url"], {"text": fallback, "blocks": blocks}
            )
            return
        if mode in ("bot", "oauth"):
            channel = credentials.get("channel")
            if not channel:
                raise ConnectorError("Pick the Slack channel KIO should post in.")
            await self._post_api(
                "chat.postMessage",
                credentials["bot_token"],
                {"channel": channel, "text": fallback, "blocks": blocks},
            )
            return
        raise ConnectorError("Unknown Slack connection type.")

    async def list_channels(self, credentials: dict[str, str]) -> list[Resource]:
        """Public channels the installed bot can post to, by id. Needs channels:read.

        With chat:write.public the bot can post to any of them without an invite, so the
        list is the whole choice - not only the channels the bot was invited to.
        """
        token = credentials.get("bot_token", "")
        out: list[Resource] = []
        cursor = ""
        while len(out) < MAX_CHANNELS:
            query: dict[str, Any] = {
                "types": "public_channel",
                "exclude_archived": "true",
                "limit": 200,
            }
            if cursor:
                query["cursor"] = cursor
            data = await self._post_api("conversations.list", token, query=query)
            for ch in data.get("channels") or []:
                out.append(
                    Resource(
                        id=str(ch["id"]),
                        name="#" + str(ch.get("name") or ch["id"]),
                        detail="member" if ch.get("is_member") else None,
                    )
                )
            cursor = str((data.get("response_metadata") or {}).get("next_cursor") or "")
            if not cursor:
                break
        return sorted(out, key=lambda r: r.name)

    async def revoke(self, credentials: dict[str, str]) -> None:
        """Uninstall on disconnect. Best effort: a token that is already dead is the goal."""
        token = credentials.get("bot_token", "")
        if credentials.get("mode") != "oauth" or not token:
            return  # a pasted token belongs to the user's own app; KIO does not revoke it
        try:
            await self._post_api("auth.revoke", token, query={})
        except ConnectorError as exc:
            log.info("slack revoke skipped: %s", type(exc).__name__)


def _blocks(note: Notification) -> list[dict[str, Any]]:
    """Slack Block Kit. `text` stays set on the message so notifications still read well."""
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": note.title[:150]}},
        {"type": "section", "text": {"type": "mrkdwn", "text": note.text[:2900]}},
    ]
    if note.url:
        blocks.append(
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Open in KIO"},
                        "url": note.url,
                    }
                ],
            }
        )
    if note.context:
        blocks.append(
            {"type": "context", "elements": [{"type": "mrkdwn", "text": note.context[:300]}]}
        )
    return blocks
