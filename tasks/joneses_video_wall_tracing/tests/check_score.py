#!/usr/bin/env python3
"""Independent video and audio controls with hand-derived expectations, CSV/CLI and permutations."""

from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import itertools
import json
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

import score as scorer

HERE = Path(__file__).resolve().parent
F = Fraction
CONTROLS = []


def video(identifier="p", movie=(0, 10), source=(100, 110), file="source-01.mp4",
          tags=("none",), positions=((1, 1),), **cells):
    raw = {"video_segment_id": identifier, "edit_interval": json.dumps(movie), "source_file": file,
           "source_interval": json.dumps(source), "change_labels": json.dumps(tags, ensure_ascii=False),
           "position_sequence": json.dumps(positions)}
    raw.update(cells)
    return raw


def missing(identifier="p", movie=(0, 10), positions=((1, 1),), **cells):
    return video(identifier, movie, file="no_source", positions=positions,
                 **{"source_interval": "", "change_labels": "", **cells})


def audio(identifier="a", movie=(0, 3), source=(100, 103), file="source-01.mp4", link="p", **cells):
    raw = {"audio_segment_id": identifier, "edit_interval": json.dumps(movie), "source_file": file,
           "source_interval": json.dumps(source), "linked_video_segment_id": link}
    raw.update(cells)
    return raw


def missing_audio(identifier="a", movie=(0, 3), **cells):
    return audio(identifier, movie=movie, file="no_source", link="",
                 **{"source_interval": "", **cells})


def parsed(rows, kind="video"):
    return [scorer.parse_row(row, i, kind) for i, row in enumerate(rows, 2)]


def assert_table(name, result, expected, matched=None, attributed=None, extras=0):
    assert result["score_exact"] == str(F(expected)), (name, result, expected)
    assert result["extra_rows"] == extras, (name, result)
    for key, value in (("matched_rows", matched), ("attributed_error_rows", attributed)):
        if value is not None:
            assert result[key] == value, (name, key, result[key], value)
    assert result["unmatched_rows"] == result["attributed_error_rows"] + extras, name
    assert result["denominator"] == result["reference_items"] + result["unmatched_rows"], name
    assert result["submitted_rows"] == result["matched_rows"] + result["attributed_error_rows"] + extras, name
    assert sum(F(x) for x in result["reference_points_exact"]) == F(result["points_sum_exact"]), name
    assert result["missing_reference_items"] == result["reference_items"] - result["matched_rows"], name
    assert sum(row["status"].startswith("extra") for row in result["rows"]) == extras, name
    targets = [row["reference_row"] for row in result["rows"] if row["reference_row"] is not None]
    assert len(targets) == len(set(targets)), name
    CONTROLS.append({"case": name, "score_exact": result["score_exact"],
                     "matched": result["matched_rows"], "attributed_errors": result["attributed_error_rows"],
                     "extras": extras})
    return result


def check_video(name, predictions, references, expected, **counts):
    predictions, references = parsed(predictions), parsed(references)
    before = copy.deepcopy((predictions, references))
    result = scorer.score_video(predictions, references)
    assert (predictions, references) == before, name
    return assert_table(name, result, expected, **counts)


def combined(videos, audios, reference_videos, reference_audios, *, picture_windows=None):
    inputs = (parsed(videos), parsed(audios, "audio"), parsed(reference_videos), parsed(reference_audios, "audio"))
    before = copy.deepcopy(inputs)
    if picture_windows is None:
        # These controls isolate matching and scoring. Their fixed screen
        # stays visible for the entire reference picture.
        pictures = {row["id"]: row for row in inputs[2]}
        picture_windows = {
            row["id"]: [[*pictures[row["link"]]["movie"], *pictures[row["link"]]["positions"][0]]]
            for row in inputs[3] if not row["missing"] and row["link"] in pictures
        }
    result = scorer.score(*inputs, picture_windows=picture_windows)
    assert inputs == before
    return result


def check_audio(name, predictions, expected, *, videos=None, references=None,
                reference_videos=None, video_expected=100, **counts):
    videos = videos if videos is not None else [video()]
    references = references if references is not None else [audio(link="r")]
    reference_videos = reference_videos if reference_videos is not None else [video("r")]
    result = combined(videos, predictions, reference_videos, references)
    assert result["video"]["score_exact"] == str(F(video_expected)), (name, result)
    assert result["score_exact"] == str(F(7, 10) * F(video_expected) + F(3, 10) * F(expected)), (name, result)
    assert_table(name, result["audio"], expected, **counts)
    return result


