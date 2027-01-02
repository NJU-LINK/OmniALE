## Role & Background

You are preparing an offline piano study site. Students need verifiable answers linked to original audio and score locations.

## Input Materials

- `input/A/performance.wav` and `input/A/score.pdf` — 540.197 seconds and corresponding score.
- `input/B/performance.wav` and `input/B/score.pdf` — 290.075 seconds and corresponding score.
- `input/C/performance.wav` and `input/C/score.pdf` — 707.204 seconds and corresponding score.
- `questions.json` and `QUESTIONS.zh-CN.md` — 20 questions and answer formats.
- `answer-template.json`, `evidence-template.json`, and `DELIVERY_FORMAT.md` — required records and site expectations.
- `format.md` — delivery paths and technical formats.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Answer all 20 questions. Preserve expected pitch spellings, units and timestamp precision.
2. Attach the relevant recording excerpt to each answer and a score location to each answer whose supplied question requires score evidence. Provide direct playback, visible explanations and score navigation.
3. Keep the content visible on the site consistent with the JSON. Verify both mobile and desktop playback offline.

## Deliverables & Technical Specifications

- `answers.json`, `evidence.json`, `index.html`, `assets/` and `README.md`. Use Simplified Chinese explanations, retain musical symbols and pitch spellings and use original unmodified audio for excerpt playback.

## Constraints & Integrity Rules

Use the task-local recordings and scores. Do not download a score, use a remote media player, or search for benchmark answers.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for compute, approved local models, installed software, GUI access and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
