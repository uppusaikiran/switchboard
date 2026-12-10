"""Workflows: a Temporal-style run tracker for multi-step business processes.

Runs are started from templates and advanced step by step. State is in memory and seeded
with two demo runs, so the agent can be exercised without a Temporal cluster.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from switchboard.domains.base import DomainError

RUN_STATES = ("Running", "Completed", "Failed", "Canceled")
STEP_STATES = ("Pending", "Running", "Completed", "Failed", "Skipped")
MAX_RETRIES = 3

TEMPLATES = {
    "onboarding": {
        "name": "Customer onboarding",
        "steps": ["Identity verification", "Account setup", "Welcome email"],
    },
    "order-fulfilment": {
        "name": "Order fulfilment",
        "steps": ["Payment capture", "Inventory check", "Shipping label", "Dispatch"],
    },
    "content-approval": {
        "name": "Content approval",
        "steps": ["Draft", "Peer review", "Manager approval", "Publish"],
    },
}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _new_run(run_id: str, template_id: str, params: dict | None, started: str) -> dict:
    template = TEMPLATES[template_id]
    steps = [
        {"name": name, "status": "Pending", "started": None, "ended": None}
        for name in template["steps"]
    ]
    steps[0].update(status="Running", started=started)
    return {
        "id": run_id,
        "template": template_id,
        "name": template["name"],
        "status": "Running",
        "started": started,
        "updated": started,
        "retries": 0,
        "params": params or {},
        "steps": steps,
    }


def _seed() -> dict[str, dict]:
    first = _new_run("WF-1", "onboarding", {"customer": "Acme"}, "2026-09-15T10:30:45+00:00")
    for step in first["steps"][:2]:
        step.update(status="Completed", ended="2026-09-15T10:40:00+00:00")
    first["steps"][1]["started"] = "2026-09-15T10:35:00+00:00"
    first["steps"][2].update(status="Running", started="2026-09-15T10:40:00+00:00")
    second = _new_run("WF-2", "order-fulfilment", {"order": "ORD002"}, "2026-09-14T14:22:10+00:00")
    for step in second["steps"]:
        step.update(
            status="Completed",
            started=step["started"] or "2026-09-14T14:30:00+00:00",
            ended="2026-09-14T16:15:32+00:00",
        )
    second.update(status="Completed", updated="2026-09-14T16:15:32+00:00")
    return {"WF-1": first, "WF-2": second}


class Engine:
    def __init__(self) -> None:
        self.runs = _seed()

    def get(self, run_id: str) -> dict:
        run = self.runs.get(run_id.strip().upper())
        if run is None:
            raise DomainError(f"workflow run {run_id!r} not found")
        return run

    def list(self, status: str | None = None) -> list[dict]:
        runs = list(self.runs.values())
        if status:
            wanted = _pick(status, RUN_STATES)
            runs = [r for r in runs if r["status"] == wanted]
        return [_summary(r) for r in runs]

    def start(self, template_id: str, params: dict | None = None) -> dict:
        if template_id not in TEMPLATES:
            raise DomainError(f"unknown template {template_id!r}; have {', '.join(TEMPLATES)}")
        number = max((int(k.split("-")[1]) for k in self.runs), default=0) + 1
        run = _new_run(f"WF-{number}", template_id, params, _now())
        self.runs[run["id"]] = run
        return copy.deepcopy(run)

    def complete_step(self, run_id: str, failed: bool = False) -> dict:
        """Finish the running step (or fail it) and start the next one."""
        run = self._active(run_id)
        now = _now()
        index = next(i for i, s in enumerate(run["steps"]) if s["status"] == "Running")
        run["steps"][index].update(status="Failed" if failed else "Completed", ended=now)
        if failed:
            run["status"] = "Failed"
        elif index + 1 < len(run["steps"]):
            run["steps"][index + 1].update(status="Running", started=now)
        else:
            run["status"] = "Completed"
        run["updated"] = now
        return copy.deepcopy(run)

    def cancel(self, run_id: str) -> dict:
        run = self._active(run_id)
        now = _now()
        for step in run["steps"]:
            if step["status"] in ("Pending", "Running"):
                step.update(status="Skipped", ended=now)
        run.update(status="Canceled", updated=now)
        return copy.deepcopy(run)

    def retry(self, run_id: str) -> dict:
        """Rerun a failed workflow from its failed step."""
        run = self.get(run_id)
        if run["status"] != "Failed":
            raise DomainError(f"{run['id']} is {run['status']}; only Failed runs can retry")
        if run["retries"] >= MAX_RETRIES:
            raise DomainError(f"{run['id']} already retried {MAX_RETRIES} times")
        now = _now()
        failed = next(s for s in run["steps"] if s["status"] == "Failed")
        failed.update(status="Running", started=now, ended=None)
        run.update(status="Running", updated=now, retries=run["retries"] + 1)
        return copy.deepcopy(run)

    def _active(self, run_id: str) -> dict:
        run = self.get(run_id)
        if run["status"] != "Running":
            raise DomainError(f"{run['id']} is {run['status']}, not Running")
        return run


def _pick(value: str, allowed: tuple[str, ...]) -> str:
    for known in allowed:
        if known.lower() == value.strip().lower():
            return known
    raise DomainError(f"unknown status {value!r}; expected one of {', '.join(allowed)}")


def _summary(run: dict) -> dict:
    done = sum(s["status"] == "Completed" for s in run["steps"])
    current = next((s["name"] for s in run["steps"] if s["status"] == "Running"), None)
    return {
        "id": run["id"],
        "name": run["name"],
        "status": run["status"],
        "progress": f"{done}/{len(run['steps'])}",
        "current_step": current,
        "updated": run["updated"],
    }


def build_server(engine: Engine | None = None) -> MCPServer:
    engine = engine or Engine()
    server = MCPServer(
        "switchboard-workflows",
        instructions="Start, advance, cancel and retry multi-step workflows.",
    )
    read_only = ToolAnnotations(read_only_hint=True)

    @server.tool(annotations=read_only)
    def list_templates() -> dict:
        """Workflow templates that can be started, with their steps."""
        return copy.deepcopy(TEMPLATES)

    @server.tool(annotations=read_only)
    def list_runs(status: str | None = None) -> list[dict]:
        """Workflow runs with progress, optionally filtered by Running, Completed, Failed or
        Canceled."""
        return engine.list(status)

    @server.tool(annotations=read_only)
    def get_run(run_id: str) -> dict:
        """One workflow run with every step, e.g. WF-1."""
        return copy.deepcopy(engine.get(run_id))

    @server.tool()
    def start_run(template_id: str, params: dict | None = None) -> dict:
        """Start a workflow from a template (see list_templates)."""
        return engine.start(template_id, params)

    @server.tool()
    def complete_step(run_id: str, failed: bool = False) -> dict:
        """Finish the current step of a running workflow and start the next; failed=true
        fails the step and the run."""
        return engine.complete_step(run_id, failed)

    @server.tool(annotations=ToolAnnotations(destructive_hint=True))
    def cancel_run(run_id: str) -> dict:
        """Cancel a running workflow; its remaining steps are skipped."""
        return engine.cancel(run_id)

    @server.tool()
    def retry_run(run_id: str) -> dict:
        """Retry a failed workflow from the step that failed (at most 3 retries)."""
        return engine.retry(run_id)

    return server