def video_controls():
    one = [video("r")]
    check_video("video_exact", [video()], one, 100, matched=1)
    check_video("empty_video", [], one, 0, matched=0)
    check_video("video_movie_half", [video(movie=(0, 5))], one, 50)
    check_video("video_source_half", [video(source=(100, 105))], one, 50)
    check_video("video_both_half", [video(movie=(0, 5), source=(100, 105))], one, 25)
    check_video("video_half_wrong_labels_once", [video(movie=(0, 5), source=(100, 105), tags=("reverse", "speed_change"))], one, 0, attributed=1)
    check_video("video_movie_4999ms", [video(movie=(0, 4.999))], one, 0, attributed=1)
    check_video("video_source_4999ms", [video(source=(100, 104.999))], one, 0, attributed=1)
    check_video("video_both_below_floor", [video(movie=(0, 4.9), source=(100, 104.9))], one, 0, extras=1)
    check_video("touching_is_not_overlap", [video(movie=(10, 20), source=(110, 120))], one, 0, extras=1)
    check_video("wrong_source_replacement_once", [video(file="wrong.mp4")], one, 0, attributed=1)
    check_video("source_evidence_survives_bad_movie", [video(movie=(30, 40))], one, 0, attributed=1)
    check_video("unrelated_extra", [video(movie=(30, 40), source=(300, 310))], one, 0, extras=1)
    for name, tags in (("wrong", ("reverse",)), ("extra", ("none", "rotation")),
                       ("several_wrong", ("reverse", "speed_change", "horizontal_flip")), ("unknown", ("缩放",))):
        check_video("label_" + name + "_once", [video(tags=tags)], one, 0, matched=0, attributed=1)
    tags_ref = [video("r", tags=("reverse", "speed_change", "window_translation"))]
    check_video("label_order_is_free", [video(tags=("window_translation", "speed_change", "reverse"))], tags_ref, 100)
    check_video("duplicate_label_invalidates_row",
                [video(tags=("window_translation", "speed_change", "reverse", "speed_change"))],
                tags_ref, 0, matched=0, attributed=1)
    check_video("blank_video_id_invalidates_row", [video(identifier=" ")], one, 0, matched=0, attributed=1)
    check_video("mixed_forward_reverse_complete_span_one_item", [video(tags=("speed_change", "reverse", "window_translation"))], tags_ref, 100)
    check_video("missing_one_tag_once", [video(tags=("reverse", "speed_change"))], tags_ref, 0, matched=0, attributed=1)
    check_video("non_english_labels_invalidate_row",
                [video(tags=("倒放", "变速", "窗口平移"))], tags_ref, 0, matched=0, attributed=1)
    for cell in ("", "not json", "[]", '[["none"]]', '[null]', '["未知"]', None):
        row = video(**{"change_labels": cell})
        assert not parsed([row])[0]["errors"]
        check_video("label_parse_" + repr(cell), [row], one, 0, matched=0, attributed=1)

    path = ((1, 1), (3, 2), (1, 1))
    for name, positions in (("reversed", tuple(reversed(((1, 1), (3, 2), (4, 4))))),
                            ("drop_return", path[:-1]), ("wrong_coordinate", ((1, 1), (2, 3), (1, 1))),
                            ("unordered_unique", ((3, 2), (1, 1))),
                            ("duplicate_stay", ((1, 1), (1, 1), (3, 2), (1, 1)))):
        check_video("position_hard_" + name, [video(positions=positions)], [video("r", positions=path)], 0, attributed=1)
    check_video("position_return_preserved", [video(positions=path)], [video("r", positions=path)], 100)
    for cell in ("", "[]", "[(1,1)]", "[[0,1]]", f"[[1,{scorer.GRID_SIZE + 1}]]", "[[true,1]]", "[[1.5,1]]", "[1,1]", "[[1,1,2]]"):
        check_video("invalid_position_" + cell, [video(**{"position_sequence": cell})], one, 0, attributed=1)
    check_video("mathematical_integer_coordinates", [video(position_sequence="[[1.0,1e0]]")], one, 100)
    check_video("ordinary_cross_screen_uses_one_top_left", [video(positions=((2, 2), (1, 3)))],
                [video("r", positions=((2, 2), (1, 3)))], 100)

    check_video("missing_exact", [missing()], [missing("r")], 100)
    check_video("missing_half", [missing(movie=(0, 5))], [missing("r")], 50)
    check_video("missing_below_floor", [missing(movie=(0, 4.999))], [missing("r")], 0, extras=1)
    check_video("false_missing", [missing()], one, 0, attributed=1)
    check_video("false_source", [video()], [missing("r")], 0, attributed=1)
    check_video("missing_wrong_position", [missing(positions=((2, 2),))], [missing("r")], 0, attributed=1)
    for field in ("source_interval", "change_labels"):
        for cell in ("[]", "[100,110]", '["none"]', "not json", None):
            check_video("missing_nonblank_" + field + "_" + repr(cell), [missing(**{field: cell})], [missing("r")], 0, attributed=1)

    check_video("duplicate_correct", [video(), video("q")], one, 50, matched=1, extras=1)
    check_video("triplicate_correct", [video(), video("q"), video("s")], one, F(100, 3), matched=1, extras=2)
    check_video("duplicate_conflicting_labels", [video(tags=("rotation",)), video("q")], one, 50, extras=1)
    check_video("duplicate_all_wrong_labels", [video(tags=("rotation",)), video("q", tags=("reverse",))], one, 0, attributed=1, extras=1)
    check_video("duplicate_wrong_source_once", [video(file="wrong"), video("q", file="wrong")], one, 0, attributed=1, extras=1)
    check_video("duplicate_missing", [missing(), missing("q")], [missing("r")], 50, extras=1)
    check_video("labels_epsilon_cannot_raise_score", [video(), video("q", source=(100.000001, 110.000001), tags=("rotation",))],
                one, 50, extras=1)
    check_video("fractional_frame_missing_items_remain_distinct", [missing(movie=(66, 72)), missing("q", movie=(66, 72))],
                [missing("r", movie=(66, 72)), missing("s", movie=(66, 71.958))], F(1993, 20), matched=2)

    short_long = [video("r", movie=(0, 5), source=(100, 105)), video("s", movie=(5, 25), source=(200, 220))]
    check_video("equal_weight_short_and_long", [short_long[0]], short_long, 50)
    check_video("wrong_item_increases_denominator", [short_long[0], video(movie=(5, 25), source=(200, 220), file="wrong")],
                short_long, F(100, 3), attributed=1)
    check_video("extra_appends_denominator", short_long + [video(movie=(50, 60), source=(300, 310))], short_long, F(200, 3), extras=1)
    check_video("fragments_never_join", [video(movie=(0, 5), source=(100, 105)), video("q", movie=(5, 10), source=(105, 110))],
                one, F(25, 2), matched=1, extras=1)
    check_video("merge_never_splits", [video(movie=(0, 20), source=(100, 120))],
                [video("r"), video("s", movie=(10, 20), source=(110, 120))], F(25, 2), matched=1)
    # A 125 ms source gap drops the merged interval below both source IoU thresholds.
    check_video("micro_cut_merge_one_slot_only", [video(movie=(0, 10), source=(100, 110.125))],
                [video("r", movie=(0, 5), source=(100, 105)), video("s", movie=(5, 10), source=(105.125, 110.125))],
                0, matched=0, attributed=0, extras=1)
    fake_refs = [video("r", source=(100, 110), positions=((1, 1),)),
                 video("s", source=(100.083, 110.083), positions=((1, 2),))]
    check_video("fake_cross_screen_two_independent_rows", fake_refs, fake_refs, 100, matched=2)
    check_video("fake_cross_screen_merge_only_one_half", [video()], fake_refs, 50, matched=1)
    check_video("fake_cross_screen_two_frame_time_not_a_gate", [video(), video("q", positions=((1, 2),))], fake_refs,
                (100 + 100 * F(9917, 10083)) / 2, matched=2)

    concurrent = [video("r"), video("s", file="source-02.mp4", source=(200, 210), positions=((1, 2),))]
    check_video("wrong_source_concurrent_exact_position", [video(file="source-02.mp4"), concurrent[1]],
                concurrent, F(100, 3), matched=1, attributed=1, extras=0)
    check_video("wrong_source_repeated_concurrent_position",
                [video(file="source-02.mp4"), video("q", file="source-02.mp4"), concurrent[1]],
                concurrent, 25, matched=1, attributed=1, extras=1)
    for end in (104.9, 105):
        check_video("source_floor_cannot_occupy_concurrent_B_" + str(end), [video(), video("q", source=(100, end))],
                    concurrent, F(100, 3), matched=1, attributed=0, extras=1)
    check_video("bad_position_duplicate_cannot_occupy_concurrent_B", [video(), video("q", positions=((4, 4),))],
                concurrent, F(100, 3), matched=1, attributed=0, extras=1)
    check_video("source_evidence_blocks_wrong_movie_target", [video(), video("q", movie=(20, 30), source=(100, 104.9))],
                [video("r"), video("s", movie=(20, 30), file="source-02.mp4", source=(200, 210))],
                F(100, 3), matched=1, attributed=0, extras=1)
    same_time = [video("r"), video("s", source=(102, 112))]
    error = video("q", movie=(30, 40), source=(97, 107))
    check_video("location_tie_still_counts_unmatched_row", [video(source=(101, 111)), error], same_time,
                F(300, 11), matched=1, extras=1)
    check_video("base_quality_before_extras", [video(source=(100, 111)), error], same_time,
                F(1000, 33), matched=1, attributed=0, extras=1)
    check_video("strongest_source_cannot_move_to_weaker", [video(), video("q", positions=((4, 4),))], same_time,
                F(100, 3), matched=1, attributed=0, extras=1)
    check_video("tied_source_error_is_unattributed", [video(source=(101, 111), positions=((4, 4),))], same_time,
                0, matched=0, attributed=0, extras=1)
    check_video("pure_time_ambiguity_not_remaining_slot", [video(movie=(40, 50)), video("q", movie=(2.5, 12.5), file="wrong"),
                                                          video("s", movie=(20, 30), source=(300, 310))],
                [video("r"), video("s", movie=(5, 15), source=(200, 210)), video("t", movie=(20, 30), source=(300, 310))],
                20, matched=1, attributed=1, extras=1)
    check_video("qualified_loser_cannot_be_error_elsewhere", [video(), video("q", source=(100, 109))],
                [video("r"), video("s", source=(200, 210))], F(100, 3), matched=1, attributed=0, extras=1)
    quality_refs = [video("r", movie=(0, 12), source=(100, 112)), video("s", movie=(4, 16), source=(96, 108))]
    quality = check_video("more_video_hits_before_higher_point_sum",
                          [quality_refs[0], video(movie=(0, 6), source=(100, 106))],
                          quality_refs, 25, matched=2)
    assert quality["reference_points_exact"] == ["25", "25"]
    check_video("equal_hit_count_uses_higher_point_sum",
                [video(), video("q", source=(100, 111))],
                [video("r"), video("s", source=(100, 111))], 100, matched=2)
    check_video("base_quality_preserves_two_useful_matches", [video(movie=(2.5, 12.5), source=(102.5, 112.5)), video("q")],
                [video("r"), video("s", movie=(5, 15), source=(105, 115))], 68, matched=2)
    check_video("same_location_disjoint_label_rows", [video(source=(101, 111)), video("q", source=(101, 111), tags=("rotation",))],
                [video("r"), video("s", source=(102, 112), tags=("rotation",))], F(900, 11), matched=2)
    check_video("one_label_row_cannot_serve_twice", [video(source=(101, 111)), video("q", source=(101, 111), tags=("未知",))],
                same_time, F(300, 11), matched=1, extras=1)
    check_video("same_location_third_row_is_extra", [video(source=(101, 111)), video("q", source=(101, 111), tags=("rotation",)),
                                                     video("t", source=(101, 111), tags=("未知",))],
                [video("r"), video("s", source=(102, 112), tags=("rotation",))], F(600, 11), matched=2, extras=1)
    check_video("correct_label_goes_to_highest_locked_base", [video(), video("q", tags=("未知",))],
                [video("r"), video("s", source=(100, 112))], F(100, 3), matched=1, extras=1)
    for cell in ("[0, NaN]", "[0, Infinity]", "[true,10]", "[1,1]", "[-1,2]", "[10,0]", "[0,0.0004]", "[[0,10]]"):
        check_video("invalid_movie_" + cell, [video(**{"edit_interval": cell})], one, 0, attributed=1)
    for cell in ("[[100,110]]", "[110,100]", "[100,100]", "[]"):
        check_video("invalid_source_" + cell, [video(**{"source_interval": cell})], one, 0, attributed=1)
    check_video("multi_source_string_not_split", [video(file='["source-01.mp4","source-02.mp4"]', **{"source_interval": "[[100,110],[200,210]]"})],
                one, 0, attributed=1)


