"""Operator attestation. Read-only unless --publish is explicitly requested."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import uuid

REPO = "rajatrsrivastav/TripETA"
OWNER = "205837121"


def call(*args: str) -> str:
    return subprocess.check_output(
        args, text=True, stderr=subprocess.DEVNULL, timeout=25
    ).strip()


def verify(row: dict, cid: str, doc: str, target: str, marker: str) -> str:
    expected = {
        "CommandId": cid,
        "DocumentName": doc,
        "DocumentVersion": "1",
        "InstanceIds": [target],
        "Comment": marker,
        "TargetCount": 1,
    }
    if any(row.get(k) != v for k, v in expected.items()) or row.get("Targets"):
        raise ValueError
    if row["Status"] in ("Failed", "TimedOut", "Cancelled"):
        return "failure"
    if (
        row["Status"],
        row["CompletedCount"],
        row["ErrorCount"],
        row["DeliveryTimedOutCount"],
    ) != ("Success", 1, 0, 0):
        raise ValueError
    return "success"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command_id")
    parser.add_argument("run")
    parser.add_argument("attempt")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    cid = args.command_id
    if str(uuid.UUID(cid)) != cid or not all(
        re.fullmatch("[1-9][0-9]*", x) for x in (args.run, args.attempt)
    ):
        raise ValueError
    sha, digest, target, account = (
        os.environ[k]
        for k in (
            "MUMBAI_APPROVED_SHA",
            "MUMBAI_APP_DIGEST",
            "TRIPETA_APP_INSTANCE",
            "TRIPETA_ACCOUNT",
        )
    )
    if not all(
        re.fullmatch(pattern, value)
        for pattern, value in (
            ("[0-9a-f]{40}", sha),
            ("sha256:[0-9a-f]{64}", digest),
            ("i-[0-9a-f]{17}", target),
            ("[0-9]{12}", account),
        )
    ):
        raise ValueError
    aws = ("aws", "--region", "ap-south-1", "--no-cli-pager")
    if (
        call(
            *aws, "sts", "get-caller-identity", "--query", "Account", "--output", "text"
        )
        != account
    ):
        raise ValueError
    marker = f"tripeta-{args.run}-{args.attempt}"
    doc = f"TripETADeploy-{sha}-{digest[7:]}"
    fields = "CommandId,DocumentName,DocumentVersion,InstanceIds,Targets,Comment,TargetCount,Status,CompletedCount,ErrorCount,DeliveryTimedOutCount"
    [row] = json.loads(
        call(
            *aws,
            "ssm",
            "list-commands",
            "--command-id",
            cid,
            "--no-paginate",
            "--output",
            "json",
            "--query",
            "Commands[].{" + ",".join(f"{k}:{k}" for k in fields.split(",")) + "}",
        )
    )
    state = verify(row, cid, doc, target, marker)
    context = marker + "-" + hashlib.sha256(cid.encode()).hexdigest()
    if args.publish:
        if call("gh", "api", "user", "--jq", ".id") != OWNER:
            raise ValueError
        call(
            "gh",
            "api",
            "--method",
            "POST",
            f"repos/{REPO}/statuses/{sha}",
            "-f",
            f"context={context}",
            "-f",
            f"state={state}",
            "-f",
            "description=Operator verified SSM command result",
        )
    print("Published" if args.publish else "Preview", context, state)
    return int(state != "success")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        raise SystemExit("Unconfirmed. Reconcile before retrying.") from None
