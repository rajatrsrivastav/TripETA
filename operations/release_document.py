"""Offline renderer for one reviewed app release. No AWS calls."""

import argparse
import json
import re


def document(sha: str, digest: str) -> dict:
    if not re.fullmatch("[0-9a-f]{40}", sha) or not re.fullmatch(
        "sha256:[0-9a-f]{64}", digest
    ):
        raise ValueError("Full commit and digest required")
    command = [
        "set -eu",
        "cd /opt/tripeta-release",
        "export HOME=/root GITHUB_REPOSITORY=rajatrsrivastav/TripETA",
        f"export SHA={sha} APPROVED_SHA={sha} APP_DIGEST={digest}",
        "exec /bin/bash deploy/mumbai-cutover.sh",
    ]
    return {
        "name": f"TripETADeploy-{sha}-{digest[7:]}",
        "content": {
            "schemaVersion": "2.2",
            "description": "Run one cached TripETA app release",
            "mainSteps": [
                {
                    "action": "aws:runShellScript",
                    "name": "release",
                    "inputs": {"timeoutSeconds": "480", "runCommand": command},
                }
            ],
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("sha")
    parser.add_argument("digest")
    args = parser.parse_args()
    print(json.dumps(document(args.sha, args.digest), indent=2))
