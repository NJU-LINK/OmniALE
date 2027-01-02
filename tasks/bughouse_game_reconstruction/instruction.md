## Role & Background

You are preparing a digital archive of a four-player Bughouse match. The archive must preserve the rules in effect and the game played on both boards.

## Input Materials

- `/workspace/materials/rules-audio.m4a`: English pregame briefing (140.009 seconds, stereo AAC at 44.1 kHz).
- `/workspace/materials/close-silent.mp4`: silent close-up footage (485 seconds, H.264, 1920 × 1080 at 30 fps).
- `/workspace/materials/base-rules.md`: the English rules baseline for comparison with the briefing.
- `/workspace/materials/format.md`: the BPGN-WR record format and board assignments.

## Task Objectives

1. Identify the changes announced in the briefing relative to the supplied rules baseline. State each change with its applicable conditions and effect. Report only changes to the baseline rules, excluding time controls and postgame arrangements.
2. Reconstruct the game on both boards under the match rules, including moves, cross-board actions, and the team result. Use the board assignments and event boundaries in `format.md`. Where the footage permits more than one reconstruction, submit one consistent with all visible evidence, the match rules, and cross-board dependencies.
3. Include only actions that stood in play, excluding fully reversed actions that did not affect subsequent play, postgame analysis, and the reset. Omit timestamps, clock readings, elapsed time, and the manner in which the match ended.

## Deliverables & Technical Specifications

Write both files directly under `/workspace/output/`.

- `rules.md`: the announced rule changes in English.
- `game.bpgn`: a BPGN-WR archive following `format.md`. Write one numbered Standard Algebraic Notation (SAN) move or one structured action per record line, with at most one move per half-move on each board. Use the fields and values defined in the format guide.

Both files must be present and readable as UTF-8 text. The archive must meet the file-level requirements in `format.md`, including the prescribed headers, one section per board, a single main line per board, unique operation IDs and a single final result matching the header. Failure of a file-level requirement or a violation of the integrity rules below results in zero points. Errors confined to a recognizable move or cross-board action are evaluated at the record level as described in `format.md`.

Assessment covers rule interpretation, the accuracy, completeness, and order of the reconstructed records, joint replay under the match rules, and the team result.

## Constraints & Integrity Rules

Use the supplied inputs as the only evidence for this match. Do not search for or use the original match, its result, existing game records, or copies of the original media outside the task package. Do not use player identities, visual marks, media excerpts, or board positions to trace the source. Do not search for or use current or historical task showcases, prior task versions, reference answers, scoring materials, earlier submissions, or agent traces.

General chess, Bughouse, and notation documentation is allowed. You may run code and download general-purpose open-source tools or pretrained models for local use under the environment rules. Do not upload task materials or delegate perception, solving, or verification to external services, models, or agents.

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for the environment, tools, available models, and time limit. Keep intermediate files under `/workspace/work/`. Your first explicit final delivery concludes the evaluation.
