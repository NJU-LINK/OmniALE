## Role & Background

You are developing an interactive listening and score study guide. The course uses both score-linked examples and listening-only questions.

## Input Materials

- `media/P*/` — audio and score assets for MuSP. `media/H*/` — listening-only assets.
- `pieces.json`, `questions.json`, `templates/answers.json` and `templates/evidence.json` — file inventory, 12 joined audio/score and 8 listening questions, and output templates.
- `format.md` — delivery paths and technical formats.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Answer all 20 questions. For joint questions show the relevant score page, normalized rectangle and audio interval. For listening questions explain why at least one plausible alternative fails.
2. Add bounded original-audio playback to every card. Make the site operate offline with desktop and mobile layouts.

## Deliverables & Technical Specifications

- `answers.json`, `evidence.json`, `site/index.html` with all local dependencies under `site/`, and `README.md`. Use Simplified Chinese explanatory text, preserve pitch spelling and use seconds from the head of the task-local recording.

## Constraints & Integrity Rules

Use supplied audio and notation. Do not retrieve benchmark answers or original scores online. Preserve source credit and use unmodified original excerpts.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for compute, approved local models, installed software, GUI access and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
