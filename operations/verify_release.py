"""Read-only verifier for a pinned Lambda version. Never return SSM output."""

import base64
import json
import os
import re
import time
from typing import Any
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

import boto3


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def query(expr: str) -> list[dict]:
    host = os.environ["PROM_HOST"]
    if not re.fullmatch(r"prometheus-prod-[0-9]+-prod-ap-south-1\.grafana\.net", host):
        raise ValueError
    credentials = base64.b64encode(
        (os.environ["PROM_USER"] + ":" + os.environ["METRICS_READ_TOKEN"]).encode()
    ).decode()
    req = Request(
        "https://" + host + "/api/prom/api/v1/query?" + urlencode({"query": expr}),
        headers={"Authorization": "Basic " + credentials},
    )
    with build_opener(NoRedirect).open(req, timeout=4) as response:
        body = json.load(response)
    if (
        body["status"] != "success"
        or body.get("warnings")
        or body["data"]["resultType"] != "vector"
    ):
        raise ValueError
    return body["data"]["result"]


def targets(now: float, after: float, version: str, app: str) -> bool:
    # Apply timestamp directly to raw series and match only healthy samples.
    rows = []
    for name in ("up", "lab_model_info"):
        selector = name + '{host="app",job=~"app|serving"}'
        for row in query(f"timestamp({selector}) and ({selector} == 1)"):
            row["metric"]["kind"] = name
            rows.append(row)
    expected = {
        ("up", "app", app, "", ""),
        ("up", "serving", "serving-champion:8001", "", ""),
        ("lab_model_info", "serving", "serving-champion:8001", "champion", version),
    }
    seen = []
    for row in rows:
        stamp = float(row["value"][1])
        if stamp <= now + 5 and now - stamp < 35:
            if stamp <= after:
                return False
            seen.append(
                tuple(
                    row["metric"].get(k, "")
                    for k in ("kind", "job", "instance", "alias", "version")
                )
            )
    return len(seen) == len(expected) and set(seen) == expected


def check(event: dict, client: Any, now: float) -> str:
    doc = os.environ["RELEASE_DOCUMENT"]
    target = os.environ["APP_INSTANCE"]
    version = os.environ["CHAMPION_VERSION"]
    if (
        not re.fullmatch(r"TripETADeploy-[0-9a-f]{40}-[0-9a-f]{64}", doc)
        or event["document"] != doc
        or event["target"] != target
    ):
        return "failed"
    if (
        os.environ["ACTIVE_TARGET"] not in ("app-green:8000", "app-blue:8000")
        or not re.fullmatch(r"[1-9][0-9]*", version)
    ):
        return "failed"
    if event["id"] == "preflight":
        client.list_commands(
            InstanceId=target,
            MaxResults=1,
            Filters=[{"key": "DocumentName", "value": doc}],
        )
        current = "app-blue:8000" if os.environ["ACTIVE_TARGET"] == "app-green:8000" else "app-green:8000"
        if not targets(now, 0, version, current):
            return "failed"
        return "ready"
    cid = event["id"]
    if not re.fullmatch(
        r"[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}", cid
    ) or not re.fullmatch(r"tripeta-[1-9][0-9]*-[1-9][0-9]*", event["marker"]):
        return "failed"
    rows = client.list_commands(CommandId=cid)["Commands"]
    if not rows:
        return "pending"
    [row] = rows
    if (
        row["CommandId"] != cid
        or row["DocumentName"] != doc
        or row["DocumentVersion"] != "1"
        or row["InstanceIds"] != [target]
        or row.get("Targets")
        or row["Comment"] != event["marker"]
        or not 0 <= now - row["RequestedDateTime"].timestamp() < 900
    ):
        return "failed"
    if row["Status"] in ("Pending", "InProgress", "Delayed"):
        return "pending"
    if (
        row["Status"],
        row["TargetCount"],
        row["CompletedCount"],
        row["ErrorCount"],
        row["DeliveryTimedOutCount"],
    ) != ("Success", 1, 1, 0, 0):
        return "failed"
    after = event["after"]
    if after == 0:
        return "observed"
    if not row["RequestedDateTime"].timestamp() <= after <= now + 5:
        return "failed"
    return "success" if targets(now, after, version, os.environ["ACTIVE_TARGET"]) else "pending"


def handler(event: dict, context: Any) -> dict[str, str]:
    try:
        status = check(
            event, boto3.client("ssm", region_name="ap-south-1"), time.time()
        )
        return {"status": status}
    except Exception:  # noqa: BLE001 - never expose cloud errors or credentials to callers
        return {"status": "unavailable"}
