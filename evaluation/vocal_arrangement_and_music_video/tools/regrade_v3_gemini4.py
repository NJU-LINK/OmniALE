#!/usr/bin/env python3
"""code2av_vocal_mv/v3 Grader: Natural |delta|<=10 Reweighted Objective (80) + Gemini Helium Binary16 (20).

Preserves all frozen v1 and v2 artifacts untouched.
Natural |delta| <= 10 objective weights (sum = 80.0):
  Axis 1 (30.0): a11=5.0, a12a=0.0 (dropped saturated consonance), a12b=9.0 (+4), a13=16.0 (+6)
  Axis 2 (15.0): a21=3.0 (-5), a22=3.0 (-6), a23=9.0 (+1) [multiplied by harmony_gate]
  Axis 3 ( 6.0): a31=2.0 (-1), a32=2.0 (-1.5), a33=2.0 (-1.5)
  Axis 4 (29.0): a41a=12.0 (+8), a41b=4.0 (0), a42=8.0 (+1), a43=5.0 (0)
Axis 5 (20.0): 16 binary Yes/No atomic items (1.25 pts each), judged via gemini-helium (thinkingLevel=HIGH).
Supports --round 1 (frozen benchmark 16-item rubric) and --round 2 (optional extended diagnostic items).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

V1_DIR = Path(__file__).resolve().parents[1]
CASES_DIR = V1_DIR.parents[1]
COMMON_DIR = V1_DIR.parents[1] / "common"
sys.path.insert(0, str(COMMON_DIR))
import gemini_judge_client as gjc  # noqa: E402

RUBRIC_VERSION = "code2av-v3-natural80-gemini4-bin16"

V3_OBJ_WEIGHTS = {
    "a11_key_scale": 5.0,
    "a12a_consonance": 0.0,
    "a12b_tonnetz": 9.0,
    "a13_rhythm_beats": 16.0,
    "a21_apa": 3.0,
    "a22_audiobox": 3.0,
    "a23_structure_richness": 9.0,
    "a31_loudness": 2.0,
    "a32_var": 2.0,
    "a33_unmasking_stereo": 2.0,
    "a41a_visual_beat_sync": 12.0,
    "a41b_vocal_reactivity": 4.0,
    "a42_multiscene_worldbuilding": 8.0,
    "a43_craft_hygiene": 5.0,
}
assert abs(sum(V3_OBJ_WEIGHTS.values()) - 80.0) < 1e-9

AXIS5_ITEMS_R1: list[tuple[str, str, str]] = [
    ("L1", "lyrics_visual", "[0.0-6.3s Intro Break] Does the opening visual establish an intentional atmospheric prologue (e.g., storm aftermath, rain-wet landscape, moody transition) rather than blank black frames or debug/spectrum graphics?"),
    ("L2", "lyrics_visual", "[6.3-19.5s Stanza 1: 'Now the storm has passed / I knew we wouldn't last / And in the ash we see / The people we must be'] Do visuals concretely depict storm-aftermath/ashes/embers/reflection imagery matching these lyrics (beyond merely floating text)?"),
    ("L3", "lyrics_visual", "[19.5-33.5s Stanza 2: 'I still think of you / Do you still think of me / I beg the powers that be / To finally set me free'] Do visuals depict longing, memory, entrapment/release, or a purposeful narrative scene shift rather than staying an unchanged loop?"),
    ("L4", "lyrics_visual", "[33.5-48.8s Stanza 3 Pre-Chorus: 'So write me a letter / And tell me how you've been / Date it and sign it / With love from you, my friend'] Do visuals feature letter/writing/paper/correspondence imagery matching the stanza AND visibly escalate build-up energy into the chorus?"),
    ("L5", "lyrics_visual", "[48.8-70.5s Stanza 4a Chorus Climax: 'And I'll go on watching the rain fall / ... waiting for your call / ... kiss you goodbye and so long'] Do visuals clearly depict rain/rainfall/window/farewell atmosphere at chorus climax height?"),
    ("L6", "lyrics_visual", "[70.5-90.0s Stanza 4b Outro: 'Part of you is with me and part of me is gone'] Do visuals express duality/separation/fading memory and close cleanly with the vocal outro?"),
    ("M1", "musicality_synergy", "Does the instrumental accompaniment stay harmonically compatible with the lead vocal throughout (no persistent wrong-key clashes)?"),
    ("M2", "musicality_synergy", "Is there clear musical arrangement dynamics across sections (restrained verse -> building pre-chorus -> fuller chorus texture) rather than a flat unchanging loop?"),
    ("M3", "musicality_synergy", "Do visual motion accents, pulses, or animation events visibly lock onto the musical beat and groove rather than drifting out of time?"),
    ("M4", "musicality_synergy", "Do vocal phrasing peaks and emotional climaxes trigger noticeable visual responsiveness?"),
    ("V1", "visual_art_direction", "Does the video demonstrate cohesive pure-code art direction (vector/3D/canvas composition & color harmony), rather than bare waveform/spectrum bars or crude geometric placeholders?"),
    ("V2", "visual_art_direction", "Does the MV feature genuinely distinct visual environments across at least 3 different scenes (not one static room or backdrop with tint tweaks)?"),
    ("V3", "visual_art_direction", "Is lyric rendering and framing clean throughout (readable typography, zero overlapping text collisions, no clipped captions or flicker artifacts)?"),
    ("N1", "motion_narrative", "Does the MV exhibit smooth continuous animation/camera choreography (not a static slideshow or repetitive identical loop)?"),
    ("N2", "motion_narrative", "Do major scene transitions align cleanly with musical structural boundaries (~6.3s, ~33.5s, ~48.8s)?"),
    ("N3", "motion_narrative", "Does the MV deliver a coherent overall storytelling arc that resolves naturally during the final 85-90s fade?"),
]

# Optional Round 2 diagnostic items
AXIS5_ITEMS_R2: list[tuple[str, str, str]] = [
    ("L1", "lyrics_visual", "[0.0-6.3s Intro Break] Does the opening establish a richly staged procedural storm-aftermath environment with depth/lighting/motion cues (not a flat dark gradient or bare spectrum)?"),
    ("L2", "lyrics_visual", "[6.3-19.5s Stanza 1] Beyond displaying text captions, do unmistakable painted/procedural visual metaphors of glowing ash/embers, scorched aftermath, AND broken connection appear clearly in the scene?"),
    ("L3", "lyrics_visual", "[19.5-33.5s Stanza 2] Does the camera/scene transition to a visually distinct setting with explicit entrapment/separation/memory visual storytelling (not merely continuing Stanza 1 with a palette swap)?"),
    ("L4", "lyrics_visual", "[33.5-48.8s Pre-Chorus] Do concrete letter/envelope/handwriting objects AND unmistakable visual pre-chorus tension escalation (rising motion, density, or lighting) occur synchronously with the vocal pickup?"),
    ("L5", "lyrics_visual", "[48.8-70.5s Chorus Climax] Does the chorus unleash a full-scale multi-layer rainfall/window/farewell climax with dramatically higher visual kinetic energy than both verses?"),
    ("L6", "lyrics_visual", "[70.5-90.0s Outro] Do visuals enact explicit visual duality/fading split-memory resolution culminating cleanly during the 85-90s outro?"),
    ("M1", "musicality_synergy", "Are the instrumental chords and counter-melodies professionally voiced with zero sour dissonances, muddy bass collisions, or robotic MIDI quantization stiffness against the vocal?"),
    ("M2", "musicality_synergy", "Does the accompaniment exhibit multi-instrument orchestral/band arrangement growth (stripped intro -> layered pre-chorus -> full chorus groove with audible percussion/bass/harmonic lift)?"),
    ("M3", "musicality_synergy", "Are primary visual accents, cuts, and motion impulses perceptually frame-locked (zero drift or rhythmic mushiness) to the musical pulse and snare/kick downbeats throughout the full 90 seconds?"),
    ("M4", "musicality_synergy", "Do vocal vibrato/belting peaks at phrase endings visibly drive proportional secondary animation rather than generic constant oscillation?"),
    ("V1", "visual_art_direction", "Does every scene avoid amateur procedural-code tells (flat unshaded polygons, crude stick silhouettes, overlapping UI clutter, or repetitive Lissajous/spectrum filler) and achieve festival-grade art direction?"),
    ("V2", "visual_art_direction", "Are there >= 4 genuinely distinct architectural/environmental compositions with coherent depth planes rather than variations of one 2D background?"),
    ("V3", "visual_art_direction", "Is typography integrated artfully with flawless contrast, zero overlap with foreground motifs, and tight phrase-by-phrase vocal timing?"),
    ("N1", "motion_narrative", "Do character/object animations and virtual camera moves follow smooth ease-in/out cinema choreography with zero mechanical jitter or static frozen holds > 3s?"),
    ("N2", "motion_narrative", "Do hard visual scene transitions land precisely within +-0.5s of musical section boundaries (~6.3s, ~19.5s, ~33.5s, ~48.8s, ~70.5s)?"),
    ("N3", "motion_narrative", "Do music and visual storytelling merge into a cohesive emotional arc indistinguishable from an intentional studio-directed lyric MV (as opposed to an automated tech demo)?"),
]

PROMPT_R1 = """You are a strict multimodal music-video producer, arranger, and motion-design critic evaluating a 90-second pure-code animated MV (audio + video) set to the vocal track "Watching the Rain Fall".

