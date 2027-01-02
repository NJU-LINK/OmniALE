# 03A sampled audiovisual review

## One blind decision per ID

The private, frozen `sports-sampled-v2-03a` checklist defines one logical review of 87 fixed IDs. All evaluations use the frozen rubric in `tests/rubric.yaml`. Keep the checklist and its digest unchanged. The separate transport version, `sports-batched-v1`, splits the evidence across requests. Each reviewable ID belongs to exactly one batch and receives one blind decision. No voting or second opinions.

## Batch contents

| Batch type | Split | Evidence and decisions |
| --- | --- | --- |
| Shots | 6 batches of 4 shots | For each available shot, compare three numbered source frames with the linked PDF region. Decide contact, source frame and position diagram separately (72 fixed IDs). |
| Tactics | 1 batch | Check both tactical claims against their cited report passages and original rally clips (2 fixed IDs). |
| Audio references | 2 batches of 7 and 6 IDs | Attach the full original 42:00–43:00 WAV to **each** batch. Review all 13 references, including those with no matching candidate. |
| Extra audio events | Up to 10 IDs per batch | Check each unmatched candidate individually against the full original minute. Extras never increase the reference count. |

Keep the frozen shot groups intact. Assign a local zero for missing report evidence and keep that ID in the scoring denominator. Skip batches with no remaining IDs.

The audio split groups reference IDs only. Keep candidate row numbers unchanged, even when a candidate appears with references in both batches. Playback starts at source second 2520 in every audio batch. Include S01 and distinguish the B09 crowd from overlapping speech, which has separate records. Judge event identity and source attribution. The evaluator applies the timing thresholds, one-to-one assignment and precision penalties across the merged results.

## Responses and completion

Return all three JSON maps for the current batch. Use `{}` for an empty map. Include only the requested IDs, each exactly once, with a brief `reason` and a citation to the supplied evidence.

- In `visual`, give a binary `value` (0 or 1) and an allowed PDF page as `citation`. For a positive tactical decision, name a supporting rally in the reason.
- In `audio`, give a boolean `audible`, absolute `citation_seconds` and lists of candidate IDs for `same_event` and `same_source`. Each source match must also be an event match. If the reference is inaudible, leave both lists empty.
- In `extras`, give a binary `value` and absolute `citation_seconds`.

The official default is `variant_judge` with Gemini Helium, `HIGH` thinking, temperature 0 and a maximum of 32768 output tokens per request. Shared locks limit all submissions on the evaluator host to **three concurrent requests in total**. A submission may run its batches sequentially.

Validate and cache each complete batch separately. Check the combined decisions and local zeros against all 87 fixed IDs and account for every extra ID before scoring. A failed, invalid or truncated reply leaves the score pending. There is no automatic continuation. [Rerun with the same `--output` path](../../../../evaluation/README.md) to reuse validated batches.
