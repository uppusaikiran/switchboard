import boto3
import pytest
from botocore.stub import Stubber

from switchboard.domains.base import DomainError
from switchboard.domains.ec2 import Fleet

MANAGED = {
    "Reservations": [
        {
            "Instances": [
                {
                    "InstanceId": "i-0123456789abcdef0",
                    "InstanceType": "t3.micro",
                    "State": {"Name": "running"},
                    "Tags": [
                        {"Key": "managed-by", "Value": "switchboard"},
                        {"Key": "Name", "Value": "demo"},
                    ],
                }
            ]
        }
    ]
}


@pytest.fixture
def ec2(monkeypatch):
    monkeypatch.setenv("SWITCHBOARD_EC2_AMI", "ami-12345678")
    client = boto3.client(
        "ec2", region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test"
    )
    with Stubber(client) as stub:
        yield client, stub


def test_dry_run_by_default(ec2):
    client, stub = ec2
    stub.add_client_error(
        "run_instances", service_error_code="DryRunOperation", expected_params=None
    )
    result = Fleet(client).launch("demo")
    assert result["dry_run"] is True and result["would_launch"] == 1


def test_launch_tags_and_settings(ec2, monkeypatch):
    client, stub = ec2
    monkeypatch.setenv("SWITCHBOARD_EC2_SECURITY_GROUPS", "sg-1, sg-2")
    stub.add_response(
        "run_instances",
        {"Instances": [{"InstanceId": "i-0aaaaaaaaaaaaaaaa"}]},
        {
            "ImageId": "ami-12345678",
            "InstanceType": "t3.micro",
            "MinCount": 2,
            "MaxCount": 2,
            "DryRun": False,
            "SecurityGroupIds": ["sg-1", "sg-2"],
            "TagSpecifications": [
                {
                    "ResourceType": "instance",
                    "Tags": [
                        {"Key": "managed-by", "Value": "switchboard"},
                        {"Key": "Name", "Value": "web"},
                    ],
                }
            ],
        },
    )
    assert Fleet(client, live=True).launch("web", count=2) == {
        "dry_run": False,
        "launched": ["i-0aaaaaaaaaaaaaaaa"],
    }


def test_launch_limits(ec2):
    client, _ = ec2
    with pytest.raises(DomainError, match="between 1 and 3"):
        Fleet(client).launch("x", count=10)


def test_terminate_refuses_unmanaged(ec2):
    client, stub = ec2
    stub.add_response("describe_instances", MANAGED)
    with pytest.raises(DomainError, match="not launched by switchboard"):
        Fleet(client, live=True).terminate("i-0fffffffffffffff0")


def test_terminate_managed(ec2):
    client, stub = ec2
    stub.add_response("describe_instances", MANAGED)
    stub.add_response(
        "terminate_instances",
        {
            "TerminatingInstances": [
                {
                    "InstanceId": "i-0123456789abcdef0",
                    "PreviousState": {"Name": "running", "Code": 16},
                    "CurrentState": {"Name": "shutting-down", "Code": 32},
                }
            ]
        },
        {"InstanceIds": ["i-0123456789abcdef0"], "DryRun": False},
    )
    result = Fleet(client, live=True).terminate("i-0123456789abcdef0")
    assert (result["from"], result["to"]) == ("running", "shutting-down")


def test_terminate_rejects_malformed_id(ec2):
    client, _ = ec2
    with pytest.raises(DomainError, match="not an EC2 instance ID"):
        Fleet(client).terminate("i-1; rm -rf /")