def millisecond_controls():
    one = [video("r")]
    check_video("half_up_rounds_to_floor", [video(**{"edit_interval": "[0,4.9995]"})], one, 50, matched=1)
    check_video("below_half_rounds_below_floor", [video(**{"edit_interval": "[0,4.999499999999999999]"})], one, 0, attributed=1)
    check_video("reference_hidden_precision_removed", [video()],
                [video("r", **{"edit_interval": "[0.00049,10.00049]", "source_interval": "[100.00049,110.00049]"})], 100)
    row = parsed([video(**{"edit_interval": "[0.0005,10.0005]", "source_interval": "[100.000499,110.000499]"})])[0]
    assert row["movie"] == (1, 10001) and row["source"] == (100000, 110000)
    assert scorer.interval(scorer.load_json("[0.041666666666666667,0.125]")) == (42, 125)
    assert scorer.interval(scorer.load_json("[0,0.083333333333333333]")) == (0, 83)
    CONTROLS.append({"case": "integer_ms_half_up_and_two_frame_gaps", "result": "passed"})
    # Exact quality priority, only 1 ms apart, despite an extra row at the winner.
    refs = [video("r"), video("s", source=(102, 112))]
    check_video("exact_ms_base_priority_over_extra", [video(source=(100.999, 110.999)), video("q", movie=(30, 40), source=(97, 107))],
                refs, F(100, 3) * F(9001, 10999), matched=1, attributed=0, extras=1)


