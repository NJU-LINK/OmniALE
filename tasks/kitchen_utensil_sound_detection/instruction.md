## Role & Background

**15 — Detect Impacts and Friction from a Marked Kitchen Utensil**

You are building a repeatable event detector for kitchen footage. A marked frame tells you which utensil each query concerns.

## Input Materials

- `input/A/scene.mp4` and `input/B/scene.mp4` — approximately 54 and 66 seconds, silent, 854 × 480, 25 fps.
- `input/{A,B}/audio.wav` — synchronized 48 kHz 24-bit PCM decoded from the source.
- `input/{A,B}/targets/Q*/target.json` and sibling frames — target identity, region and paths relative to the JSON file.
- `schemas/events.schema.json` — event output schema.
- `format.md` — delivery paths and technical formats.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Track the designated object and attribute audible collisions or friction to it. Treat the marked frame as an identity hint.
2. Run `python3 detect.py --video SCENE --audio WAV --target TARGET_JSON --output QUERY_OUTPUT` for each development query. Apply the same default confidence threshold to held-out queries.
3. Within each query write matching event IDs, categories and intervals to `events.json` and `triggers.jsonl`. Include original AV clips with up to one second of context on each side and a one-page contact sheet with event thumbnails.

The two objects in each scene define two separate queries (four development queries total). `impact` means a distinct hit, tap or clatter; `friction` means audible rubbing, scraping or sustained sliding. Include an event for each marked participant in a contact that makes both objects sound. A visible but silent motion, unrelated kitchen noise or steady background alone is not an event. Use one interval per audible event, including the audible tail, in seconds from the start of the supplied clip.

## Deliverables & Technical Specifications

- `detect.py`, `src/`, `requirements.lock`, `README.md` and `models.json` — runnable implementation and reproducible local model/dependency inventory.
- `results/` — a directory per development query with schema-valid `events.json`, `triggers.jsonl`, AV clips, and the contact sheet. Report query-local seconds and confidence from 0 to 1.
- `CREDITS.txt` and `design-notes.md` — credit sources and describe the method and limitations in Simplified Chinese.

Use `results/<query_id>/` for each development output. Read the ID and sibling image names from `target.json` for every run. File names and IDs can change. The argument `--output` is the query directory itself. Write `events.json`, `triggers.jsonl`, `index.html` and `review/<event_id>.mp4` plus `.jpg` there. If nothing qualifies, return an empty event array, empty trigger file and a readable index. Replay runs offline with a read-only submission; put temporary files in `/tmp`. The assigned `/models` tree is read-only. Include other required inference resources in the submission. Do not use paths outside the provided inputs and runtime, or hard-code development answers.

## Constraints & Integrity Rules

Supply one implementation for every query. Use only the specified inputs, general-purpose local models and declared dependencies at inference time. The host runs the held-out queries.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for compute, approved local models, installed software, GUI access and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
