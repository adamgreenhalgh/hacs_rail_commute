"""Ticket selector."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_NAMES, CONF_SPLITS, TICKET_ANY
from .coordinator import RailCommuteConfigEntry, RailCommuteCoordinator
from .entity import RailCommuteEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RailCommuteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the selector."""
    async_add_entities([TicketSelect(entry.runtime_data)])


class TicketSelect(RailCommuteEntity, SelectEntity):
    """Choose the ticket, which decides which trains count."""

    def __init__(self, coordinator: RailCommuteCoordinator) -> None:
        """Initialise the selector."""
        super().__init__(coordinator, "ticket")
        data = coordinator.config_entry.data
        self._labels = {
            crs: f"Split at {data[CONF_NAMES].get(crs, crs)}"
            for crs in data[CONF_SPLITS]
        } | {TICKET_ANY: "Any train"}
        self._attr_options = list(self._labels.values())

    @property
    def available(self) -> bool:
        """Stay usable when the feed is down."""
        return True

    @property
    def current_option(self) -> str:
        """Return the ticket in use."""
        return self._labels[self.coordinator.ticket]

    async def async_select_option(self, option: str) -> None:
        """Change the ticket."""
        ticket = next(key for key, label in self._labels.items() if label == option)
        await self.coordinator.async_set_ticket(ticket)