def extreme_number_controls():
    references = [video("r"), video("s", movie=(10, 20), source=(110, 120))]
    for field, value in (
        ("edit_interval", "[0,1e9999999999999999999]"),
        ("source_interval", "[100,1e1000000000]"),
        ("position_sequence", "[[1,1e9999999999999999999]]"),
        ("change_labels", "[1e9999999999999999999]"),
    ):
        rows = [video(**{field: value}), references[1]]
        result = check_video("invalid_exponent_" + field, rows, references, F(100, 3),
                             matched=1, attributed=1)
        assert result["rows"][1]["points"] == 100
    check_audio("invalid_audio_exponent", [audio(source_interval="[100,1e9999999999999999999]")],
                0, matched=0, attributed=1)
    check_video("tiny_start_rounds_to_zero", [video(edit_interval="[1e-1000000000,10]")],
                [video("r")], 100, matched=1)


def audio_controls():
    check_audio("audio_exact_own_ids", [audio("any-number")], 100, matched=1)
    check_audio("empty_audio", [], 0, matched=0)
    check_audio("audio_movie_half", [audio(movie=(0, 1.5))], 50)
    check_audio("audio_source_half", [audio(source=(100, 101.5))], 50)
    check_audio("audio_both_half", [audio(movie=(0, 1.5), source=(100, 101.5))], 25)
    check_audio("audio_movie_below", [audio(movie=(0, 1.499))], 0, attributed=1)
    check_audio("audio_source_below", [audio(source=(100, 101.499))], 0, attributed=1)
    check_audio("audio_rounds_to_threshold", [audio(**{"edit_interval": "[0,1.4995]"})], 50)
    check_audio("audio_wrong_file", [audio(file="source-02.mp4")], 0, attributed=1)
    check_audio("audio_no_missing_marker", [audio(file="no_source")], 0, attributed=1)
    check_audio("audio_unknown_link", [audio(link="not-there")], 0, attributed=1)
    check_audio("audio_blank_link", [audio(link="")], 0, attributed=1)
    check_audio("missing_video_id_invalidates_row_and_link", [audio(link="")], 0,
                videos=[video("")], video_expected=0, attributed=1)
    check_audio("audio_video_bad_labels_still_scores_full", [audio()], 100,
                videos=[video(tags=("reverse", "speed_change"))], video_expected=0, matched=1)
    check_audio("audio_video_partial_score_not_reapplied", [audio()], 100,
                videos=[video(movie=(0, 5), source=(100, 105))], video_expected=25, matched=1)
    check_audio("audio_no_additional_submission_cooccurrence_gate", [audio()], 100,
                videos=[video(movie=(5, 10))], video_expected=50, matched=1)
    check_audio("audio_video_position_failure_blocks", [audio()], 0,
                videos=[video(positions=((4, 4),))], video_expected=0, attributed=1)
    check_audio("audio_video_wrong_source_blocks", [audio()], 0,
                videos=[video(file="source-02.mp4")], video_expected=0, attributed=1)
    check_audio("audio_video_below_floor_blocks", [audio()], 0,
                videos=[video(source=(100, 104.999))], video_expected=0, attributed=1)
    check_audio("audio_missing_video_blocks", [audio()], 0, videos=[], video_expected=0, attributed=1)
    two_v = [video("p"), video("q", file="source-02.mp4", source=(300, 310), positions=((1, 2),))]
    two_r = [video("r"), video("s", file="source-02.mp4", source=(300, 310), positions=((1, 2),))]
    check_audio("audio_wrong_but_scored_video_link", [audio(link="q")], 0,
                videos=two_v, reference_videos=two_r, attributed=1)
    check_audio("duplicate_video_ids_invalidate_rows_and_links", [audio()], 0,
                videos=[video("p"), video("p", file="source-02.mp4", source=(300, 310), positions=((1, 2),))],
                reference_videos=two_r, video_expected=0, attributed=1)
    check_audio("duplicate_video_id_only_related_audio_fails", [audio(), audio("b", movie=(3, 6), source=(403, 406), file="source-03.mp4", link="q")], F(100, 3),
                videos=[video("p"), video("p", file="source-02.mp4", source=(300, 310), positions=((1, 2),)),
                        video("q", file="source-03.mp4", source=(400, 410), positions=((1, 3),))],
                reference_videos=two_r + [video("t", file="source-03.mp4", source=(400, 410), positions=((1, 3),))],
                references=[audio(link="r"), audio("b", movie=(3, 6), source=(403, 406), file="source-03.mp4", link="t")],
                video_expected=20, matched=1, attributed=1)
    check_audio("missing_audio_has_no_video_dependency", [missing_audio()], 100,
                videos=[], references=[missing_audio("r")], video_expected=0, matched=1)
    check_audio("missing_audio_half_iou", [missing_audio(movie=(0,1.5))], 50,
                references=[missing_audio("r")], matched=1)
    check_audio("missing_audio_requires_blank_source", [missing_audio(**{"source_interval": "[200,203]"})], 0,
                references=[missing_audio("r")], attributed=1)
    check_audio("missing_audio_requires_blank_link", [missing_audio(**{"linked_video_segment_id": "p"})], 0,
                references=[missing_audio("r")], attributed=1)
    check_audio("missing_audio_cannot_take_a_normal_audio_slot", [missing_audio()], 0, attributed=1)
    overlap = [audio(link="r"), audio("b", movie=(2,5), source=(104,107), link="r")]
    check_audio("overlap_both_independent", [audio(), audio("b", movie=(2,5), source=(104,107))], 100,
                references=overlap, matched=2)
    check_audio("overlap_merged_row_matches_at_most_one", [audio(movie=(0,5))], 30,
                references=overlap, matched=1)
    check_video("fourth_row_and_column", [video(positions=((4,4),(1,4)))],
                [video("r", positions=((4,4),(1,4)))], 100)
    check_video("fifth_position_rejected", [video(positions=((5,4),))],
                [video("r", positions=((4,4),))], 0, attributed=1)
    check_audio("audio_not_scaled_or_reversed_with_video", [audio(source=(107, 110))], 100,
                videos=[video(tags=("speed_change", "reverse"))], reference_videos=[video("r", tags=("speed_change", "reverse"))],
                references=[audio(source=(107, 110), link="r")])
    check_audio("duplicate_audio_adds_denominator", [audio(), audio("b")], 50, matched=1, extras=1)
    check_audio("duplicate_audio_ids_invalidate_both_rows",
                [audio("same"), audio("same", movie=(3, 6), source=(104, 107))], 0,
                references=[audio("x", link="r"), audio("y", movie=(3, 6), source=(104, 107), link="r")],
                matched=0, attributed=2)
    check_audio("blank_audio_id_invalidates_row", [audio(identifier=" ")], 0, matched=0, attributed=1)
    check_audio("audio_wrong_replacement_increases_denominator", [audio(file="wrong"), audio("b", movie=(3, 6), source=(104, 107))], F(100, 3),
                references=[audio(link="r"), audio("b", movie=(3, 6), source=(104, 107), link="r")], matched=1, attributed=1)
    check_audio("audio_unrelated_extra", [audio(), audio("b", movie=(50, 53), source=(107, 110))], 50, matched=1, extras=1)
    check_audio("audio_fragments_not_joined", [audio(movie=(0, 1.5), source=(100, 101.5)),
                                             audio("b", movie=(1.5, 3), source=(101.5, 103))], F(25, 2), matched=1, extras=1)
    check_audio("audio_merge_not_split", [audio(movie=(0, 6), source=(100, 106))], F(25, 2),
                references=[audio(link="r"), audio("b", movie=(3, 6), source=(103, 106), link="r")], matched=1)
    for end in (101.499, 101.5):
        check_audio("audio_source_evidence_cannot_fill_other_slot_" + str(end), [audio(), audio("b", source=(100, end))],
                    F(100, 3), references=[audio(link="r"), audio("c", movie=(3, 6), source=(104, 107), link="r")],
                    matched=1, attributed=0, extras=1)
    check_audio("audio_bad_link_duplicate_cannot_fill_other_slot", [audio(), audio("b", link="wrong")],
                F(100, 3), references=[audio(link="r"), audio("c", movie=(3, 6), source=(104, 107), link="r")],
                matched=1, attributed=0, extras=1)
    score = check_audio("more_audio_hits_before_higher_point_sum",
                        [audio(movie=(0, 12), source=(100, 112)),
                         audio("b", movie=(0, 6), source=(100, 106))], 25,
                        references=[audio(link="r", movie=(0, 12), source=(100, 112)),
                                    audio("b", link="r", movie=(4, 16), source=(96, 108))],
                        videos=[video(source=(96, 112))], reference_videos=[video("r", source=(96, 112))],
                        matched=2)
    assert score["audio"]["reference_points_exact"] == ["25", "25"]
    check_audio("picture_link_uses_maximum_hits",
                [audio(link="p")], 100,
                videos=[video(movie=(0, 12), source=(100, 112)),
                        video("q", movie=(0, 6), source=(100, 106))],
                references=[audio(link="s")],
                reference_videos=[video("r", movie=(0, 12), source=(100, 112)),
                                  video("s", movie=(4, 16), source=(96, 108))],
                video_expected=25, matched=1)
    check_audio("audio_reused_source_distinguished_by_movie_time", [audio(), audio("b", movie=(3, 6))], 100,
                references=[audio(link="r"), audio("c", movie=(3, 6), link="r")], matched=2)
    for field, cell in (("edit_interval", "[true,3]"), ("source_interval", "[[200,203]]"),
                        ("source_file", '["source-01.mp4"]')):
        check_audio("audio_malformed_" + field, [audio(**{field: cell})], 0, attributed=1)
    check_audio("extra_video_row_and_audio_row_have_separate_denominators",
                [audio(), audio("b", movie=(50, 53), source=(107, 110))], 50,
                videos=[video(), video("q", movie=(50, 60), source=(500, 510))], video_expected=50,
                matched=1, extras=1)
    # Full 40-use denominator, including eight independent missing-source sounds.
    rv = [video("r", movie=(0, 120), source=(100, 220)), missing("s", movie=(0, 120), positions=((1, 2),))]
    pv = [video("p", movie=(0, 120), source=(100, 220)), missing("q", movie=(0, 120), positions=((1, 2),))]
    ra = [missing_audio(str(i), movie=(i*3,i*3+3)) if i < 8
          else audio(str(i), movie=(i * 3, i * 3 + 3), source=(100 + i * 3, 103 + i * 3), link="r")
          for i in range(40)]
    pa = [dict(row, **{"linked_video_segment_id": "" if i < 8 else "p"}) for i, row in enumerate(ra)]
    check_audio("forty_audio_eight_missing_sources", pa, 100, videos=pv, references=ra, reference_videos=rv, matched=40)
    check_audio("forty_audio_plus_one_extra", pa + [audio("extra", movie=(119.5, 120), source=(900, 903))], F(4000, 41),
                videos=pv, references=ra, reference_videos=rv, matched=40, extras=1)



