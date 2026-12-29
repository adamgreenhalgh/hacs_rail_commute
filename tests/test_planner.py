"""Planner tests."""

from datetime import UTC, datetime, timedelta

from custom_components.rail_commute_uk.planner import (
    Plan,
    make_plan,
    merge,
    parse_board,
    resolve,
)

from .conftest import NOW, board, train


def plan(first: list, second: list, split: str | None = None, **kwargs) -> Plan:
    options = {
        "change": "RDG",
        "destination": "PAD",
        "split": split,
        "split_name": split,
        "min_change": timedelta(minutes=5),
        "now": NOW,
    } | kwargs
    return make_plan(
        merge(parse_board(board("DID", *first), NOW)),
        merge(parse_board(board("RDG", *second), NOW)),
        **options,
    )


STOPPER = train(
    "07:10", [("RDG", "07:15"), ("TWY", "07:24"), ("MAI", "07:32"), ("PAD", "08:05")]
)
TO_READING = train("07:10", [("RDG", "07:15")], dest="RDG")
FAST = train("07:22", [("PAD", "07:47")], platform="10")
SEMI = train("07:25", [("TWY", "07:31"), ("PAD", "07:58")], platform="11")


def test_any_ticket_takes_the_fast_connection() -> None:
    journey = plan([STOPPER], [FAST, SEMI]).journeys[0]
    assert journey.second.platform == "10"
    assert journey.change_minutes == 7


def test_split_ticket_rejects_the_fast_train() -> None:
    journey = plan([STOPPER], [FAST, SEMI], "TWY").journeys[0]
    assert journey.second.platform == "11"


def test_split_ticket_with_only_fast_connection_is_explained() -> None:
    result = plan([TO_READING], [FAST], "TWY")
    assert not result.journeys
    assert result.skipped[0].kind == "ticket"


def test_direct_preferred_when_change_saves_little() -> None:
    semi = train("07:25", [("TWY", "07:31"), ("PAD", "08:02")])
    assert plan([STOPPER], [semi], "TWY").journeys[0].second is None


def test_cancelled_stop_at_split_station_invalidates_train() -> None:
    skipping = train(
        "07:10", [("RDG", "07:15"), ("TWY", "07:24", "Cancelled"), ("PAD", "08:05")]
    )
    assert not plan([skipping], [], "TWY").journeys
    assert plan([skipping], []).journeys


def test_missed_connection_uses_next_one_and_reports_delay() -> None:
    late = train("07:10", [("RDG", "07:15", "07:21")], etd="07:16", dest="RDG")
    later = train("07:40", [("TWY", "07:46"), ("PAD", "08:12")])
    journey = plan([late], [SEMI, later], "TWY").journeys[0]
    assert journey.second.scheduled == datetime(2026, 12, 29, 7, 40, tzinfo=UTC)
    assert journey.missed.scheduled == datetime(2026, 12, 29, 7, 25, tzinfo=UTC)
    assert journey.delay == 14


def test_cancelled_train_is_skipped() -> None:
    cancelled = train("07:10", [("RDG", "07:15")], etd="Cancelled")
    result = plan([cancelled], [FAST])
    assert not result.journeys
    assert result.skipped[0].kind == "cancelled"


def test_overtaken_train_is_dropped() -> None:
    early = train("07:05", [("RDG", "07:10")], dest="RDG")
    result = plan([early, TO_READING], [FAST])
    assert [item.first.scheduled.minute for item in result.journeys] == [10]
    assert result.skipped[0].kind == "overtaken"


def test_same_train_on_both_boards_is_not_a_change() -> None:
    again = train("07:21", [("TWY", "07:24"), ("MAI", "07:32"), ("PAD", "08:05")])
    journey = plan([STOPPER], [again], "TWY").journeys[0]
    assert journey.second is None


def test_elizabeth_line_platforms_count_as_paddington() -> None:
    lizzie = train("07:25", [("TWY", "07:31"), ("PDX", "08:20")])
    assert plan([TO_READING], [lizzie], "TWY").journeys


def test_return_direction() -> None:
    first = train("07:05", [("TWY", "07:35"), ("RDG", "07:42")], dest="RDG")
    fast = train("07:15", [("RDG", "07:38")], dest="RDG")
    last = train("07:50", [("DID", "07:54")], dest="RDG")
    result = plan([first, fast], [last], "TWY", destination="DID")
    assert len(result.journeys) == 1
    assert result.journeys[0].first.scheduled.minute == 5
    assert result.skipped[0].kind == "ticket"


def test_unknown_delay_is_flagged() -> None:
    held = train("06:50", [("RDG", "06:55", "Delayed")], etd="Delayed", dest="RDG")
    journey = plan([held], [FAST]).journeys[0]
    assert journey.uncertain
    assert journey.departure == NOW


def test_dividing_train_keeps_shared_stops() -> None:
    raw = train("07:10", [("RDG", "07:15"), ("TWY", "07:24"), ("MAI", "07:32")])
    raw["subsequentCallingPoints"].append(
        train("07:24", [("TWY", "07:24"), ("PAD", "08:00")])["subsequentCallingPoints"][
            0
        ]
    )
    service = parse_board(board("DID", raw), NOW)[0]
    assert [call.crs for call in service.path_to("PAD")] == ["RDG", "TWY", "PAD"]


def test_times_cross_midnight_and_summer_time() -> None:
    late = datetime(2026, 12, 29, 23, 50, tzinfo=UTC)
    assert resolve("00:10", late) == datetime(2026, 12, 30, 0, 10, tzinfo=UTC)
    summer = datetime(2026, 7, 1, 7, 0, tzinfo=UTC)
    assert resolve("08:15", summer) == datetime(2026, 7, 1, 7, 15, tzinfo=UTC)
    assert resolve("On time", late) is None


def test_empty_board() -> None:
    assert parse_board({"trainServices": None}, NOW) == []
