# Automatic release verification (proposed)

Production review remains required before AWS access. The previous job polled
for an owner commit status that nobody posted. Run 51190233311 therefore timed
out while the earlier operator record reported SSM success. Never redispatch to
repair a historical check.

The new workflow requires a versioned TripETAReleaseVerifier in Mumbai. It
checks fresh metrics for the opposite (currently serving) colour, serving and the pinned champion before dispatch, sends the pinned command once and waits
up to 15 minutes. A matching SSM success starts a new freshness window. The
next polls require both expected targets up and the correct champion gauge,
with source timestamps after observation and less than 35 seconds old.
The existing pinned host script owns trained prediction checks, the traffic
switch and its immediate rollback. Later monitoring failures fail CI and
require reconciliation. They cannot safely infer which colour to restore.

GitHub reruns are blocked. For a timeout, inspect command history, the host route,
image and model before authorizing a new run. Never use a new dispatch to
repair an old check. A stale, missing or ambiguous metric prevents dispatch
or final acceptance. The metric target is a scrape endpoint, not proof of
routing. Verify the installed host script and its route checks before activation.
This workflow expects a colour change. An already active release must be
reconciled separately. To revert the GitHub change, keep gates closed and
revert this PR via protected main.

## Separate approvals before activation

1. Keep deployment switches absent. Review the PR, new main image and release
   pins. Stage the corresponding immutable command and image separately.
2. Review a Mumbai Python 3.12 Lambda with handler verify_release.handler.
   Use the pinned pipeline SDK and dependencies from the lock. No VPC,
   function URL, triggers, deployment authority or long-lived AWS keys.
   Its role needs ssm:ListCommands restricted to ap-south-1. This API has
   region-wide command metadata visibility, including parameters. Restrict
   the role to the function. Never log responses. The deployment role gets
   lambda:InvokeFunction on only the published version ARN. It gets no
   additional SSM access. Review usage and cost before provisioning.
3. Pin RELEASE_DOCUMENT, APP_INSTANCE, ACTIVE_TARGET (the expected post-switch
   app-blue:8000 or app-green:8000) and CHAMPION_VERSION for the release.
   Configure PROM_HOST, PROM_USER and a dedicated metrics-read-only
   METRICS_READ_TOKEN in protected Lambda settings. Never reuse the write
   credential. Restrict configuration read access. Use a 20 second timeout.
4. Test preflight and negative cases before setting the production variable
   TRIPETA_VERIFIER_VERSION to a numeric immutable version. Run a supervised
   first release. Never publish a manual success to override failure.
5. To disable, close release gates, then remove the version variable and
   separately revoke invoke access. Preserve the existing app and evidence.
   The old operations/release_status.py is for historical metadata inspection.
   Its publication option is unused by this workflow.
