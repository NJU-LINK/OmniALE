## Role & Background

You are editing Foley for a silent sequence from Spring. Deliver one completed soundtrack for the supplied locked picture.

## Input Materials

- `media/picture_v1.mp4` — 150-second silent locked excerpt, 1920 × 804 at 24 fps (3,600 frames). `input_manifest.json` supplies the frozen video specifications.
- `format.md` — delivery paths and technical formats.

All input paths above are relative to read-only `/workspace/materials/`.

## Task Objectives

1. Use separate layers for ambience, human Foley, props, creatures and effects. Time each foreground event to the corresponding action.
2. Edit playable clips and fades in REAPER. Combine the rendered mix with the original picture in Shotcut.
3. Keep the ambience continuous and leave the foreground Foley intelligible. In the editable project, apply a −4 dB trim to AMB alone from 30 to 100 seconds, with 0.5-second fades at the boundaries. The trim is relative to your own underlying ambience mix. Record the automation in `processing_manifest.json`.

## Deliverables & Technical Specifications

- Under `v1/` deliver `final.mp4`, `mix.wav` (48 kHz stereo 24-bit PCM), `stems/{AMB,FOLEY_HUMAN,FOLEY_PROPS,CREATURE,SFX}.wav`, `reaper/session.rpp`, `shotcut/project.mlt`, and `media/`.
- The delivery also needs `cue_sheet.json`, `asset_manifest.json`, `processing_manifest.json` and `README.md`. Document production in English and make stems sum to the mix.

Use portable relative project media links and verify that the relocated project opens and independently renders the submitted result.

## Constraints & Integrity Rules

Credit every used CC0 or CC BY effect. You may search for individual effects. Do not seek the original film mix or upload task materials to external services.

Use the assigned local tools and models. External documentation and ordinary dependencies are allowed when the task permits them. Do not look up source films, original scores, transcripts, answers or evaluator files. Do not use remote solvers, general-purpose external VLM/Omni APIs, or external third-party agents for any part of the task (excluding the evaluated model itself and its built-in harness).

## Execution & Submission

Submit the completed edit once. All input materials are available at the start. See `/workspace/ENVIRONMENT.md` for compute, approved local models, installed software, GUI access and the five-hour budget. Write final files directly under `/workspace/output/`. Your first explicit final delivery concludes the evaluation.
