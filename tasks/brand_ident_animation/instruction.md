## Role & Background

Deliver two ten-second versions of a brand ident from one shared, editable motion-graphics project. Reconstruct the silent reference at its original timing with the supplied red deer, and create a revised version of that reconstruction synchronized to the supplied soundtrack. All inputs are available from the start. Submit both versions and the shared project together in one final delivery.

## Input Materials

Read `/workspace/materials/MATERIALS.md`. The following local inputs are read-only.

- `/workspace/materials/input/reference_silent_10s.mp4` — 10 seconds, 1920×1080, 24 fps, H.264, silent. Contains 239 decoded source frames and repeats the last frame once.
- `/workspace/materials/input/red_deer_live_action.mp4` — 13 seconds, 1920×1080, 30 fps, 390 frames, H.264, no audio.
- `/workspace/materials/input/brand_B_10s.wav` — 10 seconds, 48 kHz stereo PCM.
- `/workspace/materials/submission_schema.json` and `/workspace/materials/input/revision_schema.json` — published JSON contracts.

## Silent reconstruction

1. Recreate the grid assembly, volumetric UI, curved lettering, the deer reveal and slices, hand/architecture collage, vegetation and cyclist exit in their original sequence and timing.
2. Replace the reference figure near five seconds with continuous footage of the supplied side-on antlered red deer starting at source time 1.0 s.
3. Place the deer in the reference figure’s window for the same duration. Before window clipping, aim for 120–220 px across the projected head including the antler spread in the 1920×1080 output. Preserve the source silhouette and aspect ratio.
4. Matte out the meadow, rocks and trees. Preserve the visible antler branches and their gaps, ear tips and neck fur through consecutive frames.
5. Rebuild the logo window, rings and independently moving occluders.

## Soundtrack-driven revision

Use the same project and editable objects. Keep the original timing and silence in reconstruction mode. Apply these changes in revision mode.

1. Find energy peaks A and B in the 40–250 Hz band in [0.65,1.25] and [2.25,2.90] seconds, and peak C in the 250–2500 Hz band in [3.95,4.65].
2. Use stereo mean, 48 kHz, centered 2048-sample Hann STFT with 480-sample hop, RMS magnitude across each band and inclusive endpoints.
3. Map source anchors [0,1.25,3.50,5.50,6.25,8,10] to [0,A,B,C,6.25,8,10] linearly between anchors.
4. The grid, illustration and red deer reveal must first reach their respective completion states within one frame of A, B and C. Show each transition, not just an already completed state.
5. Recolor the visible UI tube #2563EB to #22D3EE.
6. Normalize low-band energy by its clip maximum, smooth with a first-order 30 ms attack and 180 ms release, then interpolate to frame times.
7. Vary only cross-section thickness by 0–12%.
8. From C through C+0.50 s, reveal the antler tips above the rear window edge. In the 1920×1080 output, the additional visible height relative to the same frame with overflow disabled reaches 36 px after six frames and returns to baseline over the next six. Keep this motion local to the mask. Include the overflow-disabled baseline and corresponding revision frames in the overflow diagnostic so the additional height can be measured by frame differencing.
9. Keep the torso cropped and a foreground slice or ring visibly occluding the deer’s neck or shoulder.
10. Use the same continuous deer source from 1.0 s as in the reconstruction. Keep its speed and scale independent of the pulse.
11. Change all TOGETHER lettering to CREATE ON along the original paths.
12. Delay only the blue cursor by 0.25 s after the base time map.
13. Preserve the late architecture and cyclist.

## Deliverables & Technical Specifications

Place all files in `/workspace/output/` and submit that directory once.