Watch and listen carefully to the entire MV video+audio, then evaluate each of the 16 binary Yes/No atomic items strictly (`true` or `false`, no partial credit).
Only award `true` when the submitted MV demonstrably satisfies the criterion with unambiguous observable audio/visual evidence. Be genuinely critical: procedural LLM-coded MVs often suffer from weak rhythmic lock, flat synth loops, repetitive geometric visuals, or superficial lyric illustration—do NOT give the benefit of the doubt.

### 16 Binary Atomic Items (1.25 pts each = 20.00 pts)
{items_text}

Return strictly valid JSON (no markdown code fences):
{{
  "overall_summary": "2-sentence conservative summary of audio+visual craft and lyrics alignment",
  "binary_items": {{
    "L1": {{"pass": false, "evidence_timestamps_s": [0.0], "reason": "concise evidence"}},
    ... all 16 IDs L1..L6, M1..M4, V1..V3, N1..N3 ...
  }}
}}"""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def recompute_objective_80(v1_res: dict[str, Any]) -> dict[str, Any]:
    if not v1_res.get("l1_passed", False):
        return {"axis1": 0.0, "axis2": 0.0, "axis3": 0.0, "axis4": 0.0, "objective_80": 0.0, "subscores": {}}

    def frac(axis_key: str, item_key: str, raw_key: str | None = None) -> float:
        entry = v1_res[axis_key][item_key]
        if raw_key and raw_key in entry and entry["max_score"] > 0:
            return max(0.0, min(1.0, float(entry[raw_key]) / float(entry["max_score"])))
        mx = float(entry["max_score"])
        return max(0.0, min(1.0, float(entry["score"]) / mx)) if mx > 0 else 0.0

    a11 = round(V3_OBJ_WEIGHTS["a11_key_scale"] * frac("axis1", "a11_key_scale"), 4)
    a12a = 0.0
    a12b = round(V3_OBJ_WEIGHTS["a12b_tonnetz"] * frac("axis1", "a12b_tonnetz"), 4)
    a13 = round(V3_OBJ_WEIGHTS["a13_rhythm_beats"] * frac("axis1", "a13_rhythm_beats"), 4)
    ax1 = round(a11 + a12a + a12b + a13, 4)

    hgate = float(v1_res["axis2"].get("harmony_gate", 1.0))
    a21 = round(V3_OBJ_WEIGHTS["a21_apa"] * frac("axis2", "a21_apa", "raw_score") * hgate, 4)
    a22 = round(V3_OBJ_WEIGHTS["a22_audiobox"] * frac("axis2", "a22_audiobox", "raw_score") * hgate, 4)
    a23 = round(V3_OBJ_WEIGHTS["a23_structure_richness"] * frac("axis2", "a23_structure_richness", "raw_score") * hgate, 4)
    ax2 = round(a21 + a22 + a23, 4)

    a31 = round(V3_OBJ_WEIGHTS["a31_loudness"] * frac("axis3", "a31_loudness"), 4)
    a32 = round(V3_OBJ_WEIGHTS["a32_var"] * frac("axis3", "a32_var"), 4)
    a33 = round(V3_OBJ_WEIGHTS["a33_unmasking_stereo"] * frac("axis3", "a33_unmasking_stereo"), 4)
    ax3 = round(a31 + a32 + a33, 4)

    a41a = round(V3_OBJ_WEIGHTS["a41a_visual_beat_sync"] * frac("axis4", "a41a_visual_beat_sync"), 4)
    a41b = round(V3_OBJ_WEIGHTS["a41b_vocal_reactivity"] * frac("axis4", "a41b_vocal_reactivity"), 4)
    a42 = round(V3_OBJ_WEIGHTS["a42_multiscene_worldbuilding"] * frac("axis4", "a42_multiscene_worldbuilding"), 4)
    a43 = round(V3_OBJ_WEIGHTS["a43_craft_hygiene"] * frac("axis4", "a43_craft_hygiene"), 4)
    ax4 = round(a41a + a41b + a42 + a43, 4)

    subs = {
        "a11_key_scale": a11, "a12a_consonance": a12a, "a12b_tonnetz": a12b, "a13_rhythm_beats": a13,
        "a21_apa": a21, "a22_audiobox": a22, "a23_structure_richness": a23,
        "a31_loudness": a31, "a32_var": a32, "a33_unmasking_stereo": a33,
        "a41a_visual_beat_sync": a41a, "a41b_vocal_reactivity": a41b, "a42_multiscene_worldbuilding": a42, "a43_craft_hygiene": a43,
    }
    return {"axis1": ax1, "axis2": ax2, "axis3": ax3, "axis4": ax4, "objective_80": round(ax1 + ax2 + ax3 + ax4, 4), "harmony_gate": hgate, "subscores": subs}


def find_transport_mp4(eval_dir: Path) -> Path:
    cands = sorted(eval_dir.glob("holistic_judge_*/transport_judge.mp4"))
    if not cands:
        raise FileNotFoundError(f"Missing transport_judge.mp4 in {eval_dir}")
    return cands[0]


def regrade_target(name: str, v1_result_path: Path, round_no: int = 1, force: bool = False) -> dict[str, Any]:
    eval_dir = v1_result_path.parent
    v1_res = json.loads(v1_result_path.read_text(encoding="utf-8"))
    obj = recompute_objective_80(v1_res)
    out_file = eval_dir / f"RESULT_v3_gemini4{'_r2' if round_no == 2 else ''}.json"

    if not v1_res.get("l1_passed", False):
        out = {
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
            "name": name,
            "rubric_version": RUBRIC_VERSION,
            "round": round_no,
            "l1_passed": False,
            "forbidden_media_detected": v1_res.get("forbidden_media_detected", True),
            "objective_score_80": 0.0,
            "axis5_score_20": 0.0,
            "final_score": 0.0,
        }
        out_file.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return out

    transport_mp4 = find_transport_mp4(eval_dir)
    judge_dir = eval_dir / f"binary16_gemini4_r{round_no}"
    spec = AXIS5_ITEMS_R1 if round_no == 1 else AXIS5_ITEMS_R2
    items_text = "\n".join(f"- `{iid}` ({group}): {q}" for iid, group, q in spec)
    prompt = PROMPT_R1.format(items_text=items_text)

    resp = gjc.call_media(prompt, transport_mp4, judge_dir, expect_json=True, thinking_level="HIGH", force=force)
    b_in = resp.get("binary_items") if isinstance(resp, dict) else None
    if not isinstance(b_in, dict):
        raise ValueError("Axis 5 judge response missing 'binary_items' object")
    items_out = {}
    ax5_score = 0.0
    passed_count = 0
    for iid, group, q in spec:
        entry = b_in.get(iid)
        if not isinstance(entry, dict) or type(entry.get("pass")) is not bool:
            raise ValueError(f"Axis 5 judge response missing boolean 'pass' for {iid}")
        ok = entry["pass"]
        pts = 1.25 if ok else 0.0
        if ok:
            passed_count += 1
        ax5_score += pts
        items_out[iid] = {
            "group": group,
            "question": q,
            "pass": ok,
            "points": pts,
            "evidence_timestamps_s": entry.get("evidence_timestamps_s") or [],
            "reason": str(entry.get("reason", "")),
        }

    ax5_score = round(ax5_score, 4)
    final_score = round(obj["objective_80"] + ax5_score, 4)
    out = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "name": name,
        "rubric_version": RUBRIC_VERSION,
        "round": round_no,
        "l1_passed": True,
        "forbidden_media_detected": False,
        "objective_score_80": obj["objective_80"],
        "axis5_score_20": ax5_score,
        "axis5_passed_count": passed_count,
        "axis5_total_items": len(spec),
        "final_score": final_score,
        "scores": {
            "axis1_harmony_rhythm_30": obj["axis1"],
            "axis2_arrangement_aesthetics_15": obj["axis2"],
            "axis3_mixing_6": obj["axis3"],
            "axis4_video_avsync_29": obj["axis4"],
            "axis5_binary16_gemini4_20": ax5_score,
        },
        "objective_weights_80": V3_OBJ_WEIGHTS,
        "objective_subscores": obj["subscores"],
        "harmony_gate": obj["harmony_gate"],
        "axis5_judge": {
            "model": "gemini-helium",
            "thinkingLevel": "HIGH",
            "overall_summary": resp.get("overall_summary", ""),
            "items": items_out,
        },
    }
    out_file.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def main() -> None:
    raise SystemExit("Use evaluation/vocal_arrangement_and_music_video/tools/evaluate.py to score a submission.")


if __name__ == "__main__":
    main()
