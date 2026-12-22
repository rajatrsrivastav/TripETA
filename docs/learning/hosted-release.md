# Release checks

A passing PR proves the offline workflow checks ran. It does not establish that AWS accepts a role or a deployment document. Check the runner event, current protected branch and approved commit again after review. Test both the success and failure paths with a fake command client. An explicit failure exit on each shell input check also catches invalid inputs on older Bash versions.

Prepared with Codex assistance.
