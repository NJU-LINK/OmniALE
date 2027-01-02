# Shared judge client

`gemini_judge_client.py` accepts Gemini Helium with thinking level `HIGH`. Supply `GEMINI_API_KEY` through the host environment, or set `GEMINI_API_CONFIG` to a protected JSON file outside the checkout containing `api_key` and, if needed, `endpoint`. The endpoint must implement the Gemini content API. Do not put judge credentials in the agent environment. Use a fresh results directory per submission and inspect the resulting metadata before comparing scores.

This configuration applies to the shared client, not every task-specific tool. Follow each task's `evaluator.py --help` and the [host environment guide](../README.md). A transport error, an invalid response or a missing key is not a model score.
