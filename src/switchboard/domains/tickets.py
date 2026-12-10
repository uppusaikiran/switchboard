"""Tickets: a Jira-style issue tracker with a small, real JQL subset.

The tracker is in memory, seeded with demo issues, so the agent can be exercised without
a Jira account. Every process starts from the same seed.
"""

from __future__ import annotations

import copy
import re
import shlex
from datetime import UTC, datetime

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from switchboard.domains.base import DomainError

STATUSES = ("Open", "In Progress", "In Review", "Done", "Closed")
PRIORITIES = ("Critical", "High", "Medium", "Low")
TYPES = ("Bug", "Feature", "Task", "Story", "Epic")
SEARCHABLE = ("key", "status", "priority", "assignee", "reporter", "type")
TEXT_FIELDS = ("summary", "description", "text")

# Workflow: which statuses each status may move to.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "Open": ("In Progress", "Closed"),
    "In Progress": ("In Review", "Open", "Closed"),
    "In Review": ("Done", "In Progress"),
    "Done": ("Closed", "Open"),
    "Closed": ("Open",),
}

SEED = {
    "OPS-1": {
        "key": "OPS-1",
        "summary": "Fix login page bug",
        "description": "Users cannot log in when the password contains special characters",
        "status": "Open",
        "priority": "High",
        "type": "Bug",
        "assignee": "john.doe",
        "reporter": "jane.smith",
        "created": "2026-09-15T10:30:45+00:00",
        "updated": "2026-09-15T10:30:45+00:00",
        "comments": [
            {
                "author": "jane.smith",
                "body": "This blocks the release",
                "created": "2026-09-15T10:31:22+00:00",
            },
        ],
    },
    "OPS-2": {
        "key": "OPS-2",
        "summary": "Add password reset",
        "description": "Password reset with email verification",
        "status": "In Progress",
        "priority": "Medium",
        "type": "Feature",
        "assignee": "jane.smith",
        "reporter": "john.doe",
        "created": "2026-09-16T14:22:10+00:00",
        "updated": "2026-09-17T09:15:32+00:00",
        "comments": [],
    },
}

_CLAUSE = re.compile(r"^(\w+)\s*(=|!=|~)\s*(.+)$", re.DOTALL)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _pick(value: str, allowed: tuple[str, ...], what: str) -> str:
    for known in allowed:
        if known.lower() == value.strip().lower():
            return known
    raise DomainError(f"unknown {what} {value!r}; expected one of {', '.join(allowed)}")


def _unquote(value: str) -> str:
    parts = shlex.split(value.strip())
    if len(parts) != 1:
        raise DomainError(f"cannot read value {value.strip()!r}; quote values with spaces")
    return parts[0]


def parse_jql(jql: str) -> list[tuple[str, str, str]]:
    """Parse `field op value [AND ...]` where op is =, != or ~ (contains).

    Fields: key, status, priority, assignee, reporter, type, and summary, description or
    text with ~. Anything else is an error, never silently ignored.
    """
    jql = jql.strip()
    if not jql:
        return []
    clauses = []
    for raw in re.split(r"\s+AND\s+", jql, flags=re.IGNORECASE):
        match = _CLAUSE.match(raw.strip())
        if not match:
            raise DomainError(f"cannot parse {raw.strip()!r}; use field = value [AND ...]")
        field, op, value = match.group(1).lower(), match.group(2), _unquote(match.group(3))
        if field == "id":
            field = "key"
        if op == "~" and field not in TEXT_FIELDS:
            raise DomainError(f"~ works on {', '.join(TEXT_FIELDS)}, not {field}")
        if op != "~" and field not in SEARCHABLE:
            raise DomainError(f"unknown field {field!r}; searchable: {', '.join(SEARCHABLE)}")
        clauses.append((field, op, value))
    return clauses


def _matches(issue: dict, clauses: list[tuple[str, str, str]]) -> bool:
    for field, op, value in clauses:
        if op == "~":
            haystack = (
                issue["summary"] + " " + issue["description"] if field == "text" else issue[field]
            )
            if value.lower() not in haystack.lower():
                return False
            continue
        equal = str(issue.get(field, "")).lower() == value.lower()
        if equal != (op == "="):
            return False
    return True


