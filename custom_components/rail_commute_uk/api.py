"""Clients for the Rail Data Marketplace and TfL."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import BOARD_URL, PAGE_SIZE, TFL_STATUS_URL

TIMEOUT = ClientTimeout(total=20)


class RailError(Exception):
    """The API could not be used."""


class RailAuthError(RailError):
    """The API key was rejected."""


class RailRateLimitError(RailError):
    """Too many requests."""

    def __init__(self, retry_after: int) -> None:
        """Store how long to wait."""
        super().__init__("Rate limited by the Rail Data Marketplace")
        self.retry_after = retry_after


class RailRequestError(RailError):
    """The API rejected the request, for example an unknown station."""


@dataclass(frozen=True, slots=True)
class LineStatus:
    """The state of a TfL line."""

    description: str
    good: bool
    reason: str | None


async def fetch_board(
    session: ClientSession,
    api_key: str,
    crs: str,
    calling_at: str | None = None,
    offset: int = 0,
) -> dict[str, Any]:
    """Fetch departures, with calling points, from one station."""
    params: dict[str, str | int] = {
        "numRows": PAGE_SIZE,
        "timeOffset": offset,
        "timeWindow": 120,
    }
    if calling_at:
        params |= {"filterCrs": calling_at, "filterType": "to"}
    try:
        async with session.get(
            BOARD_URL.format(crs=crs),
            params=params,
            headers={"x-apikey": api_key},
            timeout=TIMEOUT,
        ) as response:
            if response.status in (401, 403):
                raise RailAuthError("API key rejected")
            if response.status == 429:
                retry = response.headers.get("Retry-After", "")
                raise RailRateLimitError(int(retry) if retry.isdigit() else 300)
            if response.status in (400, 404):
                raise RailRequestError(f"Request for {crs} was rejected")
            if response.status != 200:
                raise RailError(f"API returned HTTP {response.status}")
            data = await response.json(content_type=None)
    except (ClientError, TimeoutError, ValueError) as err:
        raise RailError(f"Could not read departures: {type(err).__name__}") from err
    if not isinstance(data, dict):
        raise RailError("API returned an unexpected response")
    return data


async def fetch_elizabeth_status(session: ClientSession) -> LineStatus | None:
    """Fetch the Elizabeth line status, or None if TfL is unavailable."""
    try:
        async with session.get(TFL_STATUS_URL, timeout=TIMEOUT) as response:
            if response.status != 200:
                return None
            data = await response.json(content_type=None)
        statuses = data[0]["lineStatuses"]
        # 10 is a good service; lower numbers are worse.
        worst = min(statuses, key=lambda item: item["statusSeverity"])
        return LineStatus(
            description=worst["statusSeverityDescription"],
            good=worst["statusSeverity"] >= 10,
            reason=worst.get("reason"),
        )
    except (ClientError, TimeoutError, ValueError, LookupError, TypeError):
        return None
