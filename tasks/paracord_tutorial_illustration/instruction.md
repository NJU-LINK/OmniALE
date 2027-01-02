## Role & Background

You are writing an illustrated beginner guide to a paracord tutorial. Readers must also be able to resume four partially completed examples.

## Input Materials

- `input/tutorial.mp4` — source video with narration. `input/source.en.vtt` — fallible automatic English captions.
- `input/learner_cards.json` and `input/learner_cards/` — four groups of photos and orientation descriptions. The last photo in each group is the current state.
- `input/source_record.json`, `public/checklist.json` and `public/answers-template.json` — source notes and required checks.
- `format.md` — delivery paths and technical formats.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Explain setup, crossings, repetitions, stopping and checks. Use consistent strand labels for all diagrams, photos and instructions.
2. Write four continuation cards specifying the insertion point, next action and how to check the outcome. Provide two reversible fixes.
3. Print the numbered answers on the cited pages. Supply the page, source interval and figure references in `evidence_map.json` following `EVIDENCE_FORMAT.md`. Each continuation card must cite both its answer and illustration pages, which may be the same page.

## Deliverables & Technical Specifications

- `tutorial.pdf` with selectable Simplified Chinese text and printable figures, `evidence_map.json`. Optionally provide `answers.json` using the supplied template. Preserve source credit and inspect every rendered page.

## Constraints & Integrity Rules

Verify the audio and demonstration together. Use supplied images and video frames or original diagrams. Do not obtain an external solution.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for compute, approved local models, installed software, GUI access and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
