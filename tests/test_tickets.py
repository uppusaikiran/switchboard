import pytest

from switchboard.domains.base import DomainError
from switchboard.domains.tickets import Tracker, parse_jql


def test_jql_and_clauses():
    tracker = Tracker()
    assert tracker.search('status = "In Progress"')["issues"][0]["key"] == "OPS-2"
    assert tracker.search("priority = high AND assignee = john.doe")["total"] == 1
    assert tracker.search("priority = high AND assignee = jane.smith")["total"] == 0
    assert tracker.search("type != Bug")["total"] == 1
    assert tracker.search('text ~ "special characters"')["issues"][0]["key"] == "OPS-1"
    assert tracker.search("")["total"] == 2


def test_jql_rejects_what_it_cannot_honor():
    for bad in ("sprint = 4", "status ~ open", "status open", "summary = 'a b' c"):
        with pytest.raises(DomainError):
            parse_jql(bad)


def test_search_returns_copies():
    tracker = Tracker()
    tracker.search("")["issues"][0]["status"] = "Hacked"
    assert tracker.get("OPS-1")["status"] == "Open"


def test_create_comment_and_transition():
    tracker = Tracker()
    issue = tracker.create("Checkout times out", type="bug", priority="critical")
    assert (issue["key"], issue["type"], issue["priority"]) == ("OPS-3", "Bug", "Critical")
    tracker.comment("ops-3", "Seen in prod")
    assert tracker.transitions("OPS-3") == ["In Progress", "Closed"]
    moved = tracker.transition("OPS-3", "in progress", comment="Taking it")
    assert moved["status"] == "In Progress"
    assert [c["body"] for c in moved["comments"]] == ["Seen in prod", "Taking it"]


def test_invalid_transition_names_allowed_moves():
    with pytest.raises(DomainError, match="allowed: In Progress, Closed"):
        Tracker().transition("OPS-1", "Done")


def test_update_only_given_fields():
    tracker = Tracker()
    issue = tracker.update("OPS-1", priority="low", assignee="")
    assert (issue["priority"], issue["assignee"], issue["summary"]) == (
        "Low",
        None,
        "Fix login page bug",
    )