def delivery_boundary_controls():
    delivery = json.loads((HERE / "contract.json").read_text(encoding="utf-8"))["delivery"]
    for name, fields in (("submission_video.csv", scorer.VIDEO_FIELDS),
                         ("submission_audio.csv", scorer.AUDIO_FIELDS)):
        template = HERE / delivery["csv_templates"][name]
        with template.open(encoding="utf-8-sig", newline="") as stream:
            assert next(csv.reader(stream)) == delivery["csv_headers"][name] == fields
    CONTROLS.append({"case": "template_contract_and_scorer_headers", "result": "passed"})

    references = [video("r"), video("s", movie=(10, 20), source=(110, 120))]
    check_video("space_significant_in_segment_ids",
                [video("p"), video("p ", movie=(10, 20), source=(110, 120))],
                references, 100, matched=2)
    check_audio("link_with_exact_spaces", [audio(link="p ")], 100, videos=[video("p ")])
    check_audio("link_is_not_whitespace_trimmed", [audio(link="p")], 0,
                videos=[video("p ")], attributed=1)
    check_audio("whitespace_distinguishes_audio_ids",
                [audio("a"), audio("a ", movie=(3, 6), source=(103, 106))], 100,
                references=[audio(link="r"), audio("r2", link="r", movie=(3, 6), source=(103, 106))],
                matched=2)

    for kind, make_row in (("video", video), ("audio", audio)):
        for field, limit in (("edit_interval", scorer.EDIT_DURATION_MS),
                             ("source_interval", scorer.SOURCE_DURATIONS_MS["source-01.mp4"])):
            # Raw end times on either side of the half-millisecond boundary.
            for extra_digit, invalid in (("4", False), ("5", True)):
                start = f"{limit // 1000 - 1}.{limit % 1000:03d}"
                end = f"{limit // 1000}.{limit % 1000:03d}{extra_digit}"
                row = parsed([make_row(**{field: f"[{start},{end}]"})], kind)[0]
                assert bool(row["errors"]) == invalid, (kind, field, row)
    CONTROLS.append({"case": "both_ledgers_enforce_millisecond_media_ends", "result": "passed"})


