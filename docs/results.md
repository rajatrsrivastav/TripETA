# Hosted release checks

On 2026-12-22 UTC, isolated base 659a5c049f360080e7ef2f74de6f02372ead38fc plus the hosted release changes, make check exited 0 after reusing identical pinned provider files to recover from local disk exhaustion. App 34, pipelines 52, serving 12 and MCP 3 passed. Docker was unavailable locally, so the repository requires hosted verification of observability checks.

Running pipelines/.venv/bin/python -B -m unittest discover -s operations -p 'test_hosted_release.py' passed six offline tests. The tests use fixtures for credentials, GitHub, image metadata and command outcomes. No AWS deployment or image build was exercised locally.

## Automatic verification rehearsal

2026-12-23 UTC, base c5471f0d1caa9a4a4c9873105371abe6a4ba9c5b plus the proposed verifier changes. Running
`pipelines/.venv/bin/python -B -m unittest discover -s operations -p test_hosted_release.py`
reported 11 tests OK. The offline fixtures simulated dispatch, command metadata,
time limits and fresh or stale target samples. No live release or verifier invocation.
