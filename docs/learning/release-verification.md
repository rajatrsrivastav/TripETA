# Distinguishing a timeout from a failed cutover

An unknown command result can leave traffic on either colour. Repeating a
deployment to clear a failed check risks switching it again. The workflow
checks the command identity and completion first, then requires samples
newer than that observation. A successful scrape alone cannot prove routing.
The host must verify its actual route and prediction before reporting success.

Prepared with OpenAI Codex.