def local_audio_controls():
    refs = [video("r", positions=((1, 1), (2, 1), (3, 1)))]
    sounds = [audio(link="r", movie=(50, 53), source=(106, 109))]
    submitted_sound = [audio(movie=(50, 53), source=(106, 109))]
    windows = {"a": [[6000, 9000, 2, 1]]}
    for picture, expected_video, expected_audio in (
        (video(positions=((4, 1), (2, 1), (3, 1))), 0, 100),
        (video(positions=((1, 1), (4, 1), (3, 1))), 0, 0),
        (video(movie=(0, 6), positions=((1, 1), (2, 1), (3, 1))), 60, 0),
        (video(source=(100, 106), positions=((1, 1), (2, 1), (3, 1))), 60, 0),
    ):
        result = combined([picture], submitted_sound, refs, sounds, picture_windows=windows)
        assert result["video"]["score"] == expected_video and result["audio"]["score"] == expected_audio, result
    CONTROLS.append({"case": "local_picture_position_and_coverage", "result": "passed"})


def linked_picture_source_coverage():
    ground_truth = HERE / "ground_truth"
    video = scorer.read_csv(ground_truth / "reference_video.csv", "video", reference=True)
    audio = scorer.read_csv(ground_truth / "reference_audio.csv", "audio", reference=True)
    with (ground_truth / "reference_video.csv").open(encoding="utf-8", newline="") as stream:
        mutated = list(csv.DictReader(stream))
    picture = next(row for row in mutated if row["video_segment_id"] == "V067")
    picture["source_interval"] = "[414.345,421.572]"
    result = scorer.score(parsed(mutated), audio, video, audio)
    sound = next(row for row in result["audio"]["rows"] if row["submission_id"] == "A007")
    assert sound["points"] == 0, sound
    assert result["audio"]["matched_rows"] == 39, result["audio"]
    CONTROLS.append({"case": "linked_picture_source_coverage", "audio_id": "A007",
                     "row_points": sound["points"], "audio_score": result["audio"]["score"]})


