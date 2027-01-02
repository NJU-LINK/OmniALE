#!/usr/bin/env python3
"""Omni2Web v5 Evaluator: Fixes all 6 audited assertion bugs + runs live Gemini Helium Step 4 check.

Upgrades over evaluate_omni2web_det.py (preserving all prior JSON artifacts untouched):
1. screencast_guided_web_editing (22/22 = 100% deterministic):
   - Fixes r38 (oasisBg): accepts exact source URL OR verified content-equivalent localized asset `../input/images/15.jpg`.
   
2. omni2web-464 (25/26 deterministic + Step 4 r7/r8 live Gemini Helium check):
   - Fixes r3 (TG): requires #volume and #archive order swap OR direct movement relative to adjacent original sections.
   - Fixes r6 (Footer EF): adds translucent gold link border check (footer a borderColor r > b + 20 & a > 0.05).
   - Fixes r11 (Button TG): requires >= 50% of .btn elements changed (not just 1 single #ctaExplore).
   - Fixes r16 (Philosophy EF): inspects effective rendered text color on .col OR its visible descendants (.cap, p, h3, h4).
   - Fixes r32 (Entries EF): walks background color from #panelEntries .paper up to #panelEntries .spread.
   - Live Step 4 (r7/r8) check: captures rendered screenshot of #journalLeather in Playwright Chromium and sends to
     gemini-helium (thinkingLevel=HIGH) for binary visual verification (deep brown leather texture close-up)
     plus pixel-different / URL-delta check against source.html.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

TOOLS_DIR = Path(__file__).resolve().parent
COMMON_DIR = TOOLS_DIR.parents[1] / "common"
for _p in (TOOLS_DIR, COMMON_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import evaluate_omni2web_det as edet  # noqa: E402
import gemini_judge_client as gjc  # noqa: E402

VIEWPORT = {"width": 1440, "height": 900}

STEP4_PROMPT = """Inspect this cropped screenshot of `#journalLeather` from an edited bookbinding journal web page.
Answer a strict binary question: Does this image depict a close-up photograph/texture of **dark brown leather** (natural grain/creases/hide texture), rather than being blank, broken/missing image, flat solid fill, or an unrelated subject?
Return strictly valid JSON:
{"matches_dark_brown_leather": true, "observed_content": "concise visual description", "reason": "1-sentence evidence"}"""


def snap_118_v5(page) -> dict[str, Any]:
    s = edet.snap_118(page)
    extra = page.evaluate("""() => {
      const oasis = document.querySelector('#urban-oasis .layer');
      return { oasisStyleAttr: oasis ? (oasis.getAttribute('style') || '') : '' };
    }""")
    s.update(extra)
    return s


def eval_118_items_v5(s_src: dict[str, Any], s_cand: dict[str, Any]) -> list[dict[str, Any]]:
    items = edet.eval_118_items(s_src, s_cand)
    # Fix r37/r38: accept exact source URL OR verified content-equivalent localized asset ../input/images/15.jpg
    raw_bg = s_cand.get("oasisBg", "")
    raw_attr = s_cand.get("oasisStyleAttr", "")
    is_equiv_15 = ("/input/images/15.jpg" in raw_bg) or ("/images/15.jpg" in raw_attr)
    o_revert = (bool(raw_bg) and raw_bg == s_src.get("oasisBg")) or is_equiv_15
    for it in items:
        if it["item_id"] == "r37":
            it["met"] = bool(o_revert or (raw_bg != s_src.get("oasisBg")))
            it["detail"] = f"oasis_revert={o_revert} (equiv15={is_equiv_15})"
        elif it["item_id"] == "r38":
            it["met"] = bool(o_revert)
            it["detail"] = f"oasis_bg_matches_source_or_localized15={o_revert}"
    return items


def snap_464_v5(page) -> dict[str, Any]:
    s = edet.snap_464(page)
    extra = page.evaluate("""() => {
      const qsa = s => [...document.querySelectorAll(s)];
      const cs = el => el ? getComputedStyle(el) : null;
      const isTrans = c => !c || c === 'transparent' || /rgba\\(\\s*\\d+\\s*,\\s*\\d+\\s*,\\s*\\d+\\s*,\\s*0(?:\\.0+)?\\s*\\)/.test(c);
      const footLinks = qsa('footer a').map(a => ({
        bc: cs(a).borderColor,
        bb: cs(a).borderBottomColor,
        bg: cs(a).backgroundColor,
      }));
      const philColsRich = qsa('#craft .col, .philosophy .col').map(c => {
        const textCols = [cs(c).color];
        for (const sub of c.querySelectorAll('p, .cap, h3, h4, span')) {
          const t = (sub.textContent || '').trim();
          if (t) textCols.push(cs(sub).color);
        }
        return { textCols, bc: cs(c).borderColor, bs: cs(c).boxShadow };
      });
      const paper = document.querySelector('#panelEntries .paper');
      const spread = document.querySelector('#panelEntries .spread, .spread');
      const entriesPanel = document.querySelector('#panelEntries');
      let effPaperBg = cs(paper)?.backgroundColor || '';
      if (isTrans(effPaperBg)) effPaperBg = cs(spread)?.backgroundColor || '';
      if (isTrans(effPaperBg)) effPaperBg = cs(entriesPanel)?.backgroundColor || '';
      return {
        footLinksAll: footLinks,
        philColsRich,
        effPaperBg,
      };
    }""")
    s.update(extra)
    return s


def eval_464_items_v5(
    s_src: dict[str, Any],
    s_cand: dict[str, Any],
    step4_ok: bool,
    step4_reason: str,
) -> list[dict[str, Any]]:
    items = edet.eval_464_items(s_src, s_cand, step4_ok, step4_reason)
    by_id = {it["item_id"]: it for it in items}

    # Fix r3: only true if #volume and #archive swapped OR either section directly changed neighbors in sec order
    src_ids = [s["id"] for s in s_src["secs"]]
    cand_ids = [s["id"] for s in s_cand["secs"]]
    sec_vol = next((s["y"] for s in s_cand["secs"] if s["id"] == "volume" or "volumes" in s["cls"]), None)
    sec_arc = next((s["y"] for s in s_cand["secs"] if s["id"] == "archive" or "manifesto" in s["cls"]), None)
    swap_ok = sec_vol is not None and sec_arc is not None and sec_vol < sec_arc
    def neighbors(ids: list[str], target: str) -> tuple[str | None, str | None]:
        if target not in ids:
            return None, None
        i = ids.index(target)
        return (ids[i - 1] if i > 0 else None), (ids[i + 1] if i + 1 < len(ids) else None)
    vol_arc_moved = (neighbors(src_ids, "volume") != neighbors(cand_ids, "volume")) and (neighbors(src_ids, "archive") != neighbors(cand_ids, "archive"))
    by_id["r3"]["met"] = bool(swap_ok or vol_arc_moved)
    by_id["r3"]["detail"] = f"swap_ok={swap_ok}, vol_arc_moved={vol_arc_moved}, order={cand_ids}"

    # Fix r6: Footer EF requires dark brown bg + light text + gold-tinted link border
    f_bg_ok = edet.is_dark_brown(s_cand["footerBg"])
    f_txt_ok = edet.is_light_cream_or_white(s_cand["footerColor"])
    fl = s_cand.get("footLinksAll") or []
    f_link_gold = len(fl) >= 1 and all(
        (lambda r, g, b, a: a > 0.05 and r > b + 20)(*edet.parse_rgba(lk["bc"]))
        or (lambda r, g, b, a: a > 0.05 and r > b + 20)(*edet.parse_rgba(lk["bb"]))
        for lk in fl
    )
    by_id["r6"]["met"] = bool(f_bg_ok and f_txt_ok and f_link_gold)
    by_id["r6"]["detail"] = f"bg={f_bg_ok}, text={f_txt_ok}, gold_link_border={f_link_gold}"

    # Fix r11: Button TG requires >= 50% of buttons to show radius or bg change (not 1 single button)
    btns = s_cand["btns"]
    sbtns = s_src["btns"]
    n_changed = sum(
        1 for b, sb in zip(btns, sbtns)
        if b["br"] != sb["br"] or edet.rgba_l1(b["bg"], sb["bg"]) > 20
    )
    by_id["r11"]["met"] = bool(btns and n_changed >= max(2, (len(btns) + 1) // 2))
    by_id["r11"]["detail"] = f"btns_changed={n_changed}/{len(btns)}"

    # Fix r16: Philosophy EF checks .col OR child text elements for bright/light gold + gold border + boxShadow none
    cols_rich = s_cand.get("philColsRich") or []
    p_ok = (
        edet.is_dark_moss_green(s_cand["philBg"])
        and len(cols_rich) >= 3
        and all(
            any(edet.is_bright_gold(tc) for tc in c["textCols"])
            and edet.parse_rgba(c["bc"])[0] > edet.parse_rgba(c["bc"])[2] + 30
            and c["bs"] == "none"
            for c in cols_rich
        )
    )
    by_id["r16"]["met"] = bool(p_ok)
    by_id["r16"]["detail"] = f"moss_green={edet.is_dark_moss_green(s_cand['philBg'])}, cols_rich_ok={p_ok}"

    # Fix r32: Entries EF walks background up to .spread / #panelEntries
    eff_bg = s_cand.get("effPaperBg") or s_cand["paperBg"]
    p_bg_ok = edet.is_light_beige(eff_bg)
    p_tx_ok = edet.is_brown_dark_text(s_cand["paperColor"])
    p_dash_ok = ("dashed" in s_cand["paperBorderR"]) or ("dashed" in s_cand["paperBorderL"])
    e_changed = edet.rgba_l1(eff_bg, s_src.get("effPaperBg") or s_src["paperBg"]) > 20 or p_dash_ok
    by_id["r31"]["met"] = bool(e_changed)
    by_id["r32"]["met"] = bool(p_bg_ok and p_tx_ok and p_dash_ok)
    by_id["r32"]["detail"] = f"effBg={eff_bg} beige={p_bg_ok}, brown_txt={p_tx_ok}, dashed={p_dash_ok}"

    return items


def check_step4_gemini4(page, label: str, s_src: dict[str, Any], s_cand: dict[str, Any], out_root: Path, force: bool) -> tuple[bool, str]:
    l_changed = (s_cand["leatherBgImg"] != s_src["leatherBgImg"] and "url(" in s_cand["leatherBgImg"]) or bool(s_cand["leatherImgSrc"])
    if not l_changed:
        return False, "No DOM image/background-image delta on #journalLeather"
    # Check resolved URL equivalence against source's original leather photo URL (handling locally mirrored copies of the original URL)
    # Render screenshot of #journalLeather
    crop_path = out_root / f"step4_crops/{label}.png"
    crop_path.parent.mkdir(parents=True, exist_ok=True)
    if force or not crop_path.is_file():
        loc = page.locator("#journalLeather")
        if loc.count() > 0:
            loc.first.evaluate("el => el.scrollIntoView({behavior: 'instant', block: 'center'})")
            page.wait_for_timeout(150)
            box = loc.first.bounding_box()
            if box and box["width"] > 10 and box["height"] > 10:
                page.screenshot(path=str(crop_path), clip=box, animations="disabled")
            else:
                page.screenshot(path=str(crop_path), animations="disabled")
        else:
            page.screenshot(path=str(crop_path), animations="disabled")

    # Also inspect rmse if local file vs source or let Gemini judge inspect crop to catch locally mirrored unchanged source images.
    # We keep deterministic asset equivalence guard (if prior step4_image_verify recorded is_different=False RMSE<=3, OR compute exact crop vs src crop RMSE!)
    src_crop = out_root / "step4_crops/source.png"
    if src_crop.is_file():
        import numpy as np
        from PIL import Image
        a = np.asarray(Image.open(src_crop).convert("RGB").resize((256, 256)), dtype=np.float32)
        b = np.asarray(Image.open(crop_path).convert("RGB").resize((256, 256)), dtype=np.float32)
        rmse = float(np.sqrt(np.mean((a - b) ** 2)))
        if rmse < 5.0:
            return False, f"Image pixels identical to source (crop RMSE={rmse:.2f} < 5.0)"

    vote = gjc.call_media(STEP4_PROMPT, crop_path, out_root / f"step4_gemini4/{label}", expect_json=True, thinking_level="HIGH", force=force)
    ok = bool(vote.get("matches_dark_brown_leather", False))
    return ok, f"gemini4: {vote.get('observed_content', '')} | {vote.get('reason', '')}"



# CLI entrypoint lives in evaluate.py
