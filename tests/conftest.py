"""Test helpers: a small fake timetable served in the API's format."""

from datetime import UTC, datetime
from typing import Any

import pytest

NOW = datetime(2026, 12, 29, 7, 0, tzinfo=UTC)
NAMES = {
    "DID": "Didcot Parkway",
    "RDG": "Reading",
    "TWY": "Twyford",
    "MAI": "Maidenhead",
    "PAD": "London Paddington",
}


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Load integrations from custom_components."""


def train(
    std: str,
    calls: list[tuple],
    *,
    etd: str = "On time",
    dest: str = "PAD",
    platform: str | None = "4",
) -> dict[str, Any]:
    """Build a train. Calls are (code, scheduled[, live])."""
    return {
        "std": std,
        "etd": etd,
        "platform": platform,
        "operator": "Great Western Railway",
        "isCancelled": etd == "Cancelled",
        "length": 8,
        "serviceID": f"{std}{dest}{calls[0][0]}",
        "destination": [{"locationName": NAMES[dest], "crs": dest}],
        "subsequentCallingPoints": [
            {
                "callingPoint": [
                    {
                        "locationName": NAMES.get(call[0], call[0]),
                        "crs": call[0],
                        "st": call[1],
                        "et": call[2] if len(call) > 2 else "On time",
                        "isCancelled": len(call) > 2 and call[2] == "Cancelled",
                    }
                    for call in calls
                ]
            }
        ],
    }


def board(crs: str, *trains: dict[str, Any]) -> dict[str, Any]:
    """Build a board."""
    return {"crs": crs, "locationName": NAMES[crs], "trainServices": list(trains)}
