## Role & Background

You are writing a Chinese crochet manual for Sophie’s Universe. The reader needs instructions for the complete pattern and four mid-project continuation cases.

## Input Materials

- `input/videos/part-01.mp4` through `part-18.mp4`, plus the English transcripts identified by `input/source_index.json` — task-local episodes, chapter ranges and timing.
- `input/cards/` — four continuation photos and orientation notes.
- `evidence.schema.json`, `public/checklist.json`, and `public/answers-template.json` — machine-readable output formats.
- `format.md` — delivery paths and technical formats.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Cover rounds 1–113 with repeat unit, insertion point, turning points, stitch counts and closure. Mark round 25 as optional.
2. Illustrate difficult steps with annotated frames or diagrams. Give the next stitch and a visible anchor and check for each C01–C04 continuation card. Include two reversible corrections.
3. Print each numbered answer on its cited page. For every round and card, give the pages, episode number and local start/end seconds in `evidence.json`. Illustrate each continuation card on its answer page. For the optional round, explain the option even if skipping it in practice.

## Deliverables & Technical Specifications

- `tutorial.pdf` with selectable Simplified Chinese text and searchable round headings, `evidence.json` with 1-based page numbers and episode-local times. Optionally provide `answers.json` using the supplied template. Include creator attribution in the PDF.

## Constraints & Integrity Rules

Use supplied episodes, transcripts and photos to determine the correct instruction. Do not use an upstream pattern or an external solver.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for compute, approved local models, installed software, GUI access and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
