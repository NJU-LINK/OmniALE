# Synchronized Tactical Replay Dashboard

## Role & Background

Produce a mid-lane replay dashboard for game 7 of the 2024 KPL Annual Finals elimination match, Chengdu AG Super Play versus Chongqing Wolves, on 2024-11-04.

Honor of Kings is a 5v5 team-based game in which players control heroes, contest map resources, and aim to destroy the opposing team's crystal. During combat, the interface shows changes in health bars, ability effects, and briefly displayed numerical feedback. Heroes, minions, jungle monsters, and towers may all appear in the same fight.

## Input Materials

- `/workspace/materials/changsheng.mp4`: 长生 / Wang Zhaojun; container duration 951.515215 seconds, H.264 video at 854 × 480, 30 fps, 28,545 frames over 951.500000 seconds; AAC audio at 44,100 Hz, two channels.
- `/workspace/materials/xiangyu.mp4`: 向鱼 / Mai Shiranui; container duration 952.506009 seconds, H.264 video at 854 × 480, 30 fps, 28,575 frames over 952.500000 seconds; AAC audio at 44,100 Hz, two channels.
- `/workspace/materials/commentary.m4a`: 951.515208 seconds of Chinese official-broadcast commentary, AAC at 48,000 Hz, two channels.
- `/workspace/materials/format.md`: player IDs and the delivery JSON contract.

Use each file's original presentation timestamps for playback timing. All tracks cover the supplied match through the crystal destruction; their starts are not pre-aligned.

## Task Objectives

1. Align both views and the commentary to the playback clock of `changsheng.mp4`. Keep the two views synchronized from the opening through crystal destruction and label each team, player and hero.
2. Estimate the total damage that Changsheng (Wang Zhaojun) and Xiangyu (Mai Shiranui) each received from opposing heroes by the end of the match. Exclude damage from minions, monsters and structures, and count only the selected player's damage taken during spectator switches. Healing itself is not incoming damage. Report both estimates from the supplied footage in `damage_taken.json`.
3. Use aligned broadcast commentary as the main soundtrack; mute individual-view audio to avoid echoes. Add Simplified Chinese key-commentary captions, preserving facts and negation without adding unsupported claims.
4. Highlight the relevant player windows while the commentary emphasizes their actions, mistakes or contributions. Multiple windows may be highlighted when speech and picture support them. Record the spoken facts, selected players, speech boundaries and visible action evidence in the structured commentary format. For each assessed commentary moment, highlighting the correct players is required for credit on its caption, action evidence and highlight timing. Commentary can refer to an earlier action. The supplied overlay helper turns this evidence into Simplified Chinese captions and visible highlight borders.

## Deliverables & Technical Specifications

Write three files under `/workspace/output/`: `dashboard-base.mp4`, `damage_taken.json` and `commentary.json`. The base video is at least 1920×1080. Show the two labeled views and keep the aligned commentary audible. Reserve space for captions and highlight borders. The evaluator overlays the submitted captions and highlights. Start the base at video time zero, use square pixels and even dimensions, and match the reference duration within 0.25 seconds.

The media container is MP4. Video and audio codecs must be supported by the supplied FFmpeg runtime and the complete file must decode without errors. Frame rate and audio sample rate must be positive, readable from the actual media metadata and consistent with the movie's presentation timestamps and the reference playback clock; no single export frame rate or audio sample rate is mandatory. H.264 video and AAC 48 kHz stereo are recommended compatible settings. Do not change the match playback speed to fit an export rate. Store both JSON files in UTF-8, using the field names and identifiers in `format.md`; displayed captions remain Simplified Chinese.

## Constraints & Integrity Rules

Use the supplied media and run permitted tools in the evaluation environment. Do not search for the original footage, original model, source annotations, reference answers or other submissions. Do not upload task media to external recognition services or ask external models or agents to interpret it. General software documentation and ordinary dependencies are allowed. Keep evaluator data outside the working environment.

## Execution & Submission

Read `/workspace/ENVIRONMENT.md` for the software, assigned device, available model weights and wall-clock budget. Inputs are read-only under `/workspace/materials/`; use `/workspace/work/` for temporary files and `/workspace/output/` for final delivery. Your first explicit final delivery concludes the evaluation.
