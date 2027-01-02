"""Score the frozen 16-group dubbing rubric from host-owned evidence."""
from math import isfinite

CAM_SHA256 = "3388cf5fd3493c9ac9c69851d8e7a8badcfb4f3dc631020c4961371646d5ada8"

def _formal_boolean(key, answer):
    if not isinstance(answer, dict) or "value" not in answer:
        raise ValueError(f"{key} requires an explicit verdict.")
    evidence = answer.get("evidence")
    if not isinstance(evidence, str) or not evidence.strip():
        raise ValueError(f"{key} requires evidence.")
    value = answer["value"]
    if type(value) is not bool:
        raise ValueError(f"{key} has an invalid or null verdict; formal scoring requires true or false.")
    return value

def aggregate_review(checklist, observations):
    if not isinstance(observations, dict):
        raise ValueError("Expected checklist observations keyed by item ID.")
    items = {item["id"]: item for item in checklist["items"]}
    if len(items) != len(checklist["items"]) or set(observations) - set(items):
        raise ValueError("Duplicate checklist item or unknown observation ID.")
    excluded = {
        key for key, item in items.items()
        if item.get("reference_excluded") and item.get("score_group") in ("planned", "actual") and "gate" not in item
    }
    totals, windows = {}, {}
    for key, item in items.items():
        if key not in observations or key in excluded:
            continue
        value = _formal_boolean(key, observations[key])
        if "gate" in item:
            raise ValueError(f"{key} is a legacy checklist gate and cannot enter formal scoring.")
        groups = windows if "review_batch" in item else totals
        counts = groups.setdefault(item["score_group"], {"yes": 0, "no": 0, "unresolved": 0})
        counts["yes" if value else "no"] += 1
    missing = set(items) - set(observations) - excluded
    return dict(complete=not missing, criterion_count=len(items) - len(excluded),
                answered=len(set(observations) - excluded), reference_excluded=sorted(excluded),
                groups=totals, window_groups=windows,
                window_answers={key: observations[key] for key, item in items.items()
                                if "review_batch" in item and key in observations})

def fidelity_fraction(config, receipt, reference, reference_hash):
    from statistics import median

    if not isinstance(receipt, dict) or receipt.get("model_sha256") != config["model_sha256"]:
        raise ValueError("Bilingual CAM++ fidelity evidence is required.")
    if not isinstance(receipt.get("evidence"), str) or not receipt["evidence"].strip():
        raise ValueError("The fidelity measurement needs an evidence reference.")
    if (reference.get("status") != "verified" or not isinstance(reference.get("review_evidence"), str)
            or not reference["review_evidence"].strip()
            or reference.get("source_sha256") != config["source_sha256"]
            or receipt.get("source_sha256") != config["source_sha256"]
            or receipt.get("reference_sha256") != reference_hash):
        raise ValueError("Fidelity requires the independently reviewed reference for this source.")
    roles = receipt.get("roles")
    if not isinstance(roles, dict) or not roles or set(roles) != set(reference["roles"]):
        raise ValueError("Fidelity must cover the fixed source-role roster.")
    values = []
    for role, row in roles.items():
        if not isinstance(row, dict):
            raise ValueError(f"Invalid fidelity row for {role}.")
        if not isinstance(row.get("evidence"), str) or not row["evidence"].strip():
            raise ValueError(f"Missing evidence for {role}.")
        status = row.get("status")
        if status == "absent":
            values.append(0.0)
            continue
        if status == "midpoint":
            window = row.get("window")
            ident = row.get("window_id")
            if (set(row) != {"status", "reason", "evidence", "window", "window_id"}
                    or row["reason"] != "insufficient_windows" or not isinstance(window, dict)
                    or not isinstance(ident, str) or len(ident) != 2 or ident[0] not in "RW"
                    or ident[1] not in "12345678" or config.get("audible_midpoint_credit") != 0.5):
                raise ValueError(f"Invalid midpoint evidence for {role}.")
            if ident[0] == "R":
                refs = {f"R{i}": {"start": w["start"], "end": w["end"]}
                        for i, w in enumerate(reference["roles"][role], 1)}
                if window != refs.get(ident):
                    raise ValueError(f"Unbound source window for {role}.")
            elif (not window.get("stem") or not window.get("speaker_id")
                  or not all(type(window.get(k)) in (float, int) and isfinite(window[k])
                             for k in ("start", "end"))
                  or window["start"] < 0 or window["end"] - window["start"] < 1):
                raise ValueError(f"Invalid candidate window for {role}.")
            values.append(config["audible_midpoint_credit"])
            continue
        if status != "measured":
            raise ValueError(f"{role} has invalid role status {status!r}.")
        matrix = row.get("cosine_pairs")
        windows = reference["roles"][role]
        if row.get("source_windows") != windows or not 2 <= len(windows) <= 4:
            raise ValueError(f"Invalid reference measurement for {role}.")
        dubbed = row.get("dubbed_windows")
        dub_count = len(dubbed) if isinstance(dubbed, list) else 0
        if not 2 <= dub_count <= 4 or not isinstance(matrix, list) or len(matrix) != len(windows):
            raise ValueError(f"Invalid measurement dimensions for {role}.")
        if any(not isinstance(line, list) or len(line) != dub_count for line in matrix):
            raise ValueError(f"Invalid pairwise measurements for {role}.")
        pairs = [value for line in matrix for value in line]
        if any(type(x) not in (float, int) or not isfinite(x) or not -1 <= x <= 1 for x in pairs):
            raise ValueError(f"Invalid cosine for {role}.")
        values.append((1 + median(pairs)) / 2)
    return sum(values) / len(values)

