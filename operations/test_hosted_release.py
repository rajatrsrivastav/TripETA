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
            {
                "id-token": "write",
                "contents": "read",
                "actions": "read",
                "statuses": "read",
            },
        )
        self.assertEqual(
            [s["uses"].split("@")[0] for s in job["steps"] if "uses" in s],
            ["aws-actions/configure-aws-credentials"],
        )
        launch = job["steps"][-1]["run"]
        self.assertEqual(launch.count("aws ssm send-command"), 1)
        self.assertNotIn("--parameters", launch)
        self.assertIn("--document-version 1", launch)
        self.assertIn("success) exit 0", launch)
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
        import hashlib
        import json
        import shutil
        import tempfile

        script = yaml.safe_load((WORKFLOWS / "cd.yaml").read_text())["jobs"]["deploy"][
            "steps"
        ][-1]["run"]
        self.assertNotIn("get-command-invocation", script)
        cid = "01234567-0123-0123-0123-012345678901"
        ctx = "tripeta-12-1-" + hashlib.sha256(cid.encode()).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("cut", "jq"):
                (root / name).symlink_to(shutil.which(name) or "/missing")
            for name, body in {
                "aws": '[[ $2 == send-command && "$*" == *"--comment tripeta-12-1 "* ]] || exit 9\necho send >> calls\necho "$CID"',
                "gh": '[[ $2 == repos/fixture/commits/*/statuses* ]] || exit 9\necho "$BODY"',
                "sleep": "exit 0",
                "sha256sum": '[[ $(/bin/cat) == "$CID" ]] || exit 1\necho "$HASH  -"',
            }.items():
                tool = root / name
                tool.write_text("#!/bin/bash\n" + body + "\n")
                tool.chmod(0o700)
            for state, creator, context, expected in [
                ("success", 205837121, ctx, True),
                ("failure", 205837121, ctx, False),
                ("error", 205837121, ctx, False),
                ("success", 1, ctx, False),
                ("success", 205837121, ctx + "stale", False),
                ("pending", 205837121, ctx, False),
            ]:
                (root / "calls").write_text("")
                result = subprocess.run(
                    ["/bin/bash", "-c", script],
                    cwd=root,
                    env={
                        "PATH": tmp,
                        "SHA": "a" * 40,
                        "APP_DIGEST": "sha256:" + "b" * 64,
                        "TARGET": "fixture",
                        "CID": cid,
                        "HASH": ctx[-64:],
                        "GITHUB_RUN_ID": "12",
                        "GITHUB_RUN_ATTEMPT": "1",
                        "GITHUB_REPOSITORY": "fixture",
                        "BODY": json.dumps(
                            [
                                {
                                    "state": state,
                                    "creator": {"id": creator},
                                    "context": context,
                                }
                            ]
                        ),
                    },
                    capture_output=True,
                    timeout=12,
                    check=False,
                )
                self.assertEqual(result.returncode == 0, expected, result.stderr)
                self.assertNotIn(cid.encode(), result.stdout)
                self.assertEqual((root / "calls").read_text(), "send\n")

    def test_command_metadata(self) -> None:
        from release_status import verify

        row = {
            "CommandId": "id",
            "DocumentName": "doc",
            "DocumentVersion": "1",
            "InstanceIds": ["host"],
            "Comment": "marker",
            "TargetCount": 1,
            "Targets": [],
            "Status": "Success",
            "CompletedCount": 1,
            "ErrorCount": 0,
            "DeliveryTimedOutCount": 0,
        }

        def check(**changes: object) -> str:
            return verify({**row, **changes}, "id", "doc", "host", "marker")

        self.assertEqual(check(), "success")
        for status in ("Failed", "TimedOut", "Cancelled"):
            self.assertEqual(check(Status=status), "failure")
        for key in row:
            with self.assertRaises(ValueError):
                check(**{key: "invalid"})

    def test_operator_preview_and_publish(self) -> None:
        import json
        from unittest.mock import patch

        import release_status as status

        cid = "01234567-0123-0123-0123-012345678901"
        sha = "a" * 40
        digest = "b" * 64
        target = "i-" + "c" * 17
        account = "0" * 12
        env = {
            "MUMBAI_APPROVED_SHA": sha,
            "MUMBAI_APP_DIGEST": "sha256:" + digest,
            "TRIPETA_ACCOUNT": account,
            "TRIPETA_APP_INSTANCE": target,
        }
        response = json.dumps(
            [
                {
                    "CommandId": cid,
                    "DocumentName": f"TripETADeploy-{sha}-{digest}",
                    "DocumentVersion": "1",
                    "InstanceIds": [target],
                    "Comment": "tripeta-12-1",
                    "TargetCount": 1,
                    "Targets": [],
                    "Status": "Success",
                    "CompletedCount": 1,
                    "ErrorCount": 0,
                    "DeliveryTimedOutCount": 0,
                }
            ]
        )
        for publish in (False, True):
            args = ["release_status", cid, "12", "1"] + (
                ["--publish"] if publish else []
            )
            with (
                patch.dict("os.environ", env, clear=True),
                patch("sys.argv", args),
                patch.object(
                    status, "call", side_effect=[account, response, status.OWNER, ""]
                ) as invoke,
            ):
                self.assertEqual(status.main(), 0)
                self.assertEqual(invoke.call_count, 4 if publish else 2)
                if publish:
                    self.assertIn("POST", invoke.call_args.args)
                    self.assertNotIn(cid, str(invoke.call_args.args))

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

    def test_app_platform_is_independent(self) -> None:
        workflow = yaml.safe_load((WORKFLOWS / "cd.yaml").read_text())
        guard = workflow["jobs"]["deploy"]["if"]
        self.assertNotIn("vars.LAB_PLATFORM", guard)
        self.assertIn(
            "vars.LAB_BLUE_GREEN == 'on' && vars.TRIPETA_APP_PLATFORM == 'parquet' && "
            "vars.MUMBAI_APPROVED_SHA == github.sha && (",
            guard,
        )

    def test_legacy_jobs_require_independent_opt_ins(self) -> None:
        # Exact comparisons keep disjunctions (especially rule publishing)
        # inside the old predicate, never outside the opt-in checks.
        main = "github.ref == 'refs/heads/main'"
        promote = main + " && github.run_attempt == '1'"
        platform = "vars.LAB_PLATFORM == 'on'"
        serving = "vars.LAB_SERVING == 'on'"
        expected = {
            "canary": {"canary": ""},
            "destroy": {"destroy": "inputs.confirm == github.event.repository.name"},
            "llm": {"deploy": "vars.LAB_LLM == 'on'"},
            "mcp": {"test": "vars.LAB_MCP == 'on'", "image": "", "deploy": ""},
            "observability": {
                "check": "vars.LAB_OBSERVABILITY == 'on' && " + main,
                "alloy": "",
                "rules": "github.event_name == 'push' || inputs.load_rules",
            },
            "platform": {"test": platform, "image": "", "deploy": ""},
            "promote": {"protection": promote, "promote": promote},
            "rollback-app": {"rollback": main},
            "serving": {"test": serving + " && " + main, "image": "", "deploy": main},
            "status": {"status": platform, "app-host": serving},
        }
        files = {p.stem: p for p in WORKFLOWS.glob("*.y*ml")}
        self.assertEqual(set(files), set(expected) | {"ci", "cd"})
        for name, jobs in expected.items():
            workflow = yaml.safe_load(files[name].read_text())
            self.assertEqual(set(workflow["jobs"]), set(jobs))
            switch = name.upper().replace("-", "_")
            required = (
                "github.repository == 'rajatrsrivastav/TripETA' && "
                "github.repository_id == '1466202761' && "
                f"{main} && github.ref_protected && "
                f"vars.ENABLE_AWS == 'true' && vars.TRIPETA_{switch} == 'on'"
            )
            for job, original in jobs.items():
                with self.subTest(workflow=name, job=job):
                    suffix = f" && ({original})" if original else ""
                    self.assertEqual(workflow["jobs"][job]["if"], required + suffix)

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