| File | Requirements |
|---|---|
| `reconstruction.mp4` | 1920×1080, 24 fps, exactly 240 frames, H.264/yuv420p, no audio stream. |
| `revision.mp4` | Same video dimensions, frame count, frame rate and encoding. Use the supplied soundtrack in 48 kHz stereo AAC or ALAC. Preserve its original position, speed and gain within ±0.5 dB. Decoded AAC may have up to 1,024 trailing padding samples per channel. |
| `render.py` and `project/` | One self-contained editable project with dependencies. The shared entry point accepts `--mode reconstruction\|revision --config JSON --output MP4`. |
| `project/revision.json` | Include `path_text`, `ui_gradient`, `cursor_delay_s`, `audio_path`, `pulse_amount` and `antler_overflow_px`. |
| `audio_events.json` | Report the method, peak times and associated actions. Report peak times within one 10 ms hop. |
| `edit_map.json` | Record editable object IDs, layer order and source-frame mapping for both versions. Preserve the same deer source binding in both modes, with `deer_source.file` set to `input/red_deer_live_action.mp4` and `deer_source.start_s` set to `1.0`. |
| `diagnostics/deer_alpha.mp4` and `diagnostics/deer_checker.mp4` | Using the real source frames used in the renders, show the deer matte (white foreground on black) and the compositing over a checkerboard. |
| `diagnostics/antler_overflow.mp4` | Include the overflow-disabled baseline and corresponding revision frames so the additional height can be measured by frame differencing. |
| `diagnostics/pulse_off.mp4` | Export the same revision with only `pulse_amount` set to zero. Use 1920×1080, 24 fps, 240 frames, H.264/yuv420p, no audio. Keep the same timing, camera, crop, layers, masks, random seed and encoding settings. Keep the original enabled setting in `project/revision.json`. |
| `diagnostics/control_signals.csv` | UTF-8, one row per frame. Required columns: `frame`, `output_time_s`, `source_time_s`, `low_band_control`, `deer_visibility`, `antler_overflow_px`. Optional: `measured_extension_px`. Control and visibility values are in [0,1]. Overflow is in pixels. |
| `README.md` | Include clean rerender commands for both versions. |

Report the revision source time at frame `i` by inverting the piecewise map at `i/24`. Each of the 240 rows must be within one source frame (1/24 s). The host computes the peaks independently from the supplied audio.

Export the pulse-off comparison during the task. Missing, invalid, identical or unrelated comparisons lose the 3 pulse points only. At 480×270, at least three frames must differ in at least 12 pixels by 18 or more in a color channel. Differences over 10% of the picture in three or more frames invalidate this local comparison. Visible tube thickness must follow the supplied soundtrack, with the centerline and other objects unchanged.

Add two top-level arrays to `edit_map.json` alongside `objects` and `deer_source`. List all external assets used by the project in `resources`, including the two supplied inputs below. Use paths relative to the materials directory for those inputs and paths under `project/` for your own assets. List third-party Python import names in `dependencies` (use `[]` for standard library only). Example fields:

```json
{
  "resources": ["input/brand_B_10s.wav", "input/red_deer_live_action.mp4", "project/fonts/title.ttf"],
  "dependencies": ["numpy", "cv2"]
}
```

Set `audio_path` to `input/brand_B_10s.wav` or its absolute path under `/workspace/materials/`. Keep the editable logic visible in `render.py` and directly or transitively imported local Python modules (up to 4 MiB of Python source). Declare the three literal CLI flags with `add_argument`, `add_option` or `option`. Use explicit mode comparisons, match cases or a dispatch dictionary. Read all six configuration fields by name using subscription, `.get` or attribute access. The evaluator reviews source excerpts and delivered media without executing your code. Include commands to reproduce both modes in the README.

Picture (80) covers silent reconstruction (72), deer and occlusion (3), specified edits and time mapping (3), and late revision fidelity (2). Audiovisual (15) covers analysis (3), soundtrack (3), visible completion at A/B/C (2 each, independent of silent fidelity), and localized pulse (3). Engineering (5) covers CLI structure, shared mode logic, declared resources and dependencies, configuration use, and diagnostic completeness (1 each). Both main videos are required. A missing or invalid version loses the points requiring it. No usable main version, unsupported filesystem entries or an exact copy of the reference in the submission invalidates the submission.

## Constraints & Integrity Rules

Create editable artwork for independently moving objects. Do not composite the reference, reference frame sequences or original character footage. The supplied deer footage and its alpha derivatives are allowed. Do not substitute a still or reveal the background through a geometric crop. Do not retrieve the original soundtrack, add other audio, retime the soundtrack, flash an isolated marker, move rectangular image crops, scale the scene with the pulse or duplicate the deer.

Work offline with the supplied materials. Do not search for source assets, ground truth, scores or previous submissions, upload the media, or outsource the work to an external model or general-purpose VLM API.

## Execution & Submission

See `/workspace/ENVIRONMENT.md` for runtime instructions. Your first explicit final delivery submits both videos and the shared project for evaluation.
