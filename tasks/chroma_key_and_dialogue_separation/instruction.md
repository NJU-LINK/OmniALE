## Role & Background

Make an editable Linux command-line handoff for two green-screen composites and a separately recorded three-speaker dialogue review.

## Input Materials

Read /workspace/materials/MATERIALS.md for exact input files and specifications. Use the numbered PNGs as the picture source, the two identity images to choose the foreground, and green.png for the background. Use dialogue_mix.wav as the only separation input. The three short speaker_A/B/C.wav clips identify the voices and cover different utterances. The silent route_guide.mp4 displays which separated voice is to be heard at each point on the 24-second review timeline.

## Task Objectives

1. In clip_1 retain the long-haired woman with glasses. In clip_2 retain the indicated adult and child. Remove the passing man and moving bar. Keep visible hair, glasses, hands, soft edges and gaps. Fill occluded areas with green until the target becomes visible.
2. Composite every source PNG in frame order over sRGB (0,255,0), blending in linear light with alpha as coverage. Keep action, framing and scale.
3. Separate voices A, B and C from the supplied mixture, including overlapping speech. Preserve the original sample timing and identity of each voice. Leave space where that voice is inactive. Do not reconstruct speech through transcription or synthesis.
4. Create an editable review timeline with all three isolated tracks using the specified route.json. Follow the changing visual SOLO cue cards in route_guide.mp4. At each frame hear only the selected speaker at the same source time, with silence when that voice is inactive. Include the cue picture in the review render. The routes, dialogue tracks and independent foreground layers must be available for an offline rebuild.

## Deliverables & Technical Specifications

Write to /workspace/output/.

- output_1.mp4 and output_2.mp4, silent H.264, 512×288 at constant 25 fps, exactly 100 frames each.
- voice_A.wav, voice_B.wav and voice_C.wav, mono PCM16 WAV at 48,000 Hz, exactly 1,152,000 samples each, beginning at source sample zero.
- dialogue_review.mp4, 512×288 at 25 fps for 600 frames, H.264 with mono 48 kHz AAC. Keep the visible guide and the correctly routed source audio.
- foreground_1/ and foreground_2/, each with exactly 0000.png through 0099.png. Use straight (unassociated) RGBA PNG with 8-bit or 16-bit channels at 512x288. The alpha channel is editable coverage, and RGB may include local edge decontamination.
- route.json, an object with a cues array. Each cue has integer first_frame (inclusive), integer end_frame (exclusive), and role (A, B or C). Cover frames [0,600) exactly, using contiguous intervals corresponding to the visible SOLO cards.
- README.md with method, libraries, color and alpha conventions, routing and limitations.

The supplied renderer rebuilds all three MP4s offline from the RGBA PNGs, green input plate, isolated WAVs, cue picture and route.json. Use it from any working directory:
python3 /workspace/materials/rebuild.py --input /workspace/materials/input --submission /workspace/output --output /workspace/output
The evaluator invokes the supplied renderer independently on your submitted layers and routing. The submitted output_1.mp4 and output_2.mp4 must match the independent reconstruction within a mean absolute decoded RGB-channel error of 3 levels per frame on the 0–255 scale. Submit independent straight-alpha foregrounds suitable for compositing over a different background. At least 0.2% of pixels in each frame must have alpha at or below 5% of full opacity.

The review checks the visible cue cards against the guide (up to 4 gray levels of mean per-frame error on a 0–255 scale). For each cue, the decoded audio must reach at least 16 dB SNR against the matching submitted stem at the unchanged sample positions. Two frames on either side of each cue interval are excluded from the SNR check for AAC transitions.

## Constraints & Integrity Rules

Use the provided material and local tools. Work offline. Preserve the source timing, identities, framing and movement except for the requested transformations. Do not retrieve the upstream dataset, prior submissions or reference labels. Do not upload media or delegate the solution to an external model or service.

## Execution & Submission

See /workspace/ENVIRONMENT.md for runtime, installed tools and working directories. Your first explicit final delivery concludes the evaluation.
