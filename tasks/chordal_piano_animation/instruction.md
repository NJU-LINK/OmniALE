# Piano Contact II

## Role & Background

Create a piano tutorial for an intermediate player. Transcribe the supplied recording independently, then build an editable 3D performance and synthesize matching piano audio.

## Input Materials

- `/workspace/materials/audio/reference.wav`: 16.440612 s of stereo piano, 44100 Hz PCM. The complete file defines the original-speed segment and its time zero.
- `/workspace/materials/assets/hands.blend`: the pair of rigged hands and forearms.
- `/workspace/materials/assets/keybed.blend`: the 88-key keyboard. Key object names correspond to MIDI key identities.

## Task Objectives

1. Transcribe the pitches and rhythms by listening to the supplied audio. Produce a readable, interpretable score and a matching MIDI performance that preserves the original timing. Use Blender and a second professional production application. MuseScore is provided. Python or FFmpeg alone does not count as the second application. Preserve musically faithful note holds and expressive dynamics (relative loudness) in performance.mid rather than collapsing sustained notes into uniform staccato taps or flat velocities.
2. Animate both hands pressing, holding and releasing the correct keys and moving between hand positions. Keep the supplied visible hand and key meshes, topology, vertex order, object names and key identities. You may add controls, rebind and use control-cage-preserving subdivision. Moderate static uniform hand scaling consistent with realistic adult hand-to-key proportions and static rigid whole-keyboard placement are allowed. Keys must rotate realistically about their original pivots without excessive depth or lateral drift. Maintain natural arched finger posture, neutral wrist alignment, independent finger articulation, and stable fingertip contact during holds; avoid finger-to-finger, hand-to-hand, or piano-body interpenetration. Do not stretch fingers, teleport, change key spacing, hide the supplied meshes or use substitutes.
3. Clearly show one continuous original-speed performance. Label any optional preparation or slow demonstration and place it outside that segment. Choose the fingering, lighting, framing and camera angles so an intermediate learner can clearly see both hands, finger curvature and articulation, and physical key depression throughout the performance.
4. Re-synthesize piano audio from the submitted performance. Preserve standard pitch mapping and synchronize it to the visible key and finger events.

## Deliverables & Technical Specifications

Write these files under `/workspace/output/`:

- `tutorial.mp4`: H.264 video, AAC audio, at least 1280×720 and 30 fps. Show the full original-speed segment. Total project and film duration may not exceed 180 seconds.
- `scene.blend`: the editable animation, cameras and audio timeline. Bake controls needed for script-disabled reopen and independent re-render. Include graphics or overlays needed to recreate the original-speed segment.
- `score.mscz` **or** `score.mscx`: native score that opens, exports and plays back in MuseScore. Also submit `score.musicxml`, `score.pdf`, and `performance.mid`.
- `soundtrack.wav`: re-synthesized piano matching the MIDI. Use the native MuseScore export or the FluidSynth route below. Document any timing differences between default notation playback and the performed MIDI. Include the editable production files needed to reproduce the result.
- `delivery.json`: UTF-8 object with `schema_version` (integer `1`), `duration_seconds` (full reference length), `video_lead_in_seconds`, `scene_lead_in_seconds`, `soundtrack_lead_in_seconds` (nonnegative seconds), `synthesis` (object) and `software` (array of `{ "name": "…", "purpose": "…" }`). Each lead-in is measured from that artifact’s own start to time zero of the original-speed segment, including any silence in the input before the first note. `performance.mid` uses that same zero. For native playback use `synthesis.engine = "musescore"`. For FluidSynth use `synthesis.engine = "fluidsynth"`, `soundfont = "fluid"` or `"musescore"`, and numeric `gain` in `(0, 2]`. Render at 44100 Hz without the built-in chorus or reverb. The provided banks are `/usr/share/sounds/sf2/FluidR3_GM.sf2` and `/usr/share/sounds/sf3/MuseScore_General.sf3`. Overall gain and lossless WAV conversion are allowed.

Pack dependencies or include them using relative paths. Move the entire delivery to a clean directory and confirm that native projects reopen and reproduce the original-speed section.

Scoring uses the full duration of the supplied recording even if descriptive metadata are incomplete. All three lead-ins and a valid synthesis route are needed for animation credit. Independent MIDI, native notation and PDF evidence can still be assessed separately. Reuse of the reference recording as the soundtrack invalidates the entire submission.

## Constraints & Integrity Rules

Use standard piano MIDI pitches without bending, microtuning or remapping. Do not use any version of the supplied recording as the soundtrack. You may use local transcription models, general-purpose software documentation, tools and soundfonts. Do not identify or search for the source composition, original score, MIDI, recording, video, tutorial or existing solution. Do not upload the audio or its derivatives to external services or use remote models to transcribe, inspect or solve the task.

## Execution & Submission

Use `/workspace/work/` for intermediate files and consult `/workspace/ENVIRONMENT.md` for the available software, hardware, local models and desktop. Your first explicit final delivery concludes the evaluation.
