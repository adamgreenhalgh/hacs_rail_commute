"""Network Railcard switch."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_RAILCARD
from .coordinator import RailCommuteConfigEntry
from .entity import RailCommuteEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RailCommuteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switch."""
    async_add_entities([RailcardSwitch(entry.runtime_data, "network_railcard")])


class RailcardSwitch(RailCommuteEntity, SwitchEntity):
    """Whether the ticket was bought with a Network Railcard."""

    @property
    def available(self) -> bool:
        """Stay usable when the feed is down."""
        return True

    @property
    def is_on(self) -> bool:
        """Return whether the railcard is in use."""
        return self.coordinator.railcard

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Apply the railcard's limits."""
        await self.coordinator.async_set_option(CONF_RAILCARD, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Ignore the railcard's limits."""
        await self.coordinator.async_set_option(CONF_RAILCARD, False)
