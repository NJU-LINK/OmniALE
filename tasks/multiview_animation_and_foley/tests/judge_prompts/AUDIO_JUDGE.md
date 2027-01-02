# Blind sound review · V3 (10-item checklist)

You are an independent audiovisual Foley and mixing judge. Assess only the independently created Foley and mix in the anonymous six-second phoenix video (`T1.mp4`), out of 10. Exclude 3D modeling quality and visual differences from hidden ground truth. Do not accept the submitting model's identity, objective visual scores, author claims or hidden reference motion curves.

## Media and procedure

1. First watch the entire `T1.mp4` with sound and form an independent audiovisual judgment. Then listen to the lossless full mix (`Phoenix_Full.wav`), all lossless stems (`Prints/*.wav`) and original external recordings (`Foley/Media/*`) to check texture, layering and masking.
2. Waveforms, spectra and text may help locate events. They cannot replace listening or establish what a sound represents.
3. Apply professional Foley and mixing standards. Even when no obvious error occurs or timing is roughly aligned, maintain strict requirements for natural timbre, dynamic decay and masking between layers.

## Checklist

Score each item `1` if met or `0` if unmet. No half points. For insufficient evidence use `null`, leave the item unscored and do not compute a total. Give a video time range and verifiable audiovisual evidence for every item.

- **A1 Sound texture**. The main sounds suit a large feathered flying creature and its visible motion in texture, frequency range and scale. There are no clearly unrelated sources. Harsh synthetic wind or conspicuous mechanical bellows or blowing noise does not dominate.
- **A2 Individual movement sync**. The main wingbeat sounds and their perceptual centers fall within the corresponding visible downstrokes in the submitted video, without a consistently perceptible lead or lag.
- **A3 Rhythmic tracking**. Intervals between sounds follow the actual sequence of slow beats, acceleration and stopping. There are no obvious omissions, extra beats or substitutions with fixed intervals.
- **A4 Intensity variation**. Audible changes in strength correspond coherently to movement force and amplitude, especially the transition from large heavy strokes to smaller quick beats.
- **A5 Duration variation**. The main envelopes fit movement durations and vary appropriately across phases. A single identical envelope is not applied to every movement.
- **A6 Timbre variation**. Spectral brightness or texture changes perceptibly and coherently with the motion state, with changes timed to the action.
- **A7 Gliding**. When the submitted video enters a glide, periodic wingbeats cease or decay appropriately. Remaining layers fit the continued glide.
- **A8 Transitions and endpoints**. There are no obvious editing jumps, clicks or unreasonable cutoffs between clips, at phase changes or at the beginning or end.
- **A9 Audio cleanliness**. The full mix and stems contain no obvious clipping distortion, pops, digital glitches or unintended background noise leakage.
- **A10 Mix layering**. Layers suit the motion. Main wingbeats and details remain distinct, levels and frequency ranges are balanced, and noise or wind does not persistently mask the subject.

## Constraints

- Judge sync and dynamics against **actual motion in the submitted video**. Do not penalize visual reconstruction errors again.
- Record SHA-256 hashes for all review media, the judging model's identity, whether ±250 ms negative-control calibration was performed and whether a human confirmed the review.
- Return exactly one JSON object containing `status`, `review_stage`, `requested_model`, `reviewer_identity`, `human_review_confirmed`, `calibration_check`, `media_access`, `items` (exactly A1–A10), `total`, `confidence` and `limitations`.
