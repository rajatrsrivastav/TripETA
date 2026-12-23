# Hosted application release

## Proposal for review

The previous CD job depends on a persistent runner on the app host. This public repository also has other workflows that target that runner label. Use a GitHub-hosted runner for the deployment job and keep the current production review requirement. The alternative is a separate isolated runner group with its own lifecycle and access controls.

Pin aws-actions/configure-aws-credentials v6.3.3 to commit 789683517d297d8e6dae7a179e3ab5483a61a739. It exchanges GitHub identity for temporary production access after validation, avoiding stored AWS keys. No account setup is part of this proposal.

## Release requirements

CI checks the ARM64 image by digest, source revision label and embedded Git SHA on main pushes. Before enabling CD, review the immutable release digest against that successful build. Provision the fixed version 1 document for that SHA and digest separately. The offline renderer in operations/release_document.py emits a name and document content. It never submits them. The reviewed host release bundle, including deploy/mumbai-cutover.sh and the cached digest, must already exist on the target. This repository change does not install them.

Keep ENABLE_AWS and TRIPETA_APP_DEPLOY unset until separately approved. Review other consumers of shared variables before enabling them. Require a protected main branch and a restricted production environment, bound identity trust, and a dedicated role restricted to the specific release document and instance. Review the visibility of command results before granting polling access. The job checks successful same-repository push CI, the protected branch tip, Parquet mode, blue-green opt-in, the approved SHA and the release inputs. A manual dispatch must pass the same checks. No PR job receives production access.

## Failure handling

Dispatch once. On an unknown command result, inspect host state before any retry. Disabling future dispatches cannot cancel a command already running. The host owns traffic switching, champion verification and rollback. Validate that monitoring follows the live colour before enabling any switch. Keep deployment disabled if these prerequisites cannot be demonstrated.

Prepared with Codex assistance.

## Proposed isolation of AWS jobs

The legacy platform workflow expects LAB_PLATFORM=on. App CD needs an explicit
Parquet selection. Reusing that variable for both jobs changes platform
behaviour when approving an app release. Keep LAB_PLATFORM unchanged and use
TRIPETA_APP_PLATFORM=parquet alongside the existing app gates.

Require protected main, the expected repository identity, ENABLE_AWS=true
and a dedicated switch on every legacy job, including dependent builds.
A shared switch alone would allow existing lab settings to activate unrelated
jobs. The cost of isolation is one approval switch per workflow, including
emergency rollback. Review this choice again if those jobs are retired or
migrated to separate environments.

These are repository variables evaluated before job execution. Leave all
new switches unset. Each legacy workflow requires its own value of on.

| Workflow | Additional switch |
| --- | --- |
| Canary | TRIPETA_CANARY |
| Destroy | TRIPETA_DESTROY |
| LLM | TRIPETA_LLM |
| MCP | TRIPETA_MCP |
| Observability | TRIPETA_OBSERVABILITY |
| Platform | TRIPETA_PLATFORM |
| Promote | TRIPETA_PROMOTE |
| Rollback app | TRIPETA_ROLLBACK_APP |
| Serving | TRIPETA_SERVING |
| Status | TRIPETA_STATUS |

A matching push can still create skipped runs. Existing event filters,
review requirements and job dependencies remain in force. Enabling a switch
does not authorize a release. Check old queued runs and older workflow refs
before registering any runner. Reverting this proposal requires disabling
AWS first and reviewing the legacy settings. Prepared with Codex assistance.

## Proposed automatic verification after production approval

An unattended callback avoids dependence on a workstation or owner status.
A version-pinned Lambda reads Mumbai command metadata and fresh metrics.
Direct polling from GitHub would expand the deploy role's read scope. The
function instead has a separate read-only role, a dedicated read credential
and possible invocation costs. Revisit if native per-command reads become
available. Reuse pinned boto3 from pipelines. No AWS provisioning authorized.
See operations/release-status.md for permissions and rollback.
