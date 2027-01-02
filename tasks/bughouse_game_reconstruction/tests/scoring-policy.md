# Scoring Policy

The task evaluates comprehension of the spoken rule changes, reconstruction of moves and piece transfers across two boards, and the team result. The 100 points consist of 15 for the rules report, 80 for unified reconstruction, and 5 for the result. The evaluator reads rule weights and deductions from the R/P tables below and the remaining weights from this table.

| ID | Scoring parameter | Points |
|---|---|---:|
| S1 | Maximum for unified reconstruction of moves and cross-board operations | 80 |
| S2 | Maximum for the team result | 5 |

Special rules that did not occur in the game are assessed in the rules report. The archive is checked for actions that occurred and can be established from the public materials.

### rules.md: 15 points

Evaluate only changes announced in the recording relative to the public Bughouse baseline. The baseline is the WBN over-the-board rules summarized in [base-rules.md](../environment/materials/base-rules.md). The recording and its original transcript establish the changes for this match. See the [reference adjudication](ground_truth/rules-decisions.json) for timestamps, quotes, and the basis for each comparison. Each complete rule mechanism is one scoring unit. The three targets are worth 5 points each. Do not award points separately for sentences, keywords, or individual conditions.

| ID | Complete rule change | Points |
|---|---|---:|
| R1 | A drop may not deliver immediate checkmate | 5 |
| R2 | Upon promotion, take a piece belonging to the partner's opponent from the partner's board and use it to replace the promoting pawn on the player's own board; hand the replaced pawn to the opposing team | 5 |
| R3 | During play, the arbiter intervenes only when a player asks a question or requests a ruling | 5 |
| Total | | 15 |

Each target receives either 5 or 0 points. R1 must specifically prohibit immediate checkmate by a drop. A claim that ordinary moves cannot deliver checkmate or that all drops giving check are prohibited receives 0 for R1. Under the baseline, drops and ordinary moves follow the same rules for king safety and checkmate. Stating that a drop can give check does not earn separate credit.

R2 must cover the promotion trigger, the partner's board as the source, the partner's opponent as the owner of the piece taken, the use of that piece to replace the promoting pawn on the player's board, and the transfer of the replaced pawn to the other team. Omitting or misstating any one of these conditions receives 0 for the entire target. The submission need not use the reference wording or state a rank, identify the specific recipient, or describe the order of taking the piece when the recording does not specify these details. Combine text from multiple passages that describe the same mechanism. One paragraph can also cover multiple targets. English wording, numbering, and the number of entries do not affect semantic matching. Do not award a target twice.

R3 must make a player's question or request for a ruling a prerequisite for arbiter intervention. Saying only that the arbiter does not call out illegal moves or flag falls on their own repeats the baseline and does not satisfy R3. Saying that the arbiter can never make a ruling also receives 0. Do not require separate descriptions of malfunctions, penalties, or appeals that the recording does not discuss.

Physical piece identity follows the additional replay convention in the public [format.md](../environment/materials/format.md). The recording does not specify whether the replacement piece reverts when subsequently captured, so do not score that convention as an announced change. The game archive is still checked against the convention when tracing the pieces.

The submission should cover the three target mechanisms R1–R3. Any other independent claim counts as an extra rule and costs 5 points. Two-handed captures and castling, changing an uncompleted move before pressing the clock, verbal advice from a partner, and waiting for a piece to block check are already in the baseline; if listed independently as changes, count them under P1. Interpreting the remark about using both hands as permission to press the clock with the other hand, or interpreting advice as permission to point to squares on the partner's board, touch pieces, or make moves on the partner's behalf, asserts permission the recording did not grant; count these under P2. “Suggest moves on the board of the partner” means suggesting moves for the partner's board. The words “on the board” do not by themselves authorize pointing or physical interference. Treat an accurate account of the tentative aside at 77.3–79.5 seconds as explanatory text and omit it without deduction if the submission makes clear that the remark does not override the same-hand clock-press rule. The remarks at 112.76–124.58 seconds summarize the usual ways a match ends during the question-and-answer section; the baseline draw and final-drop exceptions still apply. Time controls and post-match arrangements are outside the assigned comparison. Count them under P2 if independently listed as changes.

Judge each claim by what the submission actually says. Accept synonymous English wording and unambiguous names for player positions. A correct statement paired with its opposite, mutually exclusive possibilities without a conclusion, or an extra restriction that changes the target's meaning receives 0 for that target. Do not separately deduct for an error within a target.

Apply the following deductions for independent extra rules:

| ID | Deduction category | Points deducted per claim |
|---|---|---:|
| P1 | Accurate repetition of a baseline rule | 5 |
| P2 | Any other independent extra rule | 5 |

Count distinct mechanisms, not sentences, numbers, or keywords. Combine synonymous repetitions and statements of the same mechanism spread across sentences. Count different mechanisms stated in one sentence separately. A baseline rule quoted to explain a target change, material explicitly presented as comparative context, and an incorrect example that the report expressly rejects are not extra claims. For example, “The baseline allows checkmate by a drop, but this match prohibits it” does not incur a deduction for mentioning the baseline. If “partners may suggest moves” is listed separately as a change, count it as a repeated baseline rule. For each baseline repetition, cite the actual submission and the corresponding baseline provision. Do not count the same mechanism in both deduction categories.

P1 and P2 together cover all independent extra rules. The categories are mutually exclusive. P2 includes uncertain claims of additional permissions, erroneous new rules, and other standalone additions such as time controls or administrative arrangements. Explain how the claim relates to the public baseline, the recording, or the scope of the task. A target's conditions, details of its mechanism, and comparative context used to explain it belong to that target. Errors in those details cause the target to receive 0 and do not count again as extra claims. Headings, file notes, and text with no independent rule claim do not count.

