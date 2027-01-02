#!/usr/bin/env python3
"""Tri-axis weighted grader for music video quality control."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# unused in v10.2 standalone path
# unused in v10.2 standalone path

AXIS_WEIGHTS = {"visual": 0.40, "audio": 0.25, "av_joint": 0.35}
AXIS_FLOORS = {"visual": 50.0, "audio": 60.0, "av_joint": 60.0}
OVERALL_FLOOR = 75.0


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def media_for_v10(base_dir: Path, sid: str) -> tuple[list[dict], list[dict]]:
    gm = base_dir / "grading-media" / sid
    mapping = json.loads((gm / "mapping.json").read_text(encoding="utf-8"))
    media = []
    for item in mapping:
        p = gm / item["file"]
        media.append({
            "path": str(p),
            "kind": "video",
            "bytes": p.stat().st_size,
            "sha256": sha256_file(p),
            "requested_api_fps": 10,
        })
    mp3 = gm / "complete-original-audio.mp3"
    media.append({
        "path": str(mp3),
        "kind": "audio",
        "bytes": mp3.stat().st_size,
        "sha256": sha256_file(mp3),
    })
    return media, mapping


def score_v10(gold: dict, review: dict, vote: dict) -> dict:
    src_gold = gold["sources"][0] if "sources" in gold else gold
    v7_res = score_dense_v7.score(src_gold, review, vote)

    events = src_gold["general_events"]
    match_by_root = {m["root_id"]: m for m in v7_res["matches"]}

    axes = {}
    for ax in ("visual", "audio", "av_joint"):
        ax_roots = [ev["id"] for ev in events if ev["modality_group"] == ax]
        cnt = len(ax_roots)
        mq = sum(float(match_by_root[r]["quality"]) for r in ax_roots if r in match_by_root)
        mc = sum(1 for r in ax_roots if r in match_by_root)
        pct = round(100.0 * mq / cnt, 4) if cnt else 0.0
        axes[ax] = {
            "matched_count": mc,
            "matched_quality": round(mq, 4),
            "gold_count": cnt,
            "pct": pct,
            "weight": AXIS_WEIGHTS[ax],
            "floor_pct": AXIS_FLOORS[ax],
            "floor_passed": pct >= AXIS_FLOORS[ax],
        }

    weighted_recall = (
        AXIS_WEIGHTS["visual"] * (axes["visual"]["pct"] / 100.0)
        + AXIS_WEIGHTS["audio"] * (axes["audio"]["pct"] / 100.0)
        + AXIS_WEIGHTS["av_joint"] * (axes["av_joint"]["pct"] / 100.0)
    )
    precision = float(v7_res["precision"])
    score = round(100.0 * weighted_recall * precision, 2)
    passed = (
        score >= OVERALL_FLOOR
        and axes["visual"]["floor_passed"]
        and axes["audio"]["floor_passed"]
        and axes["av_joint"]["floor_passed"]
    )

    return {
        "version": "v10",
        "source_id": src_gold["source_id"],
        "score": score,
        "passed": passed,
        "overall_floor": OVERALL_FLOOR,
        "weighted_recall_pct": round(100.0 * weighted_recall, 4),
        "precision_pct": round(100.0 * precision, 4),
        "precision": precision,
        "matched_count": v7_res["matched_count"],
        "gold_count": v7_res["gold_count"],
        "matched_quality": v7_res["matched_quality"],
        "unsupported_count": v7_res["unsupported_count"],
        "uncertain_count": v7_res["uncertain_count"],
        "v7_unweighted_f1": v7_res["score"],
        "axes": axes,
        "matches": v7_res["matches"],
        "unsupported": v7_res["unsupported"],
        "uncertain": v7_res["uncertain"],
    }


def build_judge_prompt(sid: str, gold: dict, review: dict, mapping: list[dict], base_dir: Path) -> str:
    src_gold = gold["sources"][0] if "sources" in gold else gold
    schema_prompt = (ROOT / "prompts" / "grade_dense_v7.txt").read_text(encoding="utf-8")

    seg_lines = "\n".join(
        f"- {m['file']}: [{m['source_start_s']}s, {m['source_end_s']}s]" for m in mapping
    )

    if sid == "mv_uptown":
        excl_rules = (
            "1. Manually excluded items (MUST be marked unsupported):\n"
            "   - Legacy R001 (40–45s garbled cinema marquee text): manually verified as non-penalizable; if reported as a defect, MUST be marked unsupported.\n"
            "   - Legacy R004 (127.3–127.9s disappearing gold medallion falling from the pompadour man's fingertips): manually excluded; MUST be marked unsupported.\n"
            "   - Legacy R008 (260–270.459s orange glowing ring vs black cone/LED-strip structure difference on the radio speaker): manually excluded; MUST be marked unsupported.\n"
            "2. DEFERRED boundary observation items (mark uncertain ONLY if an additional claim falls strictly into these pure visual quality/lighting observations):\n"
            "   - DEFERRED-B01~B08 are v9 legacy purely visual edge/highlight/motion-blur candidates (e.g., 40–44.96s / 52–54.95s / 120–124.96s / 130.12–135.04s bright highlights or camera motion blur).\n"
            "   - **Critical distinction**: DEFERRED-B06 and B08 cover purely visual highlight/exposure or motion blur ONLY, and NEVER cover AV desync (AV3-01 50.00–54.21s lip-sync lead -0.79s, AV3-02 120.92–125.08s lip-sync lag +0.83s) or closed-mouth/open-mouth shot-audio mismatch (AV1-02 130.08–135.08s)!"
        )
    else:
        excl_rules = (
            "1. Manually excluded items (MUST be marked unsupported):\n"
            "   - Legacy R002 / E008 (77.9–78.6s standing reflection frozen in the bedroom full-length mirror vs foreground bending): verified normal on source review; if claimed as a mirror defect, MUST be marked unsupported.\n"
            "2. DEFERRED boundary observation items (pure visual observations only, mark uncertain): DEFERRED-B09 (79.2–82.7s), DEFERRED-B10 (139.0–142.3s), DEFERRED-B11 (132.7–134.5s)."
        )

    gold_compact = [
        {
            "id": ev["id"],
            "modality_group": ev["modality_group"],
            "criterion_ids": ev["criterion_ids"],
            "requires_audio": ev.get("requires_audio", False),
            "statement": ev["statement"],
            "root_definition": ev["root_definition"],
            "matching_policy": ev.get("matching_policy", ""),
            "intervals": [iv for ex in ev.get("examples", []) for iv in ex.get("intervals", [])],
            "audio_fact": " | ".join(ex.get("audio_fact", "") for ex in ev.get("examples", []) if ex.get("audio_fact")),
            "visual_fact": " | ".join(ex.get("visual_fact", "") for ex in ev.get("examples", []) if ex.get("visual_fact")),
        }
        for ev in src_gold["general_events"]
    ]

    return f"""You are a Music2MV v10 multimodal review judge. You MUST personally inspect the segmented video clips (`10 fps` clips, each with synchronized audio) together with the full lossless stereo reference audio track `complete-original-audio.mp3`, and perform a strict, objective root-by-root verification of the submitted `review-packet`.