class Tracker:
    def __init__(self, project: str = "OPS") -> None:
        self.project = project
        self.issues: dict[str, dict] = copy.deepcopy(SEED)

    def get(self, key: str) -> dict:
        issue = self.issues.get(key.strip().upper())
        if issue is None:
            raise DomainError(f"issue {key!r} not found")
        return issue

    def search(self, jql: str = "", limit: int = 50, start: int = 0) -> dict:
        clauses = parse_jql(jql)
        hits = [i for i in self.issues.values() if _matches(i, clauses)]
        page = hits[start : start + max(1, min(limit, 100))]
        return {"total": len(hits), "start": start, "issues": copy.deepcopy(page)}

    def create(
        self,
        summary: str,
        description: str = "",
        type: str = "Task",
        priority: str = "Medium",
        assignee: str | None = None,
        reporter: str = "switchboard",
    ) -> dict:
        if not summary.strip():
            raise DomainError("summary is required")
        number = max((int(k.split("-")[1]) for k in self.issues), default=0) + 1
        key = f"{self.project}-{number}"
        now = _now()
        self.issues[key] = {
            "key": key,
            "summary": summary.strip(),
            "description": description,
            "status": "Open",
            "priority": _pick(priority, PRIORITIES, "priority"),
            "type": _pick(type, TYPES, "type"),
            "assignee": assignee,
            "reporter": reporter,
            "created": now,
            "updated": now,
            "comments": [],
        }
        return copy.deepcopy(self.issues[key])

    def update(
        self,
        key: str,
        summary: str | None = None,
        description: str | None = None,
        priority: str | None = None,
        assignee: str | None = None,
    ) -> dict:
        issue = self.get(key)
        if summary is not None:
            if not summary.strip():
                raise DomainError("summary cannot be empty")
            issue["summary"] = summary.strip()
        if description is not None:
            issue["description"] = description
        if priority is not None:
            issue["priority"] = _pick(priority, PRIORITIES, "priority")
        if assignee is not None:
            issue["assignee"] = assignee or None
        issue["updated"] = _now()
        return copy.deepcopy(issue)

    def comment(self, key: str, body: str, author: str = "switchboard") -> dict:
        if not body.strip():
            raise DomainError("comment body is required")
        issue = self.get(key)
        entry = {"author": author, "body": body.strip(), "created": _now()}
        issue["comments"].append(entry)
        issue["updated"] = entry["created"]
        return copy.deepcopy(entry)

    def transitions(self, key: str) -> list[str]:
        return list(TRANSITIONS[self.get(key)["status"]])

    def transition(self, key: str, status: str, comment: str | None = None) -> dict:
        issue = self.get(key)
        target = _pick(status, STATUSES, "status")
        if target not in TRANSITIONS[issue["status"]]:
            allowed = ", ".join(TRANSITIONS[issue["status"]])
            raise DomainError(
                f"{issue['key']} cannot move from {issue['status']} to {target}; allowed: {allowed}"
            )
        issue["status"] = target
        issue["updated"] = _now()
        if comment:
            self.comment(issue["key"], comment)
        return copy.deepcopy(issue)


def build_server(tracker: Tracker | None = None) -> MCPServer:
    tracker = tracker or Tracker()
    server = MCPServer(
        "switchboard-tickets", instructions="Search, file and move Jira-style tickets."
    )
    read_only = ToolAnnotations(read_only_hint=True)

    @server.tool(annotations=read_only)
    def search_issues(jql: str = "", limit: int = 50, start: int = 0) -> dict:
        """Search issues with JQL: `field = value`, `field != value` or `text ~ "words"`,
        joined by AND. Fields: key, status, priority, assignee, reporter, type; ~ works on
        summary, description and text. Empty JQL lists everything."""
        return tracker.search(jql, limit, start)

    @server.tool(annotations=read_only)
    def get_issue(key: str) -> dict:
        """Get one issue with its comments, e.g. OPS-1."""
        return copy.deepcopy(tracker.get(key))

    @server.tool()
    def create_issue(
        summary: str,
        description: str = "",
        type: str = "Task",
        priority: str = "Medium",
        assignee: str | None = None,
    ) -> dict:
        """File a new issue. type: Bug, Feature, Task, Story or Epic. priority: Critical,
        High, Medium or Low."""
        return tracker.create(summary, description, type, priority, assignee)

    @server.tool()
    def update_issue(
        key: str,
        summary: str | None = None,
        description: str | None = None,
        priority: str | None = None,
        assignee: str | None = None,
    ) -> dict:
        """Change an issue's fields. Only the fields given change; assignee "" unassigns."""
        return tracker.update(key, summary, description, priority, assignee)

    @server.tool()
    def add_comment(key: str, body: str) -> dict:
        """Add a comment to an issue."""
        return tracker.comment(key, body)

    @server.tool(annotations=read_only)
    def list_transitions(key: str) -> list[str]:
        """Statuses this issue can move to next."""
        return tracker.transitions(key)

    @server.tool()
    def transition_issue(key: str, status: str, comment: str | None = None) -> dict:
        """Move an issue to a new status (see list_transitions), optionally with a comment."""
        return tracker.transition(key, status, comment)

    return server