def table_signature(result):
    return tuple(result[k] for k in ("score_exact", "matched_rows", "attributed_error_rows", "extra_rows",
                                    "denominator", "points_sum_exact"))


def video_location_links(result, predictions, references):
    p, r = parsed(predictions), parsed(references)
    return sorted((p[d["submission_row"] - 2]["key"], r[d["reference_row"] - 2]["key"], d["status"])
                  for d in result["rows"] if d["reference_row"] is not None)


def permutation_controls():
    fixtures = [
        ([video(source=(101, 111)), video("q", movie=(30, 40), source=(97, 107))], [video("r"), video("s", source=(102, 112))]),
        ([video(), video("q", source=(100, 104.9))], [video("r"), video("s", file="source-02.mp4", source=(200, 210))]),
        ([video(source=(101, 111)), video("q", source=(101, 111), tags=("rotation",))],
         [video("r"), video("s", source=(102, 112), tags=("rotation",))]),
        ([missing(movie=(66, 72)), missing("q", movie=(66, 72))],
         [missing("r", movie=(66, 72)), missing("s", movie=(66, 71.958))]),
    ]
    checks = 0
    for preds, refs in fixtures:
        initial = scorer.score_video(parsed(preds), parsed(refs))
        signature = table_signature(initial), video_location_links(initial, preds, refs)
        for pp, rr in itertools.product(itertools.permutations(preds), itertools.permutations(refs)):
            result = scorer.score_video(parsed(pp), parsed(rr))
            assert (table_signature(result), video_location_links(result, pp, rr)) == signature
            checks += 1
    CONTROLS.append({"case": "video_row_permutations", "checks": checks, "result": "passed"})

    # Exhaust both tables and references, including identical video locations
    # distinguished solely by their attached audio content, not ID spelling.
    scenarios = [
        ([video(), video("q", file="source-02.mp4", source=(300, 310), positions=((1, 2),))],
         [audio(link="p"), audio("b", movie=(3, 6), source=(300, 303), file="source-02.mp4", link="q")],
         [video("r"), video("s", file="source-02.mp4", source=(300, 310), positions=((1, 2),))],
         [audio(link="r"), audio("b", movie=(3, 6), source=(300, 303), file="source-02.mp4", link="s")]),
        ([video(), video("q")], [audio(link="q")], [video("r")], [audio(link="r")]),
        ([video(), video("q")], [audio(link="p"), audio("b", movie=(3, 6), source=(104, 107), link="q")],
         [video("r"), video("s", source=(100, 112))],
         [audio(link="r"), audio("b", movie=(3, 6), source=(104, 107), link="s")]),
    ]
    relation_checks = 0
    for scenario in scenarios:
        baseline = combined(*scenario)
        expected = baseline["score_exact"], table_signature(baseline["video"]), table_signature(baseline["audio"])
        for orders in itertools.product(*(list(itertools.permutations(rows)) for rows in scenario)):
            for rename in (False, True):
                pv, pa, rv, ra = copy.deepcopy(orders)
                if rename:
                    # Reverse lexical order and rename both namespaces independently.
                    for vv, aa, prefix in ((pv, pa, "submit-"), (rv, ra, "private-")):
                        mapping = {row["video_segment_id"]: prefix + str(90 - i) for i, row in enumerate(vv)}
                        for row in vv:
                            row["video_segment_id"] = mapping[row["video_segment_id"]]
                        for i, row in enumerate(aa):
                            row["linked_video_segment_id"] = mapping[row["linked_video_segment_id"]]
                            row["audio_segment_id"] = prefix + "audio-" + str(90 - i)
                result = combined(pv, pa, rv, ra)
                actual = result["score_exact"], table_signature(result["video"]), table_signature(result["audio"])
                assert actual == expected, (scenario, orders, rename, result, baseline)
                relation_checks += 1
    CONTROLS.append({"case": "both_tables_reordered_and_consistently_renamed", "checks": relation_checks, "result": "passed"})
    return checks, relation_checks


