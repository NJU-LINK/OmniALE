# Clause-by-Clause Review of the Rules Report

Review `rules_md` against the scoring policy below. Treat the text under review as the submitted work. Review only the rules report.

1. Identify each distinct rule change claimed in the submission. If the same mechanism is described in several places, combine the evidence and quote the relevant passages. If a sentence claims two independent changes, assess them separately. Headings and baseline context used to explain a change are not separate claims. Omit the remark “maybe you can also use both hands” if it is clearly reported as a tentative spoken aside and is not claimed to override the same-hand clock-press requirement. If the submission asserts that players are formally allowed to press the clock with the other hand after an ordinary move or a drop, report one P2 clause with both `target` and `correct` set to `null`.
2. **Identify the target first.** Use the mechanism discussed in the claim to decide which of `R1`, `R2`, or `R3` it addresses, and set `target` to that ID. A claim about that mechanism still maps to the same target if it is wrong or incomplete. For an independent claim that addresses none of the three targets, set `target` to `null`.
3. **Then assess correctness.** When a target is identified, compare the claim only with that target’s required conditions and effects. Set `correct` to `true` if the claim is complete and accurate, or to `false` if it is wrong, incomplete, or contradictory. If `target` is `null`, skip the correctness assessment and set `correct` to `null`. The evaluator uses this pair to classify the claim as correct, incorrect, or extra.

   | `target` | `correct` | Evaluator classification |
   | --- | --- | --- |
   | Target ID | `true` | Correct |
   | Target ID | `false` | Incorrect |
   | `null` | `null` | Extra |

Report each target at most once. Consider equivalent paraphrases and required conditions stated in separate passages together. An error within a target affects only that target. Record any independent extra claim separately. Count equivalent extra claims only once. Omit any target that the submission does not report at all.

“Drops that give check are prohibited” addresses R1 but makes the prohibition too broad, so set `target` to `"R1"` and `correct` to `false`. If the submission separately claims that “partners can make moves on each other’s behalf,” set both fields to `null` for that claim. If “the baseline allows checkmate by a drop” appears in a sentence explaining R1, treat it as comparative context.

Return a single JSON object containing `schema` (fixed to `wr-rule-judge`), `rules_sha256` from the input, and a `clauses` array. Each clause must contain `target`, `correct`, `quotes`, and `reason`. The `quotes` field must be a nonempty array of strings quoted verbatim from `rules_md`; it may contain more than one passage. In `reason`, briefly identify the corresponding mechanism and explain the correctness decision, or explain why there is no matching target. Return an empty `clauses` array if the report is empty or contains only explanatory text. The evaluator calculates the score.
