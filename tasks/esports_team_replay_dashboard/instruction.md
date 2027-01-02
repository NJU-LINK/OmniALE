# Synchronized Tactical Replay Dashboard

## Role & Background

Produce an AG team replay dashboard for game 1 of the 2026 KPL Annual Finals match, Chengdu AG Super Play versus Jinan RW Xia.

Honor of Kings is a 5v5 team-based game in which players control heroes, contest map resources, and aim to destroy the opposing team's crystal. During combat, the interface shows changes in health bars, ability effects, and briefly displayed numerical feedback. Heroes, minions, jungle monsters, and towers may all appear in the same fight.

## Input Materials

- `/workspace/materials/xuanran.mp4`: 轩染 / Charlotte; 1023.622563 seconds, H.264 video at 852 × 480 with nominal frame rate 30000/1001 fps; AAC audio at 44,100 Hz, two channels.
- `/workspace/materials/zhongyi.mp4`: 钟意 / Da Siming; 1021.987375 seconds, H.264 video at 852 × 480 with nominal frame rate 30000/1001 fps; AAC audio at 44,100 Hz, two channels.
- `/workspace/materials/changsheng.mp4`: 长生 / Mai Shiranui; 1023.589000 seconds, H.264 video at 852 × 480 with nominal frame rate 30000/1001 fps; AAC audio at 44,100 Hz, two channels.
- `/workspace/materials/yinuo.mp4`: 一诺 / Erin; 1023.822688 seconds, H.264 video at 852 × 480 with nominal frame rate 30000/1001 fps; AAC audio at 44,100 Hz, two channels.
- `/workspace/materials/dashuai.mp4`: 大帅 / Dun Shan; 1019.468250 seconds, H.264 video at 852 × 480 with nominal frame rate 30000/1001 fps; AAC audio at 44,100 Hz, two channels.
- `/workspace/materials/commentary.m4a`: 1023.642667 seconds of Chinese official-broadcast commentary, AAC at 48,000 Hz, two channels.
- `/workspace/materials/format.md`: player IDs and the delivery JSON contract.

The durations above are container durations. The video streams have nominal frame rate 30000/1001 fps; their original presentation timestamps, rather than rounded frame counts or the nominal rate alone, define playback timing. All tracks cover the supplied match through the crystal destruction; their starts are not pre-aligned.

## Task Objectives

1. Align all views and commentary to the playback clock of `xuanran.mp4`. Preserve the complete supplied reference timeline through crystal destruction and label every player and hero.
2. Estimate the total damage that Xuanran (Charlotte) and Changsheng (Mai Shiranui) each received from opposing heroes by the end of the match. Count damage attributable to enemy heroes and exclude damage from minions, monsters and structures. Healing itself is not incoming damage. Use the supplied footage to make the estimates and report both totals in `damage_taken.json`.
3. Use aligned broadcast commentary as the main soundtrack; mute individual-view audio to avoid echoes. Add Simplified Chinese key-commentary captions, preserving facts and negation without adding unsupported claims.
4. Highlight the relevant player windows while the commentary emphasizes their actions, mistakes or contributions. Multiple windows may be highlighted when speech and picture support them. Record the spoken facts, selected players, speech boundaries and visible action evidence in the structured commentary format. For each assessed commentary moment, highlighting the correct players is required for credit on its caption, action evidence and highlight timing. Commentary can refer to an earlier action. The supplied overlay helper turns this evidence into Simplified Chinese captions and visible highlight borders.

## Deliverables & Technical Specifications

Write three files under `/workspace/output/`: `dashboard-base.mp4`, `damage_taken.json` and `commentary.json`. The base video is at least 1920×1080. Show the five labeled views and keep the aligned commentary audible. Reserve space for captions and highlight borders. The evaluator overlays the submitted captions and highlights. Start the base at video time zero, use square pixels and even dimensions, and match the reference duration within 0.25 seconds.

The media container is MP4. Video and audio codecs must be supported by the supplied FFmpeg runtime and the complete file must decode without errors. Frame rate and audio sample rate must be positive, readable from the actual media metadata and consistent with the movie's presentation timestamps and the reference playback clock; no single export frame rate or audio sample rate is mandatory. H.264 video and AAC 48 kHz stereo are recommended compatible settings. Do not change the match playback speed to fit an export rate. Store both JSON files in UTF-8, using the field names and identifiers in `format.md`; displayed captions remain Simplified Chinese.

## Constraints & Integrity Rules

Use the supplied media and run permitted tools in the evaluation environment. Do not search for the original footage, original model, source annotations, reference answers or other submissions. Do not upload task media to external recognition services or ask external models or agents to interpret it. General software documentation and ordinary dependencies are allowed. Keep evaluator data outside the working environment.

## Execution & Submission

Read `/workspace/ENVIRONMENT.md` for the software, assigned device, available model weights and wall-clock budget. Inputs are read-only under `/workspace/materials/`; use `/workspace/work/` for temporary files and `/workspace/output/` for final delivery. Your first explicit final delivery concludes the evaluation.
