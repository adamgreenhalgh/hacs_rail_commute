"""Tests that run the integration inside Home Assistant."""

import re
from pathlib import Path

import pytest
import yaml
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.template import Template
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.rail_commute_uk.const import DOMAIN, TFL_STATUS_URL

from .conftest import NOW, board, train

BASE = "https://api1.raildata.org.uk/.*/GetDepBoardWithDetails/"
USER_INPUT = {
    "api_key": " key ",
    "home": "did",
    "change": "RDG",
    "london": "PAD",
    "splits": "twy, mai",
    "onward_name": "Farringdon",
}


def mock_boards(aioclient_mock: AiohttpClientMocker, severity: int = 10) -> None:
    """Serve a morning's trains."""
    boards = {
        "DID": board(
            "DID",
            train("07:10", [("RDG", "07:15")], dest="RDG", platform="4"),
            train("07:40", [("RDG", "07:45")], dest="RDG", platform="4"),
        ),
        "PAD": board(
            "PAD", train("07:20", [("TWY", "07:50"), ("RDG", "07:57")], dest="RDG")
        ),
        "TWY": board("TWY"),
        "MAI": board("MAI"),
    }
    for crs, data in boards.items():
        aioclient_mock.get(re.compile(BASE + crs), json=data)
    fast = train("07:22", [("PAD", "07:47")], platform="10")
    semi = train("07:25", [("TWY", "07:31"), ("PAD", "07:58")], platform="11")
    semi_later = train("07:55", [("TWY", "08:01"), ("PAD", "08:28")], platform="11")
    home = train("08:05", [("DID", "08:09")], dest="RDG")
    # The API filters by calling point, so the mock does too.
    aioclient_mock.get(
        re.compile(BASE + r"RDG\?.*filterCrs=TWY"), json=board("RDG", semi, semi_later)
    )
    aioclient_mock.get(
        re.compile(BASE + r"RDG\?.*filterCrs=PAD"),
        json=board("RDG", fast, semi, semi_later),
    )
    aioclient_mock.get(
        re.compile(BASE + r"RDG\?.*filterCrs=DID"), json=board("RDG", home)
    )
    aioclient_mock.get(re.compile(BASE + "RDG"), json=board("RDG", fast))
    aioclient_mock.get(
        TFL_STATUS_URL,
        json=[
            {
                "lineStatuses": [
                    {
                        "statusSeverity": severity,
                        "statusSeverityDescription": "Good Service"
                        if severity == 10
                        else "Minor Delays",
                    }
                ]
            }
        ],
    )


@pytest.fixture
async def entry(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> MockConfigEntry:
    """Set up through the UI flow, as a user would."""
    freezer.move_to(NOW)
    await hass.config.async_set_time_zone("Europe/London")
    mock_boards(aioclient_mock)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    assert result["title"] == "Didcot Parkway to Farringdon"
    await hass.async_block_till_done()
    return result["result"]


async def test_entities_and_ticket_switch(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """The ticket decides which connection is used."""
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("select.rail_commute_ticket").state == "Split at Twyford"
    train_state = hass.states.get("sensor.to_work_next_train")
    assert train_state.state == "2026-12-29T07:10:00+00:00"
    first = train_state.attributes["journeys"][0]
    assert first["connection"] == "07:25"
    assert first["arrival"] == "08:18"
    assert hass.states.get("sensor.to_work_route").state == "Change at Reading (10 min)"
    assert (
        hass.states.get("sensor.to_work_leave_by").state == "2026-12-29T07:00:00+00:00"
    )
    assert hass.states.get("sensor.to_home_route").state == "Change at Reading (8 min)"
    assert hass.states.get("binary_sensor.to_work_disruption").state == "off"
    assert hass.states.get("sensor.rail_commute_elizabeth_line").state == "Good Service"

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.rail_commute_ticket", "option": "Any train"},
        blocking=True,
    )
    first = hass.states.get("sensor.to_work_next_train").attributes["journeys"][0]
    assert first["connection"] == "07:22"

    # The choice survives a reload.
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("select.rail_commute_ticket").state == "Any train"


async def test_options_keep_ticket(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Timings apply at once and leave the ticket alone."""
    await entry.runtime_data.async_set_option("ticket", "MAI")
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"walk_minutes": 5, "min_change_minutes": 6, "onward_minutes": 25},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["walk_minutes"] == 5
    assert hass.states.get("select.rail_commute_ticket").state == "Split at Maidenhead"


async def test_disruption(
    hass: HomeAssistant, entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Elizabeth line trouble turns the sensor on."""
    aioclient_mock.clear_requests()
    mock_boards(aioclient_mock, severity=9)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get("binary_sensor.to_work_disruption")
    assert state.state == "on"
    assert state.attributes["reasons"] == ["Elizabeth line: Minor Delays"]


@pytest.mark.parametrize(
    ("status", "error"),
    [(401, "invalid_auth"), (500, "cannot_connect"), (400, "invalid_station")],
)
async def test_flow_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int, error: str
) -> None:
    """Problems are reported on the form."""
    aioclient_mock.get(re.compile(BASE), status=status)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["errors"] == {"base": error}


async def test_rejected_key_and_reauth(
    hass: HomeAssistant, entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """A key that stops working asks for a new one."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(re.compile(BASE), status=401)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1
    aioclient_mock.clear_requests()
    mock_boards(aioclient_mock)
    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {"api_key": "new"}
    )
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.data["api_key"] == "new"


async def test_rate_limit(
    hass: HomeAssistant, entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Rate limiting makes the sensors unavailable, not wrong."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(re.compile(BASE), status=429)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.to_work_next_train").state == "unavailable"


async def test_readme_dashboard(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Every entity in the README dashboard exists, and its cards render."""
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    block = re.search(r"```yaml\n(type: vertical-stack.*?)```", readme, re.S)[1]
    entities, rules, trains = yaml.safe_load(block)["cards"]
    for item in entities["entities"]:
        assert hass.states.get(item["entity"]), item

    def render(card: dict) -> str:
        return Template(card["content"], hass).async_render(parse_result=False)

    text = render(trains)
    assert "| 07:10 | 07:10 | 4 | Change at Reading (10 min) | 08:18 |" in text
    await entry.runtime_data.async_set_option("off_peak_code", "FO")
    await entry.runtime_data.async_set_option("network_railcard", True)
    text = render(rules) + render(trains)
    print(text)
    assert "- Your train must call at Twyford\n- Going in" in text
    assert "- 07:10: Network Railcard: not valid before 10:00" in text
    assert "No trains you can use" in text


async def test_time_limits(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Off-peak and railcard choices hide trains and explain why."""
    # The fixture's date has no off-peak limits, but the railcard still has.
    await entry.runtime_data.async_set_option("off_peak_code", "FO")
    assert hass.states.get("sensor.to_work_next_train").attributes["journeys"]
    rules = hass.states.get("sensor.rail_commute_ticket_rules")
    assert rules.state == "Split at Twyford, off-peak FO"
    assert rules.attributes["off_peak_limits_today"] is False
    assert "leaving Twyford before 09:11" in rules.attributes["rules"][1]

    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.rail_commute_network_railcard"},
        blocking=True,
    )
    state = hass.states.get("sensor.to_work_next_train")
    assert state.state == "unknown"
    assert state.attributes["skipped"][0]["reason"] == (
        "Network Railcard: not valid before 10:00"
    )
    assert hass.states.get("binary_sensor.to_work_disruption").state == "off"

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.rail_commute_time_limits", "option": "No time limits"},
        blocking=True,
    )
    assert entry.runtime_data.off_peak_code == "none"
