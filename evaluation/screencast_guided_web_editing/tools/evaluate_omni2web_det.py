#!/usr/bin/env python3
"""Deterministic Playwright Evaluator for screencast_guided_web_editing (22/22 deterministic) & omni2web-464 (24/26 det + Step 4 hybrid).

Preserves all prior judge results untouched.
Key improvements over v1/v3:
1. Converts all verifiable DOM/CSS/layout/swap/theme/delete/revert rubric items to exact Playwright
   headless Chromium (1440x900) computedStyle + boundingRect + DOM-order assertions.
2. Keeps only Step 4 of 464 (r7/r8: deep brown leather close-up image) as hybrid: Playwright CSS/img
   delta pre-check + binary visual content verification (from paired step4_image_verify or Qwen Omni crop).
3. Fixes No-Damage / Revision inaction loophole (where old noop got 42.31):
   - Layer 0 Hard Gate: HTML loads cleanly in Chromium with non-empty text (>100 chars) and 0 fatal page errors.
   - Reverted targets require actual fulfillment/delta or intact oracle state; non-reverted TG requires an
     observable DOM/style change vs source.html (so noop gets 0% TG).
   - Revision points are gated by (EF > 0): Rev_gated = Rev if EF > 0 else 0.0 (so noop gets 0% Rev).
   - Multiplicative No-Damage formula:
       S = 100.0 * No_Damage_Factor * (0.20 * TG + 0.55 * EF + 0.25 * Rev_gated)
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
VIEWPORT = {"width": 1440, "height": 900}


def parse_rgba(s: str | None) -> tuple[float, float, float, float]:
    if not s:
        return (0.0, 0.0, 0.0, 0.0)
    m = re.findall(r"[-+]?\d*\.?\d+", s)
    if len(m) >= 4:
        return (float(m[0]), float(m[1]), float(m[2]), float(m[3]))
    if len(m) >= 3:
        return (float(m[0]), float(m[1]), float(m[2]), 1.0)
    return (0.0, 0.0, 0.0, 0.0)


def rgba_l1(a: str | None, b: str | None) -> float:
    ra, ga, ba, _ = parse_rgba(a)
    rb, gb, bb, _ = parse_rgba(b)
    return abs(ra - rb) + abs(ga - gb) + abs(ba - bb)


def is_dark_brown(c: str | None) -> bool:
    r, g, b, a = parse_rgba(c)
    return a > 0.3 and r <= 140 and g <= 105 and b <= 85 and (r >= g >= b) and (r - b >= 10)


def is_bright_gold(c: str | None) -> bool:
    r, g, b, a = parse_rgba(c)
    return a > 0.3 and r >= 170 and g >= 130 and b <= 165 and (r - b >= 35)


def is_light_cream_or_white(c: str | None) -> bool:
    r, g, b, a = parse_rgba(c)
    return a > 0.3 and (r + g + b) / 3.0 >= 180


def is_dark_moss_green(c: str | None) -> bool:
    r, g, b, a = parse_rgba(c)
    return a > 0.4 and r <= 90 and g <= 105 and b <= 90 and (g >= r - 2) and (g >= b - 2)


def is_dark_blue(c: str | None) -> bool:
    r, g, b, a = parse_rgba(c)
    return a > 0.4 and b >= 65 and b > r + 20 and b >= g and (r + g + b) / 3.0 < 150


def is_bright_cyan(c: str | None) -> bool:
    r, g, b, a = parse_rgba(c)
    return a > 0.4 and b >= 165 and g >= 165 and r <= 120


def is_light_beige(c: str | None) -> bool:
    r, g, b, a = parse_rgba(c)
    return a > 0.4 and r >= 200 and g >= 190 and b >= 160 and r >= b


def is_brown_dark_text(c: str | None) -> bool:
    r, g, b, a = parse_rgba(c)
    return a > 0.4 and r <= 125 and g <= 95 and b <= 85 and r >= b


def snap_118(page) -> dict[str, Any]:
    return page.evaluate("""() => {
      const qs = s => document.querySelector(s);
      const qsa = s => [...document.querySelectorAll(s)];
      const cs = el => el ? getComputedStyle(el) : null;
      const bodyLen = (document.body?.innerText || '').trim().length;
      const nav = qs('.topbar .nav');
      const navLinks = qsa('.topbar .nav a');
      const cta = qs('.topbar .cta');
      const top = qs('#top, .hero');
      const h1 = qs('.hero h1');
      const lead = qs('.hero .lead');
      const portfolio = qsa('#portfolio .p-item').map(el => ({
        title: (el.querySelector('h3')?.textContent || '').trim(),
        y: Math.round(el.getBoundingClientRect().top + scrollY)
      }));
      const phil = qs('#philosophy');
      const studio = qs('#studio');
      const srvHead = qs('#services .s-head');
      const jFilts = qsa('#journal .filt').map(el => ({
        t: el.textContent.trim(),
        c: getComputedStyle(el).color
      }));
      const jGrid = qs('#journalGrid');
      const jCardsX = qsa('#journalGrid > *').map(el => Math.round(el.getBoundingClientRect().left));
      const footer = qs('footer');
      const footH4 = qsa('footer .foot-col h4').map(el => getComputedStyle(el).color);
      const footLinks = qsa('footer .foot-col a').map(el => ({
        bb: getComputedStyle(el).borderBottomColor,
        bw: getComputedStyle(el).borderBottomWidth
      }));
      const gardenNodes = qsa('#caseGrid .case').filter(n => n.textContent.includes('Garden Stair')).map(n => ({
        disp: getComputedStyle(n).display,
        vis: getComputedStyle(n).visibility,
        h: n.getBoundingClientRect().height
      }));
      const awards = qsa('.award').map(el => ({
        bg: getComputedStyle(el).backgroundColor,
        title: getComputedStyle(el.querySelector('h4,h3,b,.a-title') || el).color,
        body: getComputedStyle(el.querySelector('p') || el).color
      }));
      const oasisLayer = qs('#urban-oasis .layer');
      const roles = qsa('#careers .role').map(r => r.textContent.trim().slice(0, 40));
      return {
        bodyLen,
        navDir: cs(nav)?.flexDirection || '',
        navLinksXY: navLinks.map(a => [Math.round(a.getBoundingClientRect().left), Math.round(a.getBoundingClientRect().top)]),
        ctaRect: cta ? {x: Math.round(cta.getBoundingClientRect().left), y: Math.round(cta.getBoundingClientRect().top)} : null,
        heroBg: cs(top)?.backgroundColor || '',
        heroH1: cs(h1)?.color || '',
        heroLead: cs(lead)?.color || '',
        portfolio,
        philY: phil ? Math.round(phil.getBoundingClientRect().top + scrollY) : 0,
        studioY: studio ? Math.round(studio.getBoundingClientRect().top + scrollY) : 0,
        srvCols: cs(srvHead)?.gridTemplateColumns || '',
        jFilts,
        jGridCols: cs(jGrid)?.gridTemplateColumns || '',
        jCardsDistinctX: [...new Set(jCardsX)].length,
        footerBg: cs(footer)?.backgroundColor || '',
        footH4,
        footLinks,
        caseCount: qsa('#caseGrid .case').length,
        gardenNodes,
        awards,
        oasisBg: cs(oasisLayer)?.backgroundImage || '',
        roles
      };
    }""")


def eval_118_items(s_src: dict[str, Any], s_cand: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    def add(iid: str, cat: str, met: bool, detail: str, rev_step: bool = False) -> None:
        items.append({"item_id": iid, "category": cat, "met": bool(met), "is_rev_step": rev_step, "detail": detail})

    # r1/r2: Top nav vertical stack
    nav_links = s_cand["navLinksXY"]
    stacked_links = len(nav_links) >= 3 and all(nav_links[i][1] < nav_links[i + 1][1] for i in range(len(nav_links) - 1))
    nav_col = s_cand["navDir"] == "column" or stacked_links
    nav_changed = (s_cand["navDir"] != s_src["navDir"]) or (nav_links != s_src["navLinksXY"])
    add("r1", "target_grounding", nav_changed, f"navDir={s_cand['navDir']} vs src={s_src['navDir']}")
    add("r2", "edit_fulfillment", nav_col, f"navDir={s_cand['navDir']}, stacked_links={stacked_links}")

    # r11/r12: Hero revert (bg, h1, lead)
    h_revert = (
        rgba_l1(s_cand["heroBg"], s_src["heroBg"]) <= 20
        and rgba_l1(s_cand["heroH1"], s_src["heroH1"]) <= 20
        and rgba_l1(s_cand["heroLead"], s_src["heroLead"]) <= 20
    )
    h_edited = (
        rgba_l1(s_cand["heroBg"], s_src["heroBg"]) > 20
        or rgba_l1(s_cand["heroH1"], s_src["heroH1"]) > 20
        or rgba_l1(s_cand["heroLead"], s_src["heroLead"]) > 20
    )
    add("r11", "target_grounding", h_revert or h_edited, f"hero bg={s_cand['heroBg']} h1={s_cand['heroH1']} lead={s_cand['heroLead']}", rev_step=True)
    add("r12", "revision", h_revert, f"match_source={h_revert}", rev_step=True)

    # r21/r22: Portfolio swap Ridgehouse <-> Riverline
    p_cand = {x["title"]: x["y"] for x in s_cand["portfolio"] if x["title"]}
    y_riv = next((v for k, v in p_cand.items() if "Riverline" in k), None)
    y_rid = next((v for k, v in p_cand.items() if "Ridgehouse" in k), None)
    p_swapped = y_riv is not None and y_rid is not None and y_riv < y_rid
    p_order_diff = [x["title"] for x in s_cand["portfolio"]] != [x["title"] for x in s_src["portfolio"]]
    add("r21", "target_grounding", p_swapped or p_order_diff, f"titles={[x['title'] for x in s_cand['portfolio']]}")
    add("r22", "edit_fulfillment", p_swapped, f"Riverline_y={y_riv} < Ridgehouse_y={y_rid}")

    # r23/r24: Philosophy above Studio AND Services header 3 columns (revert)
    srv_cols = [c for c in s_cand["srvCols"].split() if c and c != "none"]
    s24_ok = (s_cand["philY"] < s_cand["studioY"]) and len(srv_cols) == 3
    s23_touched = (s_cand["philY"] > s_cand["studioY"]) or (len(srv_cols) != 3) or s24_ok
    add("r23", "target_grounding", s23_touched, f"philY={s_cand['philY']}, studioY={s_cand['studioY']}, srvCols={srv_cols}", rev_step=True)
    add("r24", "revision", s24_ok, f"phil_above_studio={s_cand['philY'] < s_cand['studioY']}, cols={len(srv_cols)}", rev_step=True)

    # r25/r26: Journal filter buttons text dark brown
    filts = s_cand["jFilts"]
    filts_changed = any(rgba_l1(f["c"], sf["c"]) > 15 for f, sf in zip(filts, s_src["jFilts"]))
    filts_brown = len(filts) >= 5 and all(is_dark_brown(f["c"]) for f in filts)
    add("r25", "target_grounding", filts_changed, f"colors={[f['c'] for f in filts]}")
    add("r26", "edit_fulfillment", filts_brown, f"all_dark_brown={filts_brown}")

    # r27/r28: Journal grid 3-col -> 2-col
    jcols = [c for c in s_cand["jGridCols"].split() if c and c != "none"]
    j_two_col = len(jcols) == 2 or s_cand["jCardsDistinctX"] == 2
    j_changed = (s_cand["jGridCols"] != s_src["jGridCols"]) or (s_cand["jCardsDistinctX"] != s_src["jCardsDistinctX"])
    add("r27", "target_grounding", j_changed, f"gridCols={s_cand['jGridCols']}, distinctX={s_cand['jCardsDistinctX']}")
    add("r28", "edit_fulfillment", j_two_col, f"cols={len(jcols)}, distinctX={s_cand['jCardsDistinctX']}")

    # r31/r32: Footer dark brown + bright gold h4 + translucent gold link border
    f_bg_ok = is_dark_brown(s_cand["footerBg"])
    f_h4_ok = len(s_cand["footH4"]) >= 3 and all(is_bright_gold(c) for c in s_cand["footH4"])
    f_link_ok = len(s_cand["footLinks"]) >= 3 and all(
        parse_rgba(lk["bb"])[0] > parse_rgba(lk["bb"])[2] + 30 and parse_rgba(lk["bb"])[3] > 0.05
        for lk in s_cand["footLinks"]
    )
    f_changed = rgba_l1(s_cand["footerBg"], s_src["footerBg"]) > 20 or s_cand["footH4"] != s_src["footH4"]
    add("r31", "target_grounding", f_changed, f"footerBg={s_cand['footerBg']}, h4={s_cand['footH4'][:2]}")
    add("r32", "edit_fulfillment", f_bg_ok and f_h4_ok and f_link_ok, f"bg={f_bg_ok}, h4={f_h4_ok}, border={f_link_ok}")

    # r33/r34: Delete 5th Case Study card Garden Stair
    g_hidden = len(s_cand["gardenNodes"]) == 0 or all(
        n["disp"] == "none" or n["vis"] == "hidden" or n["h"] < 2 for n in s_cand["gardenNodes"]
    )
    g_changed = g_hidden or (s_cand["caseCount"] != s_src["caseCount"])
    add("r33", "target_grounding", g_changed, f"caseCount={s_cand['caseCount']}, gardenNodes={s_cand['gardenNodes']}")
    add("r34", "edit_fulfillment", g_hidden, f"garden_stair_removed_or_hidden={g_hidden}")

    # r35/r36: Awards 4 cards dark moss green bg + gold title + light sage/cream body
    aw = s_cand["awards"]
    aw_changed = any(rgba_l1(a["bg"], sa["bg"]) > 20 for a, sa in zip(aw, s_src["awards"]))
    aw_ok = len(aw) >= 4 and all(
        is_dark_moss_green(a["bg"]) and is_bright_gold(a["title"]) and is_light_cream_or_white(a["body"])
        for a in aw
    )
    add("r35", "target_grounding", aw_changed, f"sample_award={aw[0] if aw else None}")
    add("r36", "edit_fulfillment", aw_ok, f"all_awards_ok={aw_ok}")

    # r37/r38: Urban Oasis bg revert
    o_revert = s_cand["oasisBg"] == s_src["oasisBg"] and bool(s_cand["oasisBg"])
    add("r37", "target_grounding", o_revert or (s_cand["oasisBg"] != s_src["oasisBg"]), f"oasis_revert={o_revert}", rev_step=True)
    add("r38", "revision", o_revert, f"oasis_bg_matches_source={o_revert}", rev_step=True)

    # r39/r40: Careers roles swap (Materials & Sustainability before Architectural Designer)
    roles = s_cand["roles"]
    idx_mat = next((i for i, r in enumerate(roles) if "Materials" in r), None)
    idx_arch = next((i for i, r in enumerate(roles) if "Architectural" in r), None)
    roles_swapped = idx_mat is not None and idx_arch is not None and idx_mat < idx_arch
    roles_diff = roles != s_src["roles"]
    add("r39", "target_grounding", roles_diff, f"roles={roles}")
    add("r40", "edit_fulfillment", roles_swapped, f"idx_mat={idx_mat} < idx_arch={idx_arch}")

    return items


def snap_464(page) -> dict[str, Any]:
    return page.evaluate("""() => {
      const qs = s => document.querySelector(s);
      const qsa = s => [...document.querySelectorAll(s)];
      const cs = el => el ? getComputedStyle(el) : null;
      const bodyLen = (document.body?.innerText || '').trim().length;
      const secs = qsa('main > section').map(s => ({
        id: s.id || '',
        cls: s.className || '',
        y: Math.round(s.getBoundingClientRect().top + scrollY)
      }));
      const scroller = qs('#volume .scroller, .volumes .scroller');
      const footer = qs('footer');
      const footerLinks = qsa('footer a, footer .links a, footer .foot a');
      const leather = qs('#journalLeather');
      const leatherImg = qs('#journalLeather img');
      const btns = qsa('.btn').map(b => ({
        br: getComputedStyle(b).borderRadius,
        bg: getComputedStyle(b).backgroundColor,
        c: getComputedStyle(b).color
      }));
      const dockLinks = qsa('.dock nav a, .dock a');
      const topNavLinks = qsa('#top nav a, header nav a');
      const phil = qs('#craft.philosophy, section.philosophy');
      const philCols = qsa('.philosophy .col, #craft .col').map(c => ({
        c: getComputedStyle(c).color,
        bc: getComputedStyle(c).borderColor,
        bw: getComputedStyle(c).borderWidth,
        bs: getComputedStyle(c).boxShadow
      }));
      const wm = qs('.watermark');
      const atlasWord = qs('#atlasLinkWord');
      const matKids = qsa('#panelMaterials > *, .materials > *').filter(el => el.classList.contains('matBox') || el.tagName === 'DIV');
      const matBoxes = qsa('#panelMaterials > .matCard, #panelMaterials > div > div, #panelMaterials > div').slice(-2).map(e => {
        const r = e.getBoundingClientRect();
        return {x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width)};
      });
      const craftLeft = qs('section.craft > div > div:first-child, section.craft .grid > *:first-child');
      const craftCard = qs('.craftCard');
      const craftSpec = qs('.craftCard .spec, .craftCard .row, .specs > *');
      const fineAll = qsa('.fine').map(f => ({
        y: Math.round(f.getBoundingClientRect().top + scrollY),
        inHero: !!f.closest('#top, header, .hero'),
        inFoot: !!f.closest('footer'),
        txt: f.textContent.trim().slice(0, 40)
      }));
      const paper = qs('#panelEntries .paper');
      return {
        bodyLen,
        secs,
        scrollerDisp: cs(scroller)?.display || '',
        scrollerCols: cs(scroller)?.gridTemplateColumns || '',
        scrollerOverflowX: cs(scroller)?.overflowX || '',
        footerBg: cs(footer)?.backgroundColor || '',
        footerColor: cs(footer)?.color || '',
        footerLinkColor: cs(footerLinks[0])?.color || '',
        leatherBgImg: cs(leather)?.backgroundImage || '',
        leatherImgSrc: leatherImg?.getAttribute('src') || '',
        btns,
        dockCount: dockLinks.length,
        topNavCount: topNavLinks.length,
        philBg: cs(phil)?.backgroundColor || '',
        philCols,
        wmDisp: cs(wm)?.display || '',
        wmVis: cs(wm)?.visibility || '',
        wmOp: cs(wm)?.opacity || '1',
        atlasWordColor: cs(atlasWord)?.color || '',
        matDirectChildren: (() => {
          const inner = qsa('#panelMaterials .materials > *');
          const list = inner.length >= 2 ? inner : qsa('#panelMaterials > *');
          return list.map(e => {
            const r = e.getBoundingClientRect();
            return {x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width)};
          });
        })(),
        craftLeftX: craftLeft ? Math.round(craftLeft.getBoundingClientRect().left) : null,
        craftCardX: craftCard ? Math.round(craftCard.getBoundingClientRect().left) : null,
        craftCardBg: cs(craftCard)?.backgroundColor || '',
        craftSpecColor: cs(craftSpec)?.color || '',
        craftSpecBorder: cs(craftSpec)?.borderBottomColor || '',
        fineAll,
        paperBg: cs(paper)?.backgroundColor || '',
        paperColor: cs(paper)?.color || '',
        paperBorderR: cs(paper)?.borderRight || '',
        paperBorderL: cs(paper)?.borderLeft || ''
      };
    }""")


def eval_464_items(
    s_src: dict[str, Any],
    s_cand: dict[str, Any],
    step4_ok: bool,
    step4_reason: str,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    def add(iid: str, cat: str, met: bool, detail: str, rev_step: bool = False) -> None:
        items.append({"item_id": iid, "category": cat, "met": bool(met), "is_rev_step": rev_step, "detail": detail})

    # r3/r4: Swap Volume <-> Archive sections (Volume above Archive)
    sec_vol = next((s["y"] for s in s_cand["secs"] if s["id"] == "volume" or "volumes" in s["cls"]), None)
    sec_arc = next((s["y"] for s in s_cand["secs"] if s["id"] == "archive" or "manifesto" in s["cls"]), None)
    swap_ok = sec_vol is not None and sec_arc is not None and sec_vol < sec_arc
    add("r3", "target_grounding", swap_ok or ([s["id"] for s in s_cand["secs"]] != [s["id"] for s in s_src["secs"]]), f"vol_y={sec_vol}, arc_y={sec_arc}")
    add("r4", "edit_fulfillment", swap_ok, f"volume_above_archive={swap_ok}")

    # r5/r6: Footer theme (dark brown bg, off-white/cream text)
    f_changed = rgba_l1(s_cand["footerBg"], s_src["footerBg"]) > 20
    f_ok = is_dark_brown(s_cand["footerBg"]) and is_light_cream_or_white(s_cand["footerColor"])
    add("r5", "target_grounding", f_changed, f"footerBg={s_cand['footerBg']} vs src={s_src['footerBg']}")
    add("r6", "edit_fulfillment", f_ok, f"dark_brown_bg={is_dark_brown(s_cand['footerBg'])}, light_text={is_light_cream_or_white(s_cand['footerColor'])}")

    # r7/r8: Step 4 Leather texture image (hybrid: deterministic URL/bg diff + VLM texture match)
    l_changed = (s_cand["leatherBgImg"] != s_src["leatherBgImg"] and "url(" in s_cand["leatherBgImg"]) or bool(s_cand["leatherImgSrc"])
    add("r7", "target_grounding", l_changed, f"bgImg={s_cand['leatherBgImg'][:70]}, img={s_cand['leatherImgSrc'][:40]}")
    add("r8", "edit_fulfillment", bool(l_changed and step4_ok), step4_reason)

    # r9/r10: Step 5 revert of Volume layout (horizontal flex scroller, not 2-col grid)
    v_reverted = ("flex" in s_cand["scrollerDisp"]) and (s_cand["scrollerCols"] in ("", "none"))
    add("r9", "target_grounding", v_reverted or (s_cand["scrollerDisp"] != s_src["scrollerDisp"]), f"disp={s_cand['scrollerDisp']}, cols={s_cand['scrollerCols']}", rev_step=True)
    add("r10", "revision", v_reverted, f"reverted_flex_scroller={v_reverted}", rev_step=True)

    # r11/r12: Step 6 All .btn sharp rectangular borderRadius=0px, deep blue bg, white text
    btns = s_cand["btns"]
    btn_any_changed = any(
        b["br"] != sb["br"] or rgba_l1(b["bg"], sb["bg"]) > 20
        for b, sb in zip(btns, s_src["btns"])
    )
    btn_all_ok = len(btns) >= 5 and all(
        parse_rgba(b["br"])[0] <= 2.0 and is_dark_blue(b["bg"]) and is_light_cream_or_white(b["c"])
        for b in btns
    )
    add("r11", "target_grounding", btn_any_changed, f"sample_btn={btns[0] if btns else None}")
    add("r12", "edit_fulfillment", btn_all_ok, f"all_{len(btns)}_btns_sharp_blue_white={btn_all_ok}")

    # r15/r16: Step 8 Philosophy (#craft) dark moss green bg, 3 .col light gold text, gold border, shadow none
    p_changed = rgba_l1(s_cand["philBg"], s_src["philBg"]) > 20
    p_ok = (
        is_dark_moss_green(s_cand["philBg"])
        and len(s_cand["philCols"]) >= 3
        and all(
            is_bright_gold(c["c"]) and parse_rgba(c["bc"])[0] > parse_rgba(c["bc"])[2] + 30 and c["bs"] == "none"
            for c in s_cand["philCols"]
        )
    )
    add("r15", "target_grounding", p_changed, f"philBg={s_cand['philBg']}")
    add("r16", "edit_fulfillment", p_ok, f"moss_green={is_dark_moss_green(s_cand['philBg'])}, cols_ok={p_ok}")

    # r17/r18: Step 9 Hero watermark 'ATLAS' hidden
    wm_hidden = (s_cand["wmDisp"] == "none") or (s_cand["wmVis"] == "hidden") or (float(s_cand["wmOp"] or 1) <= 0.05)
    add("r17", "target_grounding", wm_hidden, f"disp={s_cand['wmDisp']}, vis={s_cand['wmVis']}, op={s_cand['wmOp']}")
    add("r18", "edit_fulfillment", wm_hidden, f"watermark_hidden={wm_hidden}")

    # r19/r20: Step 10 revert dock nav links back to bottom .dock
    dock_rev = s_cand["dockCount"] >= 3 and s_cand["topNavCount"] == 0
    add("r19", "target_grounding", dock_rev or s_cand["topNavCount"] > 0, f"dock={s_cand['dockCount']}, topNav={s_cand['topNavCount']}", rev_step=True)
    add("r20", "revision", dock_rev, f"reverted_to_dock={dock_rev}", rev_step=True)

    # r21/r22: Step 11 Atlas Link word bright cyan
    al_changed = rgba_l1(s_cand["atlasWordColor"], s_src["atlasWordColor"]) > 20
    al_cyan = is_bright_cyan(s_cand["atlasWordColor"])
    add("r21", "target_grounding", al_changed, f"color={s_cand['atlasWordColor']}")
    add("r22", "edit_fulfillment", al_cyan, f"bright_cyan={al_cyan}")

    # r23/r24: Step 12 Materials single-column vertical stack
    m_kids = [k for k in s_cand["matDirectChildren"] if k["w"] > 50]
    if len(m_kids) >= 2:
        # Either the two direct boxes inside #panelMaterials have same X and diff Y, or check wrapper width
        s_kids = [k for k in s_src["matDirectChildren"] if k["w"] > 50]
        last2 = m_kids[-2:]
        m_1col = len(last2) == 2 and abs(last2[0]["x"] - last2[1]["x"]) <= 10 and abs(last2[0]["y"] - last2[1]["y"]) >= 50
        m_changed = (m_kids != s_kids) or m_1col
    else:
        m_1col = False
        m_changed = False
    add("r23", "target_grounding", m_changed, f"mat_boxes={m_kids}")
    add("r24", "edit_fulfillment", m_1col, f"single_column={m_1col}")

    # r29/r30: Step 15 Copyright .fine moved under Hero slogan
    fine_in_hero = any(f["inHero"] and "Atlas Publishing" in f["txt"] for f in s_cand["fineAll"])
    add("r29", "target_grounding", fine_in_hero or any(not f["inFoot"] for f in s_cand["fineAll"]), f"fine={s_cand['fineAll']}")
    add("r30", "edit_fulfillment", fine_in_hero, f"copyright_in_hero={fine_in_hero}")

    # r31/r32: Step 16 Entries spread light beige bg, dark brown text, brown dashed divider
    p_bg_ok = is_light_beige(s_cand["paperBg"])
    p_tx_ok = is_brown_dark_text(s_cand["paperColor"])
    p_dash_ok = ("dashed" in s_cand["paperBorderR"]) or ("dashed" in s_cand["paperBorderL"])
    e_changed = rgba_l1(s_cand["paperBg"], s_src["paperBg"]) > 20 or p_dash_ok
    add("r31", "target_grounding", e_changed, f"paperBg={s_cand['paperBg']}, br={s_cand['paperBorderR']}")
    add("r32", "edit_fulfillment", p_bg_ok and p_tx_ok and p_dash_ok, f"beige={p_bg_ok}, brown_txt={p_tx_ok}, dashed={p_dash_ok}")

    # r33/r34: Step 17 revert Craftsmanship swap + card theme
    c_pos_ok = (s_cand["craftLeftX"] is not None and s_cand["craftCardX"] is not None and s_cand["craftLeftX"] < s_cand["craftCardX"])
    c_style_ok = (
        rgba_l1(s_cand["craftCardBg"], s_src["craftCardBg"]) <= 25
        and rgba_l1(s_cand["craftSpecColor"], s_src["craftSpecColor"]) <= 25
    )
    c_rev = c_pos_ok and c_style_ok
    add("r33", "target_grounding", c_rev or (not c_pos_ok) or (not c_style_ok), f"pos_ok={c_pos_ok}, style_ok={c_style_ok}", rev_step=True)
    add("r34", "revision", c_rev, f"craftsmanship_reverted={c_rev}", rev_step=True)

    return items


def compute_score(items: list[dict[str, Any]], no_damage_factor: float, layer0_ok: bool) -> dict[str, Any]:
    if not layer0_ok:
        return {"score": 0.0, "tg_pct": 0.0, "ef_pct": 0.0, "rev_pct": 0.0, "rev_gated_pct": 0.0}
    ef_raw = [bool(it["met"]) for it in items if it["category"] == "edit_fulfillment"]
    ef = sum(ef_raw) / max(1, len(ef_raw))
    tg_vals = [bool(it["met"]) and (ef > 0.0 or not it.get("is_rev_step", False)) for it in items if it["category"] == "target_grounding"]
    rev_vals = [bool(it["met"]) for it in items if it["category"] == "revision"]
    tg = sum(tg_vals) / max(1, len(tg_vals))
    rev = sum(rev_vals) / max(1, len(rev_vals))
    rev_gated = rev if ef > 0.0 else 0.0
    items_met = sum(
        1 for it in items
        if bool(it["met"]) and (ef > 0.0 or not it.get("is_rev_step", False))
    )
    score = round(100.0 * no_damage_factor * (0.20 * tg + 0.55 * ef + 0.25 * rev_gated), 2)
    return {
        "score": score,
        "tg_pct": round(100.0 * tg, 2),
        "ef_pct": round(100.0 * ef, 2),
        "rev_pct": round(100.0 * rev, 2),
        "rev_gated_pct": round(100.0 * rev_gated, 2),
        "items_met": items_met,
        "items_total": len(items),
    }



# CLI entrypoint lives in evaluate.py