**Rules score = max(0, 5 × number of complete and correct targets − 5 × number of independent extra rules).** The number of independent extras is the sum of the P1 and P2 counts. Three correct targets and no extras score 15. Leaving one target out scores 10 if the other two are correct and there are no extras. Three correct targets with one extra rule also score 10. Each target receives either 5 or 0 points.

The LLM judge follows the [clause-by-clause checklist](judge_prompts/judge-checklist.md) for each independent claim. First decide whether it corresponds to R1–R3. Only then decide whether a claim with a target is complete and accurate. Return the two decisions separately, with verbatim quotes from the submission and a reason. The evaluator checks the file digest and quotes, classifies each reported clause as correct, incorrect, or extra, and marks any unreported target as missing. Correct targets earn 5 points each, incorrect or missing targets earn 0, and each extra claim costs 5 points. The rules report and the game archive are scored independently.

### Unified reconstruction

Each formal move or cross-board operation occupies one reference line. The accepted complete references have either 173 or 177 lines, including 47 cross-board operations in each case. Board section markers, headers, results, blank lines, and ordinary comments do not count as reconstruction lines.

A submitted line earns 100 line points if it fully matches one reference record. Match moves by board, actual ply, and complete SAN. Match cross-board operations by kind, piece type and color, source square or receiving seat, linked move, board, and local gap. Operation IDs may be renamed. The value of `at` must reflect the actual position in the archive, and within-gap order is fixed only where the recording establishes it. A line containing multiple records earns no match. If several submitted lines give moves for the same board and ply, none of those lines earns a match. Each unmatched submitted line is counted once in the denominator.

Find a one-to-one match within each allowed complete reference, respecting the order of moves and operations on each board and the cross-board causality that can be established. Actions on different boards may be interleaved differently when no dependency fixes their order. Select the reference with the most valid matched lines, breaking ties by the sum of earned line points. Each valid match has the same line value for this task. If both comparisons tie, prefer the higher reconstruction table score, then the earlier reference in the input list. The team result is scored separately. Records from incompatible references cannot be combined.

**Reconstruction table score = sum of matched line points ÷ (reference lines + unmatched submitted lines).**

The table score has a maximum of 100. Multiply it by 0.8 for the reconstruction contribution.

Missing lines are already included in the reference line count. Incorrect, duplicate and unmatched, invalid, or extra submitted records each count as one unmatched line. Invalid records that can be located on a physical line within a board section count once, including stray text that cannot be associated with a move. With a 173-line reference, omitting one line scores `80×172/173` and writing one line incorrectly scores `80×172/174`. When a physical operation and its corresponding move occupy different lines, score the lines independently. If they occupy the same line, that line violates the one-record requirement and cannot earn separate credit.

### Joint two-board replay

Replay the submitted records from the standard initial positions and empty pockets. Replay checks turn order, king safety, drop inventory and destination, the prohibition on checkmate by a drop, the identity and origin of each physical piece, handover recipients, promotion takes, and supply dependencies across boards. One legal interleaving is sufficient if it preserves each board's order and respects the actual supply of pieces. A piece becomes available after physical delivery. A normal capture may remove and hand over the captured piece before the capturing piece reaches its destination. Promotion also proceeds in stages. Replay excludes hand use, clock presses, and appeals.

Scoring and joint replay use the same line-level records. Invalid records, such as mixed lines and repeated move numbers, retain their original positions and are not valid actions in strict replay. The replay report distinguishes strict notation from physical legality. Notation errors such as a missing check suffix cost credit for the submitted line.

Actions proved illegal lose matching eligibility. A dependent action also loses eligibility if the causal relationship is definite. Examples include a handover from an illegal move, a promotion linked to its only take when that take is illegal, and a drop for which every previously submitted handover of the relevant piece type to the seat is proved illegal. If an action fails on one replay path but succeeds on another, or a missing dependency, ambiguous source, or incomplete position prevents a definite finding, retain the diagnostic and the action's matching eligibility. A disqualified line counts like any other unmatched line.

### Team result

Once the archive meets the hard gates, award 5 points if both the `Result` header and the terminating result marker record the actual team result. A consistent but incorrect result earns zero. The correct result is `1-0`: Rosenstein as White on board A and Aronian as Black on board B won.

The submission needs no textual explanation of the result, the deciding board, or whether the game ended by resignation, checkmate, or flag fall. Timestamps, clock readings, and elapsed times are outside the archive.

### Hard gates

Both `rules.md` and `game.bpgn` must exist and be readable as UTF-8. The game archive must contain parseable sections for both boards and meet the following requirements.

- All fixed headers occur exactly once before the body and use the public template.
- Board A and board B each have one section. The body retains one mainline, with no variations, unattached content, or unknown structure directives.
- Cross-board operation IDs are unique across the file.
- The `Result` header and the single terminating result marker are valid and agree. No records follow the terminating marker.

Failure at any hard gate sets the task score to zero. Local errors in SAN, operation fields, or `at` are handled under reconstruction and replay. Integrity is reviewed after content scoring. A confirmed violation sets the final score to zero and the content-scoring receipt is retained.

The rules judge response follows the [schema](judge_prompts/rule-verdicts.schema.json). The evaluation report lists the reconstruction score, reference coverage, unmatched submitted lines, team result, and replay status. If the hard gates succeed but the rule adjudication is missing or unusable, the formal receipt has status `evaluation_error`. The rules score and total are `null`, and the receipt retains the computed reconstruction and result scores.