def component_scores(rubric, review, observations, objective, reference, reference_hash):
    if not review["complete"]:
        raise ValueError("All checklist observations must be submitted with explicit true/false verdicts.")
    voice = objective.get("voice")
    if not isinstance(voice, dict) or voice.get("model_sha256") != CAM_SHA256:
        raise ValueError("The pinned CAM++ measurement receipt is required.")
    if not isinstance(voice.get("evidence"), str) or not voice["evidence"].strip():
        raise ValueError("The CAM++ measurement needs an evidence reference.")
    for role, row in voice.get("fidelity", {}).get("roles", {}).items():
        if row.get("status") != "midpoint":
            continue
        ident = row["window_id"]
        source = "role_probes" if ident.startswith("W") else "audible_reference_windows"
        if (voice["role_attribution"][role] != row or voice[source][role].get(ident) != row["window"]
                or voice["attribution_windows"][role]["status"] != "unresolved"):
            raise ValueError(f"Unbound midpoint decision for {role}.")
    factors = []
    for field, maximum in (("consistency", 6), ("distinction", 4)):
        interval = voice.get(field)
        if not isinstance(interval, list) or len(interval) != 2 or not all(
            type(x) in (int, float) and isfinite(x) for x in interval
        ) or not 0 <= interval[0] <= interval[1] <= maximum:
            raise ValueError(f"Invalid CAM++ bounds for {field}.")
        factors.append(interval[0] / maximum)
    measures = objective.get("technical_gates")
    if not isinstance(measures, dict):
        raise ValueError("Expected frozen technical measurement gates.")
    config = rubric["scoring"]
    for group, keys in config["technical_groups"].items():
        values = [measures.get(key, {}).get("pass") for key in keys if isinstance(measures.get(key), dict)]
        if len(values) != len(keys) or any(type(x) is not bool for x in values):
            raise ValueError(f"Missing or invalid technical measurement for {group}.")
        if observations[f"spec.{group}"]["value"] is not all(values):
            raise ValueError(f"Technical review conflicts with measurements for {group}.")
    points = {}
    for group, maximum in config["weights"].items():
        if group == "voice":
            fidelity = config["voice_fidelity"]
            points[group] = (
                fidelity["continuity_points"] * factors[0] * factors[1]
                + fidelity["points"] * fidelity_fraction(fidelity, voice.get("fidelity"), reference, reference_hash)
            )
        else:
            counts = review["groups"][group]
            expected = config["scored_items_by_group"][group]
            if (not expected or counts.get("unresolved", 0) or counts.get("excused", 0)
                    or sum(counts.values()) != expected):
                raise ValueError(f"{group} contains an unresolved or excused verdict, which is invalid for formal scoring.")
            window = config["window_review"].get(group)
            if window is None:
                points[group] = maximum * counts["yes"] / expected
                continue
            window_counts = review["window_groups"][group]
            if (sum(window_counts.values()) != window["items"]
                    or window_counts.get("unresolved", 0) or window_counts.get("excused", 0)):
                raise ValueError(f"Incomplete or unresolved window review for {group}.")
            points[group] = (
                (maximum - window["points"]) * counts["yes"] / expected
                + window["points"] * window_counts["yes"] / window["items"]
            )
    return points
