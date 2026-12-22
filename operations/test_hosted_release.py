"""Offline release tests using local fixtures and no cloud credentials."""

import subprocess
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"


class ReleaseSafety(unittest.TestCase):
    def test_reviewed_main(self) -> None:
        import json
        import shutil
        import tempfile

        steps = yaml.safe_load((WORKFLOWS / "cd.yaml").read_text())["jobs"]["deploy"][
            "steps"
        ]
        [guard] = [step for step in steps if "branches/main" in step.get("run", "")]
        self.assertLess(
            steps.index(guard), next(i for i, s in enumerate(steps) if "uses" in s)
        )
        with tempfile.TemporaryDirectory() as temp:
            fake = Path(temp) / "curl"
            fake.write_text('#!/bin/bash\nread -r line || exit 1\necho "$BODY"\n')
            fake.chmod(0o700)
            (Path(temp) / "jq").symlink_to(shutil.which("jq") or "/missing")
            for branch, protected, sha, allowed in [
                ("main", True, "a", True),
                ("main", False, "a", False),
                ("main", True, "b", False),
                ("other", True, "a", False),
            ]:
                body = {
                    "name": branch,
                    "protected": protected,
                    "commit": {"sha": sha * 40},
                }
                result = subprocess.run(
                    ["/bin/bash", "-c", guard["run"]],
                    env={
                        "PATH": temp,
                        "BODY": json.dumps(body),
                        "GH_TOKEN": "fixture",
                        "GITHUB_API_URL": "invalid",
                        "GITHUB_REPOSITORY": "fixture",
                        "SHA": "a" * 40,
                    },
                    capture_output=True,
                    timeout=3,
                    check=False,
                )
                self.assertEqual(result.returncode == 0, allowed)

    def test_digest_bound_build(self) -> None:
        import json

        jobs = yaml.safe_load((WORKFLOWS / "ci.yaml").read_text())["jobs"]
        self.assertEqual(jobs["check"]["name"], "TripETA CI validation")
        image = jobs["image"]
        self.assertEqual(image["needs"], "check")
        step = image["steps"][-1]
        self.assertIn("@${{ steps.build.outputs.digest }}", step["env"]["IMAGE"])
        self.assertIn("--pull never --network none", step["run"])
        expression = step["run"].split('--arg sha "$GITHUB_SHA" ', 1)[1].split("'")[1]
        sha = "a" * 40
        for arch, label, env, expected in [
            ("arm64", sha, sha, True),
            ("amd64", sha, sha, False),
            ("arm64", "old", sha, False),
            ("arm64", sha, "old", False),
        ]:
            doc = [
                {
                    "Os": "linux",
                    "Architecture": arch,
                    "Config": {
                        "Labels": {"org.opencontainers.image.revision": label},
                        "Env": ["GIT_SHA=" + env],
                    },
                }
            ]
            check = subprocess.run(
                ["jq", "-e", "--arg", "sha", sha, expression],
                input=json.dumps(doc),
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            self.assertEqual(check.returncode, 0 if expected else 1)

    def test_hosted_dispatch(self) -> None:
        from release_document import document

        job = yaml.safe_load((WORKFLOWS / "cd.yaml").read_text())["jobs"]["deploy"]
        self.assertEqual(job["runs-on"], "ubuntu-24.04")
        self.assertIn("github.repository_id == '1466202761'", job["if"])
        self.assertEqual(
            job["permissions"],
            {"id-token": "write", "contents": "read", "actions": "read"},
        )
        self.assertEqual(
            [s["uses"].split("@")[0] for s in job["steps"] if "uses" in s],
            ["aws-actions/configure-aws-credentials"],
        )
        launch = job["steps"][-1]["run"]
        self.assertEqual(launch.count("aws ssm send-command"), 1)
        self.assertNotIn("--parameters", launch)
        self.assertIn("--document-version 1", launch)
        self.assertIn("Success) exit 0", launch)
        sha = "a" * 40
        digest = "sha256:" + "b" * 64
        result = document(sha, digest)
        self.assertEqual(result["name"], "TripETADeploy-" + sha + "-" + "b" * 64)
        self.assertNotIn("parameters", result["content"])
        for bad in [sha[:7], sha + "\n", sha + ";exit"]:
            with self.assertRaises(ValueError):
                document(bad, digest)
        with self.assertRaises(ValueError):
            document(sha, "latest")

    def test_dispatch_command_outcomes(self) -> None:
        import tempfile

        script = yaml.safe_load((WORKFLOWS / "cd.yaml").read_text())["jobs"]["deploy"][
            "steps"
        ][-1]["run"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aws = root / "aws"
            aws.write_text("""#!/bin/bash
if [[ $2 == send-command ]]; then
  echo send >> calls
  echo 01234567-0123-0123-0123-012345678901
elif [[ $2 == get-command-invocation ]]; then
  echo "$RESULT"
else
  exit 9
fi
""")
            sleep = root / "sleep"
            sleep.write_text("#!/bin/bash\nexit 0\n")
            for tool in (aws, sleep):
                tool.chmod(0o700)
            for state in ("Success", "Failed", "TimedOut", "Cancelled"):
                (root / "calls").write_text("")
                result = subprocess.run(
                    ["/bin/bash", "-c", script],
                    cwd=root,
                    env={
                        "PATH": tmp,
                        "SHA": "a" * 40,
                        "APP_DIGEST": "sha256:" + "b" * 64,
                        "TARGET": "fixture",
                        "RESULT": state,
                    },
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                self.assertEqual(result.returncode == 0, state == "Success")
                self.assertEqual((root / "calls").read_text(), "send\n")

    def test_no_deployment_on_pr_or_without_opt_in(self) -> None:
        workflow = yaml.safe_load((WORKFLOWS / "cd.yaml").read_text())
        self.assertEqual(set(workflow[True]), {"workflow_run", "workflow_dispatch"})
        self.assertEqual(set(workflow["jobs"]), {"deploy"})
        job = workflow["jobs"]["deploy"]
        self.assertEqual(job["environment"], "production")
        for guard in (
            "vars.ENABLE_AWS == 'true'",
            "vars.TRIPETA_APP_DEPLOY == 'on'",
            "vars.MUMBAI_APPROVED_SHA == github.sha",
            "github.event.workflow_run.head_sha == github.sha",
            "github.event.workflow_run.head_repository.full_name == github.repository",
            "github.event.workflow_run.path == '.github/workflows/ci.yaml'",
            "github.event.workflow_run.event == 'push'",
            "github.ref_protected",
        ):
            self.assertIn(guard, job["if"])

    def test_release_inputs(self) -> None:
        job = yaml.safe_load((WORKFLOWS / "cd.yaml").read_text())["jobs"]["deploy"]
        [script] = [
            s["run"] for s in job["steps"] if s.get("name") == "Check release inputs"
        ]
        fixture = {
            "SHA": "a" * 40,
            "APPROVED_SHA": "a" * 40,
            "APP_DIGEST": "sha256:" + "b" * 64,
            "TARGET": "i-" + "a" * 17,
            "ACCOUNT": "0" * 12,
        }
        for key in [None, *fixture]:
            env = fixture.copy()
            if key:
                env[key] = "invalid"
            result = subprocess.run(
                ["/bin/bash", "-c", script],
                env=env,
                capture_output=True,
                timeout=3,
                check=False,
            )
            self.assertEqual(result.returncode == 0, key is None)
