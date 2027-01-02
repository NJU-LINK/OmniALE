# Host evaluation

Score outputs separately from the agent. Install the [host assets](../docs/PUBLIC_ASSETS.md) first. Keep evaluator credentials, reference media and labels off the candidate machine. Review any executable submission in an isolated runtime; do not execute it directly on a credentialed host.

## Dependencies

Linux x86-64, Python 3.12 with venv, FFmpeg and FFprobe are the baseline. Browser tasks need Node.js, npm, Chromium and the platform libraries for Playwright. Use an account able to create the environment root or set `EVAL_VENV_ROOT` to a writable directory. The setup downloads packages and browser components.

```bash
export EVAL_VENV_ROOT="$HOME/omniale/eval-envs"
export HF_HOME="$HOST/eval/huggingface"
bash evaluation/setup_eval_envs.sh
```

The core, audiovisual arrangement and [CAMPPlus](CAMPPLUS_RUNTIME.md) environments have separate dependency constraints. Run `python tasks/<id>/tests/evaluator.py --help` and check any task-local `requirements.txt` first. Some tasks require additional application binaries, local model paths or replay services. See the [shared judge client](common/README.md) for its settings.

## Scoring

Install the [host-only references](../docs/PUBLIC_ASSETS.md#host-only-references) before running the tests or scoring a submission. Use Gemini Helium (`gemini-helium`, `HIGH`) for model-based judgments. Never share judge credentials, caches or references with the agent.

```bash
python "tasks/$id/tests/evaluator.py" --help
```

Use the task-specific entry point and required arguments. Capture status, raw score, components, any gate or cap, duration and evaluator settings. Never replace missing scores or service failures with zero. For judge-based results record the actual provider, model, effort, prompt version, number of calls and reuse of cached decisions. Compare submissions under identical settings. API and judge costs are additional to the five-hour solving budget.

For a local smoke test use `python host/smoke.py`. To run the evaluation tests in an environment with the required test dependencies, use `python -m pytest -q evaluation` from the repository root.

## Archive a completed evaluation

After scoring, collect **one run's dedicated evaluator directory** into a new directory. Do not point the collector at a submission, workspace or multi-run tree. It reads local JSON only and never runs a scorer or calls a judge.

```bash
python host/collect_result.py "$RUN/eval" --out "$RUN/archive"
```

The only output is `archive/result.json` (`omniale.result.v1`). `primary` names the original summary. `reports[primary]` contains that full JSON object; other `reports` entries use relative paths, including nested `raw.json`, `details.json` and judge receipts. Read `reports` for checklist and event evidence, including evidence embedded directly in the primary report. No non-JSON files or missing receipts are reconstructed.

Top-level `status` and `task_id` come from the primary report when present. `score` is unscaled, never inferred from a receipt, and may be null for pending, diagnostic, validation-only or failed evaluations. Inspect `reports[primary]` for the original value and eligibility flags. A verified zero is distinct from a missing score. This archive is not a leaderboard eligibility decision.

For multiple or nonstandard report names specify `--primary relative/path.json`. For conflicting or custom point fields specify `--score-field final_score`. Ambiguous reports, invalid JSON and existing archive directories are rejected. Treat the result as **private evaluation evidence**: it may contain prompts, reference data or sensitive information. Redact separately before sharing.