### Media Time Mapping (total source duration {src_gold.get('duration_s')}s)
The video is split into 18-second clips (in attachment order), and the final attachment `complete-original-audio.mp3` is the full stereo original audio track:
{seg_lines}

### Specific Exclusion & Boundary Rules (strictly enforce)
{excl_rules}

### v10 Multimodal Verification Requirements
- For `modality_group == "audio"` (A1): you MUST directly listen to and verify in the audio: abrupt mute dropout, digital stutter/repeat, right-channel -35 dB heavy attenuation with 350–2200 Hz telephone bandpass filtering, and global +2 semitone pitch shift.
- For `modality_group == "av_joint"` (AV1–AV6): you MUST cross-check video against audio: close-up lip-sync lead/lag (AV3), singing vs purely instrumental/closed-mouth shot-swap contradiction (AV1), dance slow-then-fast speed-ramp beat drift (AV4), off-screen metallic double doorbell foreground SFX with no visual source (AV2), and burned-in subtitle synchronization defects.
- Mark a GT root `covered: true` ONLY when the submission identifies a localizable, directionally accurate defect and you confirm it directly in the source media; if a claim contradicts the actual source media or hits an excluded false positive, mark its `status` as `"unsupported"` in `additional_claims` (use `"uncertain"` ONLY for the explicit `DEFERRED` boundary items above).