def write_csv(path, rows, kind):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=scorer.VIDEO_FIELDS if kind == "video" else scorer.AUDIO_FIELDS,
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def cli_controls():
    fixture = HERE / "calibration_samples/fixtures"
    with tempfile.TemporaryDirectory(prefix="wall-source-score-") as temporary:
        directory = Path(temporary)
        output = directory / "score.json"
        command = [sys.executable, "-B", str(HERE / "score.py"),
                   "--video", str(fixture / "submission_video.csv"), "--audio", str(fixture / "submission_audio.csv"),
                   "--reference-video", str(fixture / "reference_video.csv"),
                   "--reference-audio", str(fixture / "reference_audio.csv"), "--output", str(output)]
        completed = subprocess.run(command, check=True, capture_output=True, text=True)
        result = json.loads(output.read_text())
        assert result["score_exact"] == "100", result
        assert json.loads(completed.stdout)["score_exact"] == "100"
        CONTROLS.append({"case": "csv_cli_positive_independent_fixtures", "score_exact": "100"})
        command[command.index("--video") + 1] = str(fixture / "negative_video.csv")
        command[command.index("--audio") + 1] = str(fixture / "negative_audio.csv")
        subprocess.run(command, check=True, capture_output=True, text=True)
        result = json.loads(output.read_text())
        assert result["video"]["score_exact"] == "200/7" and result["audio"]["score_exact"] == "100/7", result
        assert result["score_exact"] == "170/7", result
        CONTROLS.append({"case": "csv_cli_negative_independent_fixtures", "video_exact": "200/7", "audio_exact": "100/7", "score_exact": "170/7"})

        for kind, defect, content in (
            ("video", "bad_header", b"edit_interval,video_segment_id\nwrong,video\n"),
            ("audio", "bad_header", "audio_segment_id,edit_interval\nwrong,\n".encode("utf-8")),
            ("audio", "unreadable", b"\xff\n"),
            ("audio", "missing", None),
        ):
            bad = directory / f"{kind}_{defect}.csv"
            if content is not None:
                bad.write_bytes(content)
            cmd = command.copy()
            for table in ("video", "audio"):
                path = bad if table == kind else fixture / f"submission_{table}.csv"
                cmd[cmd.index("--" + table) + 1] = str(path)
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            result = json.loads(output.read_text())
            assert result["score"] == 0 and result["score_exact"] == "0", result
            assert "submission_error" in result[kind], result
            CONTROLS.append({"case": f"csv_cli_{kind}_{defect}", "score_exact": "0"})

        # A malformed row does not discard the next valid row.
        pv = directory / "pv.csv"
        pa = directory / "pa.csv"
        rv = directory / "rv.csv"
        ra = directory / "ra.csv"
        write_csv(pv, [video(**{"edit_interval": "[true,10]"}), video("q", movie=(10, 20), source=(300, 310))], "video")
        write_csv(rv, [video("r"), video("s", movie=(10, 20), source=(300, 310))], "video")
        write_csv(pa, [audio(link="q", movie=(10, 13), source=(300, 303))], "audio")
        write_csv(ra, [audio(link="s", movie=(10, 13), source=(300, 303))], "audio")
        (directory / scorer.WINDOWS_FILENAME).write_text(json.dumps({"a": [[10000, 13000, 1, 1]]}))
        cmd = [sys.executable, "-B", str(HERE / "score.py"), "--video", str(pv), "--audio", str(pa),
               "--reference-video", str(rv), "--reference-audio", str(ra), "--output", str(output)]
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        result = json.loads(output.read_text())
        assert result["video"]["score_exact"] == "100/3" and result["audio"]["score_exact"] == "100"
        CONTROLS.append({"case": "csv_cli_bad_row_retains_next_row", "score_exact": result["score_exact"]})

        # Bad references must fail as evaluation errors, not produce a score.
        write_csv(rv, [video("r", tags=("未知",))], "video")
        failed = subprocess.run(cmd, capture_output=True, text=True)
        assert failed.returncode == 2 and "Reference error" in failed.stderr
        CONTROLS.append({"case": "csv_cli_invalid_reference_is_evaluation_error", "exit_code": 2})


def static_shot_controls():
    with (HERE / "ground_truth/reference_video.csv").open(encoding="utf-8", newline="") as stream:
        reference = next(row for row in csv.DictReader(stream) if row["video_segment_id"] == "V062")
    for name, proposal, expected, matched in (
        ("first", {"source_interval": "[1141.467,1158.267]"}, 100, 1),
        ("middle", {"source_interval": "[1220,1236.8]"}, 100, 1),
        ("last", {"source_interval": "[1286.333,1303.133]"}, 100, 1),
        ("before_start", {"source_interval": "[1137.267,1154.067]"}, F(60), 1),
        ("wrong_duration", {"source_interval": "[1220,1232.6]"}, F(75), 1),
        ("disjoint", {"source_interval": "[1100,1116.8]"}, 0, 0),
        ("wrong_file", {"source_file": "source-01.mp4"}, 0, 0),
        ("no_source", {"source_file": "no_source", "source_interval": "", "change_labels": ""}, 0, 0),
    ):
        result = check_video(f"V062_{name}", [{**reference, **proposal}], [reference],
                             expected, matched=matched)
        if matched:
            assert result["rows"][0]["source_iou"] == float(expected / 100), result


def reference_controls():
    bad_cases = [
        ([video("r"), video("r", movie=(10, 20))], [audio(link="r")]),
        ([video("")], [audio(link="")]),
        ([video("r"), video("s", tags=("rotation",))], [audio(link="r")]),
        ([video("r")], [audio(link="not-found")]),
        ([missing("r")], [audio(link="r")]),
        ([video("r")], [audio(link="r"), audio("b", link="r")]),
    ]
    for i, (rv, ra) in enumerate(bad_cases):
        try:
            combined([], [], rv, ra)
        except ValueError:
            CONTROLS.append({"case": "invalid_reference_" + str(i), "result": "rejected"})
        else:
            raise AssertionError(("invalid_reference_accepted", i))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    video_controls()
    millisecond_controls()
    extreme_number_controls()
    audio_controls()
    delivery_boundary_controls()
    local_audio_controls()
    linked_picture_source_coverage()
    video_orders, relation_orders = permutation_controls()
    cli_controls()
    reference_controls()
    static_shot_controls()
    files = [HERE / "score.py", HERE / "check_score.py", HERE / "rubric.yaml", HERE / "contract.json"]
    files += sorted((HERE.parent / "environment/materials").glob("*_template.csv"))
    files += [HERE / "ground_truth" / name
              for name in ("reference_video.csv", "reference_audio.csv", scorer.WINDOWS_FILENAME)]
    files += sorted((HERE / "calibration_samples/fixtures").iterdir())
    report = {"status": "passed", "passed_controls": len(CONTROLS),
              "video_order_and_label_checks": video_orders, "relation_order_and_rename_checks": relation_orders,
              "python_version": sys.version.split()[0], "controls": CONTROLS,
              "sha256": {str(path.relative_to(HERE.parent)): hashlib.sha256(path.read_bytes()).hexdigest() for path in files},
              "scope": "Independently constructed positive and negative cases, actual CSV/CLI execution, row permutations and consistent ID renaming."}
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in {"controls", "sha256"}}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
