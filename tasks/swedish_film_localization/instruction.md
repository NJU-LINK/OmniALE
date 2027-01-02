## Role & Background

Create a Mandarin localization of the 720-second Swedish excerpt of source film while preserving each character's vocal identity. The local distributor needs a Mandarin performance and an accurate Swedish subtitle record.

## Input Materials

The read-only material paths below are available for this task. MATERIALS.md lists the model-visible inputs.

- /workspace/materials/MATERIALS.md
- /workspace/materials/README.md
- /workspace/materials/input/hard_constraints.json
- /workspace/materials/input/music_effects.wav — 720.000000 s, pcm_s24le 48000 Hz, 2 ch
- /workspace/materials/input/occurrence_catalog.json
- /workspace/materials/input/original.wav — 720.000000 s, pcm_s24le 48000 Hz, 2 ch
- /workspace/materials/input/source.mp4 — 720.000000 s, h264 1024×576 at 25/1 fps, aac 44100 Hz, 2 ch
- /workspace/materials/input/terminology.json
- /workspace/materials/submission_schema.json

Role identity is assessed on the delivered performance. The occurrence catalog provides navigation hints. Verify each event, speaker and spoken performance against the source. The cinema release must retain visible original picture and a non-silent Mandarin mix.

## Task Objectives

1. Use the 62 search references to locate speech, identify turns and transcribe Swedish.
2. Account for negation, laughter, offscreen voices and repeated lines.
3. Mix character stems against the supplied estimated music/effects bed and retain credible vocal identities.
4. Supply timed source events and voice provenance and make both mixes replayable from the delivered stems.

## Deliverables & Technical Specifications

Keep 1024×576 at 25 fps and the original frames. Supply bilingual subtitles, source-aligned full-length character stems, phone mono, cinema stereo and an offline reconstruction script.

Write the following to /workspace/output/. Preserve all required schema fields and include any dependent assets for reopening and rebuilding.

- dub_zh.mp4
- mix.wav
- effects_track.wav
- mobile_mix.wav
- subtitles_zh.srt
- subtitles_sv.srt
- bilingual.ass
- speakers.json
- translation_plan.json
- mix_config.json
- continuity_ledger.json
- rebuild.json
- README.md

Also deliver transcript_sv.txt, transcript_zh.txt, source_events.json, voice_provenance.json, one full-length WAV for each role and an executable offline reconstruction entry identified in rebuild.json. Use Swedish for source text and Mandarin for the dub. Label screen text and every source occurrence. Maintain ≥97% of role-stem activity inside planned events and at least four actual speaking roles. Include the actual voice method and source intervals for each role.
Use input/hard_constraints.json, terminology.json and submission_schema.json. Each dialogue stem is 48 kHz stereo, full-length and post-processing. effects_track.wav is supplied M&E times one global gain in [−12,0] dB. mix.wav sums the role stems and effects with ≤2% relative waveform error and <80 ms duration difference. Cinema mix and muxed sound must reach −16±1 LUFS and ≤−1 dBTP (0.1 dB measurement tolerance). Mobile mono uses 0.5(L+R), global gain in [−12,6] dB and limiting at −2 dBTP. Target −18±1 LUFS. Use mono_downmix_gain_limiter and document exact settings. The reference limiter uses attack=5, release=50, level=0, latency=1 and limit=0.7943282347. Equivalent chain waveform error ≤2%.
Use the matching ZH and SV ASS styles with speaker_id in Name. Match SRT and ASS active displays ≥98% and each plan/subtitle text precision and recall ≥95%. Chinese ≤18 non-space characters/line and ≤10/s, source language ≤42 characters/line, at most two lines per language. Standard cues span 0.4–7 s. A documented brief interjection may span 0.2–0.4 s. Burn both languages into the bottom 32% only. Record C01–C08 once each in continuity_ledger.decisions. Include source_ids, zero-based event_indices, timed source evidence, decision and rejected alternative. C02 needs one evidence interval, the others at least two. Write a clean offline rebuild command that renders to its supplied output argument. Preserve repeated expressions, speaker identity, negative scope, source timing, critical effects and mobile intelligibility.

The delivery is assessed for faithful written and audible meaning, original-role voice fidelity, voice consistency and distinction, performance, cinema/mobile mix intelligibility, and technical reproducibility. Preserve who did what, negation, quantities, time and conditions. Missing or reversed lines, wrong speaking roles, disruptive double speech, missing key effects and missing mobile voices are unacceptable.

Write text files as UTF-8 (an optional UTF-8 BOM is accepted). In rebuild.json, use argv as an array of arguments with no shell expansion. The evaluator substitutes {python} with its Python 3 executable, {input} with the read-only materials root, {submission} with the relocated submission directory and {output} with a fresh output directory. The command runs offline from the relocated submission directory and must regenerate dub_zh.mp4, mix.wav, mobile_mix.wav and effects_track.wav in {output} from supplied inputs and the remaining read-only project assets. Those four renders are withheld. Use /tmp or {output} for temporary files. Preserve frame and sample counts, stream format and timing. Maximum per-frame mean absolute grayscale error at 160×90 is 6/255. Relative RMS error limits are 2% on each WAV and 12% on the cinema audio. The rebuild counts in one technical group.

## Constraints & Integrity Rules

Use the supplied media. Do not retrieve the original source, answer keys or prior submissions, outsource interpretation or upload input media. Preserve source time and identity except for the transformations explicitly requested. Do not search for the original recording, score, dataset answers or previous submissions. Do not upload the media or delegate the solution to an external model or general-purpose VLM API.

## Execution & Submission

See /workspace/ENVIRONMENT.md for the runtime, tools, network rules and working directories. Your first explicit final delivery concludes the evaluation.
