# Host tools

Start with [installation](../docs/PUBLIC_ASSETS.md). The agent never needs access to this directory.

| Command | Scope |
|---|---|
| `python host/verify_gt_release.py` | Check the checkout and the mapping of all inputs to their digests. |
| `python host/install_assets.py --help` | Select tasks, verify the input archive and optionally restore evaluator assets. |
| `python host/verify_gt_release.py --installed` | Require the complete suite of installed task files. |
| `python host/verify_models.py --help` | Verify files in the agent and evaluator model inventories, including additional snapshots. |
| `python host/stage_task_materials.py --help` | Prepare a standalone candidate directory for a single run. |
| `python host/smoke.py` | Exercise the scoring path without a model request after [installing references](../docs/PUBLIC_ASSETS.md#host-only-references). |
| `python host/collect_result.py --help` | [Archive one finished evaluation](../evaluation/README.md#archive-a-completed-evaluation) and its JSON evidence. |

Do not commit unpacked materials, model caches, credentials, run logs or submissions. Use a clean checkout for work on the source code.
