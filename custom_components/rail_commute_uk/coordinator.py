"""Fetch the boards and plan both directions."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    LineStatus,
    RailAuthError,
    RailError,
    RailRateLimitError,
    fetch_board,
    fetch_elizabeth_status,
)
from .const import (
    CONF_CHANGE,
    CONF_HOME,
    CONF_LONDON,
    CONF_MIN_CHANGE,
    CONF_NAMES,
    CONF_OFF_PEAK,
    CONF_RAILCARD,
    CONF_SPLITS,
    CONF_TICKET,
    DEFAULT_MIN_CHANGE,
    DOMAIN,
    MAX_OFFSET,
    OFF_PEAK_NONE,
    PAGE_SIZE,
    TICKET_ANY,
    UPDATE_INTERVAL,
)
from .planner import Plan, Service, make_plan, merge, minutes, parse_board
from .restrictions import OFF_PEAK, make_rule

_LOGGER = logging.getLogger(__name__)

type RailCommuteConfigEntry = ConfigEntry[RailCommuteCoordinator]


@dataclass(slots=True)
class RailCommuteData:
    """Everything the entities need."""

    to_work: Plan
    to_home: Plan
    elizabeth: LineStatus | None


class RailCommuteCoordinator(DataUpdateCoordinator[RailCommuteData]):
    """Poll live departures."""

    config_entry: RailCommuteConfigEntry

    def __init__(self, hass: HomeAssistant, entry: RailCommuteConfigEntry) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self._session = async_get_clientsession(hass)

    @property
    def ticket(self) -> str:
        """Return the ticket in use: a split station code, or any."""
        splits: list[str] = self.config_entry.data[CONF_SPLITS]
        default = splits[0] if splits else TICKET_ANY
        ticket = self.config_entry.options.get(CONF_TICKET, default)
        return ticket if ticket in splits else TICKET_ANY

    @property
    def off_peak_code(self) -> str:
        """Return the off-peak restriction code in use, or none."""
        code = self.config_entry.options.get(CONF_OFF_PEAK, OFF_PEAK_NONE)
        return code if code in OFF_PEAK else OFF_PEAK_NONE

    @property
    def railcard(self) -> bool:
        """Return whether the ticket has a Network Railcard discount."""
        return bool(self.config_entry.options.get(CONF_RAILCARD, False))

    async def async_set_option(self, key: str, value: str | bool) -> None:
        """Remember a choice about the ticket and plan again."""
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            options={**self.config_entry.options, key: value},
        )
        await self.async_refresh()

    async def _board(
        self, crs: str, calling_at: str, start: datetime, end: datetime
    ) -> list[Service]:
        """Fetch a time range, in as many pages as it needs."""
        now = dt_util.utcnow()
        offset = min(MAX_OFFSET, max(0, minutes(start - now)))
        services: list[Service] = []
        for _ in range(4):
            page = parse_board(
                await fetch_board(
                    self._session,
                    self.config_entry.data[CONF_API_KEY],
                    crs,
                    calling_at,
                    offset,
                ),
                now,
            )
            services += page
            if len(page) < PAGE_SIZE:
                break
            last = max(item.scheduled for item in page)
            following = minutes(last - now)
            if last >= end or following <= offset or following > MAX_OFFSET:
                break
            offset = following
        return merge(services)

    async def _plan(self, origin: str, destination: str, near_home: bool) -> Plan:
        """Plan one direction."""
        data = self.config_entry.data
        change: str = data[CONF_CHANGE]
        split = None if self.ticket == TICKET_ANY else self.ticket
        min_change = timedelta(
            minutes=self.config_entry.options.get(CONF_MIN_CHANGE, DEFAULT_MIN_CHANGE)
        )
        now = dt_util.utcnow()
        rule = make_rule(
            OFF_PEAK.get(self.off_peak_code),
            self.railcard,
            to_london=near_home,
            ticket_from=split,
        )

        # Splits lie between the change and London, so on that leg ask only
        # for trains that call there. The API returns 10 trains at a time.
        first_filter = change if near_home else split or change
        second_filter = split or destination if near_home else destination

        departures = await self._board(
            origin, first_filter, now, now + timedelta(minutes=90)
        )
        arrivals = [
            path[-1].expected
            for item in departures
            if not item.cancelled and (path := item.path_to(change))
        ]
        connections: list[Service] = []
        if arrivals:
            # With time limits the first valid train may be the last one listed.
            arrivals.sort()
            last = arrivals[-1] if rule else arrivals[:5][-1]
            connections = await self._board(
                change,
                second_filter,
                min(arrivals),
                last + timedelta(minutes=30),
            )
        return make_plan(
            departures,
            connections,
            change=change,
            destination=destination,
            split=split,
            split_name=data[CONF_NAMES].get(split),
            min_change=min_change,
            now=now,
            rule=rule,
            origin=origin,
        )

    async def _async_update_data(self) -> RailCommuteData:
        """Fetch everything."""
        home = self.config_entry.data[CONF_HOME]
        london = self.config_entry.data[CONF_LONDON]
        try:
            to_work = await self._plan(home, london, near_home=True)
            to_home = await self._plan(london, home, near_home=False)
        except RailAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except RailRateLimitError as err:
            raise UpdateFailed(str(err), retry_after=err.retry_after) from err
        except RailError as err:
            raise UpdateFailed(str(err)) from err
        return RailCommuteData(
            to_work, to_home, await fetch_elizabeth_status(self._session)
        )
