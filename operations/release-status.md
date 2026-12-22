# Confirm a TripETA release

The production job submits one immutable command. The GitHub role cannot read
command results. The repository owner checks Mumbai metadata with existing
operator access and confirms the result through a commit status. The owner is
trusted to report truthfully. This is a manual handoff, not unattended CD.

1. Check the production review, current protected main SHA and its approved
   image digest. Use an existing local AWS profile with command metadata read
   access. Set AWS_PROFILE, TRIPETA_ACCOUNT, TRIPETA_APP_INSTANCE,
   MUMBAI_APPROVED_SHA and MUMBAI_APP_DIGEST from the reviewed release.
2. In Mumbai Run Command history, find the command with comment
   tripeta-RUN_ID-ATTEMPT during this run. Never paste output into GitHub.
3. Run `python3.12 operations/release_status.py COMMAND_ID RUN_ID ATTEMPT`.
   Compare the preview context with the waiting workflow log. The context
   includes a hash of the actual command ID. Check the live route, trained
   prediction and fresh monitoring independently before confirming success.
4. Only when publication is authorized, repeat with `--publish` using the
   owner's existing GitHub login. This publishes the context and success or
   failure on the approved SHA. No AWS output or command ID is published.
   The workflow checks the latest matching owner status in the newest 100
   statuses every 15 seconds for up to 60 polls. An API error, unknown result
   or timeout fails closed. Failure does not undo an already executed command.
   Reconcile host state before retrying. Never rerun just to check status.

A merge changes main. Review the new image and pin its document, policy,
cache and digest before any activation. Leave the AWS and deployment opt-ins
unset until separately authorized. To abandon this proposal, close the draft
and remove only the newly created environment variables after review.
