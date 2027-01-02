"""Frozen same-class object identity policy for Sightline Music v2.

Applied only to the private in-memory matching policy. Original sheet bytes,
reference events, thresholds and object-level requirements are unchanged.
"""
import copy

CLASSES = ("marble", "bucket", "gong-chain", "splash-crown", "seam-lamp-glass")
PROTOCOL = "sightline-whole-film-class-permutation-v2"

def identity_policy(sheet):
    out = copy.deepcopy(sheet)
    out.setdefault("groups", {})
    for name in CLASSES:
        out["groups"][name] = {
            "match": "position",
            "why": "No public anchor identity hints: stable one-to-one assignment using the entire observed trajectory; never per-frame relabeling."
        }
    return out
