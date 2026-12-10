import pytest

from switchboard.domains.base import DomainError
from switchboard.domains.workflows import MAX_RETRIES, Engine


def test_run_progresses_to_completion():
    engine = Engine()
    run = engine.start("content-approval", {"doc": "Q4 post"})
    assert run["id"] == "WF-3"
    for _ in range(4):
        run = engine.complete_step("WF-3")
    assert run["status"] == "Completed"
    assert all(s["status"] == "Completed" for s in run["steps"])
    with pytest.raises(DomainError, match="not Running"):
        engine.complete_step("WF-3")


def test_list_summaries():
    summary = {r["id"]: r for r in Engine().list()}
    assert summary["WF-1"]["progress"] == "2/3"
    assert summary["WF-1"]["current_step"] == "Welcome email"
    assert [r["id"] for r in Engine().list("completed")] == ["WF-2"]


def test_fail_retry_and_limit():
    engine = Engine()
    for _ in range(MAX_RETRIES):
        assert engine.complete_step("WF-1", failed=True)["status"] == "Failed"
        run = engine.retry("WF-1")
        assert run["status"] == "Running"
    engine.complete_step("WF-1", failed=True)
    with pytest.raises(DomainError, match="already retried"):
        engine.retry("WF-1")


def test_cancel_skips_remaining_steps():
    run = Engine().cancel("WF-1")
    assert run["status"] == "Canceled"
    assert [s["status"] for s in run["steps"]] == ["Completed", "Completed", "Skipped"]


def test_unknown_template_and_retry_of_healthy_run():
    engine = Engine()
    with pytest.raises(DomainError, match="unknown template"):
        engine.start("payroll")
    with pytest.raises(DomainError, match="only Failed runs"):
        engine.retry("WF-1")
