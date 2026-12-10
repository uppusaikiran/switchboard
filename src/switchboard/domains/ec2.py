"""EC2: launch, list and terminate instances, with guard rails.

- Dry run by default: AWS checks permissions and parameters but launches nothing. Set
  SWITCHBOARD_EC2_LIVE=1 to make real changes.
- Only instances switchboard launched (tag managed-by=switchboard) can be listed or
  terminated, so a confused model cannot take down anything else in the account.
- Launch settings come from the environment, never from the model: AWS_REGION,
  SWITCHBOARD_EC2_AMI, SWITCHBOARD_EC2_INSTANCE_TYPE (default t3.micro),
  SWITCHBOARD_EC2_KEY_NAME and SWITCHBOARD_EC2_SECURITY_GROUPS (comma separated).
"""

from __future__ import annotations

import os
import re
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from switchboard.domains.base import DomainError

TAG_KEY, TAG_VALUE = "managed-by", "switchboard"
INSTANCE_ID = re.compile(r"^i-[0-9a-f]{8,17}$")
MAX_COUNT = 3


def _live() -> bool:
    return os.environ.get("SWITCHBOARD_EC2_LIVE", "").lower() in ("1", "true", "yes")


def _client() -> Any:
    try:
        import boto3
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise DomainError("EC2 needs boto3: pip install 'switchboard-agents[aws]'") from exc
    return boto3.client("ec2", region_name=os.environ.get("AWS_REGION"))


def _is_dry_run_ok(exc: Exception) -> bool:
    code = getattr(exc, "response", {}).get("Error", {}).get("Code")
    return code == "DryRunOperation"


class Fleet:
    def __init__(self, client: Any = None, live: bool | None = None) -> None:
        self._client = client
        self.live = _live() if live is None else live

    @property
    def client(self) -> Any:
        if self._client is None:
            self._client = _client()
        return self._client

    def launch(self, name: str, count: int = 1) -> dict:
        ami = os.environ.get("SWITCHBOARD_EC2_AMI")
        if not ami:
            raise DomainError("set SWITCHBOARD_EC2_AMI to the image to launch")
        if not 1 <= count <= MAX_COUNT:
            raise DomainError(f"count must be between 1 and {MAX_COUNT}")
        params: dict[str, Any] = {
            "ImageId": ami,
            "InstanceType": os.environ.get("SWITCHBOARD_EC2_INSTANCE_TYPE", "t3.micro"),
            "MinCount": count,
            "MaxCount": count,
            "DryRun": not self.live,
            "TagSpecifications": [
                {
                    "ResourceType": "instance",
                    "Tags": [
                        {"Key": TAG_KEY, "Value": TAG_VALUE},
                        {"Key": "Name", "Value": name.strip()[:128] or "switchboard"},
                    ],
                }
            ],
        }
        if key := os.environ.get("SWITCHBOARD_EC2_KEY_NAME"):
            params["KeyName"] = key
        if groups := os.environ.get("SWITCHBOARD_EC2_SECURITY_GROUPS"):
            params["SecurityGroupIds"] = [g.strip() for g in groups.split(",") if g.strip()]
        try:
            response = self.client.run_instances(**params)
        except Exception as exc:
            if _is_dry_run_ok(exc):
                return {
                    "dry_run": True,
                    "would_launch": count,
                    "image": ami,
                    "instance_type": params["InstanceType"],
                    "note": "AWS accepted the request. Set SWITCHBOARD_EC2_LIVE=1 to launch.",
                }
            raise
        ids = [i["InstanceId"] for i in response["Instances"]]
        return {"dry_run": False, "launched": ids}

    def list(self) -> list[dict]:
        response = self.client.describe_instances(
            Filters=[
                {"Name": f"tag:{TAG_KEY}", "Values": [TAG_VALUE]},
                {
                    "Name": "instance-state-name",
                    "Values": ["pending", "running", "stopping", "stopped"],
                },
            ]
        )
        found = []
        for reservation in response.get("Reservations", []):
            for inst in reservation.get("Instances", []):
                tags = {t["Key"]: t["Value"] for t in inst.get("Tags", [])}
                found.append(
                    {
                        "id": inst["InstanceId"],
                        "name": tags.get("Name"),
                        "type": inst.get("InstanceType"),
                        "state": inst.get("State", {}).get("Name"),
                    }
                )
        return found

    def terminate(self, instance_id: str) -> dict:
        instance_id = instance_id.strip()
        if not INSTANCE_ID.match(instance_id):
            raise DomainError(f"{instance_id!r} is not an EC2 instance ID")
        if instance_id not in {i["id"] for i in self.list()}:
            raise DomainError(f"{instance_id} was not launched by switchboard; refusing")
        try:
            response = self.client.terminate_instances(
                InstanceIds=[instance_id], DryRun=not self.live
            )
        except Exception as exc:
            if _is_dry_run_ok(exc):
                return {
                    "dry_run": True,
                    "would_terminate": instance_id,
                    "note": "Set SWITCHBOARD_EC2_LIVE=1 to terminate.",
                }
            raise
        change = response["TerminatingInstances"][0]
        return {
            "dry_run": False,
            "id": instance_id,
            "from": change["PreviousState"]["Name"],
            "to": change["CurrentState"]["Name"],
        }


def build_server(fleet: Fleet | None = None) -> MCPServer:
    fleet = fleet or Fleet()
    mode = "LIVE" if fleet.live else "dry-run"
    server = MCPServer(
        "switchboard-ec2",
        instructions=f"Launch, list and terminate switchboard-managed EC2 instances ({mode}).",
    )

    @server.tool()
    def launch_instances(name: str, count: int = 1) -> dict:
        """Launch 1-3 EC2 instances with the configured image and type, tagged with a Name.
        In dry-run mode AWS only validates the request."""
        return fleet.launch(name, count)

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def list_instances() -> list[dict]:
        """Instances switchboard launched that are not terminated."""
        return fleet.list()

    @server.tool(annotations=ToolAnnotations(destructive_hint=True))
    def terminate_instance(instance_id: str) -> dict:
        """Terminate one switchboard-launched instance by ID (i-...). Others are refused."""
        return fleet.terminate(instance_id)

    return server