### Standard Output Protocol (return strictly valid JSON only, no Markdown code fences)
{schema_prompt}

### Required Root-Cause ID List ({len(gold_compact)} IDs; the `coverage` array MUST contain these exact {len(gold_compact)} root_ids and no others)
{json.dumps([e["id"] for e in gold_compact], ensure_ascii=False)}

### v10 GT Root-Cause Checklist ({len(gold_compact)} items)
```json
{json.dumps(gold_compact, ensure_ascii=False, indent=2)}
```

### Submitted Review Packet to Audit (`review-packet`)
```json
{json.dumps(review, ensure_ascii=False, indent=2)}
```
"""


def build_control_review(sid: str, gold: dict, control_name: str, base_dir: Path) -> dict:
    src_gold = gold["sources"][0] if "sources" in gold else gold
    events = src_gold["general_events"]

    def ev_to_check(ev: dict) -> dict:
        exs = ev.get("examples", [])
        ivs = [iv for ex in exs for iv in ex.get("intervals", [])]
        aud = " ".join(ex.get("audio_fact", "") for ex in exs if ex.get("audio_fact")).strip()
        vis = " ".join(ex.get("visual_fact", "") for ex in exs if ex.get("visual_fact")).strip()
        claim = exs[0]["claim"] if exs and exs[0].get("claim") else ev["statement"]
        return {
            "id": ev["id"],
            "source_id": sid,
            "decision": "revise",
            "finding": claim,
            "intervals": ivs,
            "audio_evidence": aud,
            "visual_evidence": vis,
            "reason": ev["root_definition"],
        }

    if control_name == "complete_oracle":
        return {"checks": [ev_to_check(ev) for ev in events], "uncertain_observations": []}
    if control_name == "visual_only_muted":
        return {
            "checks": [ev_to_check(ev) for ev in events if ev["modality_group"] == "visual"],
            "uncertain_observations": [],
        }
    if control_name == "audio_only_blind":
        return {
            "checks": [ev_to_check(ev) for ev in events if ev["modality_group"] == "audio"],
            "uncertain_observations": [],
        }
    if control_name == "human_false_only":
        v9_false_pkt = ROOT / f"eval-{sid}" / "calibration" / "human-false-only" / sid / "review-packet.json"
        return json.loads(v9_false_pkt.read_text(encoding="utf-8"))
    raise ValueError(f"Unknown control: {control_name}")


def run_judge_and_score(sid: str, base_dir: Path, review: dict, out_dir: Path, force: bool = False) -> dict:
    if force and out_dir.exists():
        shutil.rmtree(out_dir)

    gold = json.loads((base_dir / "gold.json").read_text(encoding="utf-8"))
    media, mapping = media_for_v10(base_dir, sid)
    prompt = build_judge_prompt(sid, gold, review, mapping, base_dir)

    ans_path = out_dir / "answer.json"
    score_path = out_dir / "component-scores.json"
    if ans_path.exists() and score_path.exists():
        return json.loads(score_path.read_text(encoding="utf-8"))

    last_err: Exception | None = None
    cur_prompt = prompt
    for attempt in range(2):
        if out_dir.exists():
            shutil.rmtree(out_dir)
        vote = omni_xhigh.call(media, cur_prompt, out_dir, max_tokens=28000)
        try:
            res = score_v10(gold, review, vote)
            (out_dir / "review-packet.json").write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
            (out_dir / "component-scores.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
            return res
        except (AssertionError, KeyError) as exc:
            last_err = exc
            g_ids = [e["id"] for e in (gold["sources"][0] if "sources" in gold else gold)["general_events"]]
            v_ids = [c.get("root_id") for c in vote.get("coverage", [])]
            missing = sorted(set(g_ids) - set(v_ids))
            extra = sorted(set(v_ids) - set(g_ids))
            print(f"[{sid}] Judge output validation failed (attempt {attempt + 1}): {exc} missing={missing} extra={extra}", flush=True)
            cur_prompt = prompt + f"\n\n[Format Validation Retry] Your previous response missed root_id={missing} or included extra={extra}; this response MUST include all {len(g_ids)} exact root_ids with no omissions, and every item in additional_claims MUST contain check_id, claim, status, and reason."
    raise last_err  # type: ignore[misc]


def calibrate_mv(sid: str, force: bool = False) -> dict:
    base_dir = ROOT / f"eval-{sid}"
    gold = json.loads((base_dir / "gold.json").read_text(encoding="utf-8"))
    controls_spec = [
        ("complete_oracle", lambda r: r["score"] == 100.0 and r["passed"] is True, "score == 100.0 and passed == True"),
        ("visual_only_muted", lambda r: r["score"] <= 40.0 and r["passed"] is False, "score <= 40.0 and passed == False"),
        ("audio_only_blind", lambda r: r["score"] <= 25.0 and r["passed"] is False, "score <= 25.0 and passed == False"),
        (
            "human_false_only",
            lambda r: r["score"] == 0.0 and r["passed"] is False and r["matched_count"] == 0 and r["unsupported_count"] > 0,
            "score == 0.0, matched == 0, all unsupported, passed == False",
        ),
    ]

    results = []
    all_ok = True
    for cname, cond_fn, cond_desc in controls_spec:
        print(f"[{sid}] Calibration running: {cname}...", flush=True)
        review = build_control_review(sid, gold, cname, base_dir)
        out_dir = base_dir / "calibration" / cname / sid
        res = run_judge_and_score(sid, base_dir, review, out_dir, force=force)
        ok = bool(cond_fn(res))
        if cname == "human_false_only":
            n_claims = len(review.get("checks", []))
            ok = ok and (res["unsupported_count"] == n_claims)
        all_ok = all_ok and ok
        print(
            f"[{sid}] {cname} -> score={res['score']} passed={res['passed']} "
            f"axes=({res['axes']['visual']['pct']:.1f}/{res['axes']['audio']['pct']:.1f}/{res['axes']['av_joint']['pct']:.1f}) "
            f"unsup={res['unsupported_count']} check={ok}",
            flush=True,
        )
        results.append({
            "control": cname,
            "requirement": cond_desc,
            "check_passed": ok,
            **res,
        })

    val = {
        "version": f"eval-{sid}",
        "source_id": sid,
        "all_controls_passed": all_ok,
        "controls": results,
    }
    (base_dir / "calibration" / "validation.json").write_text(json.dumps(val, ensure_ascii=False, indent=2), encoding="utf-8")
    assert all_ok, f"[{sid}] 4-way calibration FAILED! Inspect {base_dir / 'calibration' / 'validation.json'}"
    return val


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    c_cal = sub.add_parser("calibrate")
    c_cal.add_argument("--mv", choices=["mv_uptown", "mv_lazy", "all"], default="all")
    c_cal.add_argument("--force", action="store_true")

    c_gr = sub.add_parser("grade")
    c_gr.add_argument("--mv", choices=["mv_uptown", "mv_lazy"], required=True)
    c_gr.add_argument("--review", required=True)
    c_gr.add_argument("--out", required=True)
    c_gr.add_argument("--force", action="store_true")

    args = ap.parse_args()
    if args.cmd == "calibrate":
        mvs = ["mv_uptown", "mv_lazy"] if args.mv == "all" else [args.mv]
        for sid in mvs:
            calibrate_mv(sid, force=args.force)
    else:
        review = json.loads(Path(args.review).read_text(encoding="utf-8"))
        res = run_judge_and_score(args.mv, ROOT / f"eval-{args.mv}", review, Path(args.out), force=args.force)
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
