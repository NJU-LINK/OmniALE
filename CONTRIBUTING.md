# Contributing

Use [issues](https://github.com/NJU-LINK/OmniALE/issues) for reproducible problems. Include the task ID, code revision, archive digests, platform, exact command with credentials removed, expected behavior and a minimal synthetic example. Report an installation failure separately from a scoring disagreement. Do not post source clips, keys, personal information or hidden references.

Work in a clean checkout. Keep the task ID aligned across the directory, `task.toml`, input inventory and evaluator. Include a regression test for scoring changes and explain any effect on comparability. Run `python host/verify_gt_release.py` on the unmodified release and `python host/smoke.py` plus the relevant tests after editing. The release checksum list describes the published tree, not a modified working copy.

The package is provided for non-commercial academic research and evaluation. Third-party media, annotations, fonts, software and model weights remain subject to their respective terms. Access to a file is not a license to redistribute it. Consult `THIRD_PARTY_LICENSES.md` and the upstream model licenses before use. For a rights concern or removal request, [contact the maintainers](https://github.com/NJU-LINK/OmniALE/issues) with the task ID, file path and source. Please do not attach sensitive material.
