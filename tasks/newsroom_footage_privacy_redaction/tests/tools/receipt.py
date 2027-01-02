"""Expose the common verifier fields and retain the replay and resumption records."""

AXES = ("axis1_faces", "axis2_text", "axis3_audio", "axis4_audit", "axis5_fidelity")


def format_receipt(result):
    if result["status"] == "evaluation_error":
        return result

    metrics = {}
    details = {}
    if result["status"] == "scored":
        summary = result["aggregation"]
        scenes = result["scenes"]
        metrics = {
            "development_score": scenes["dev_field"]["total"],
            "heldout_mean": summary["mean"],
            "lowest_two_mean": summary["bottom_mean"],
        }
        details = {
            "recordings": {
                name: {key: row[key] for key in ("valid", "total", *AXES) if key in row}
                for name, row in scenes.items()
            },
            "bottom_two": summary["bottom_two"],
            "weights": summary["weights"],
        }
    else:
        details = {key: result[key] for key in ("static_audit", "audit_validation_error",
                                                  "development_replay") if key in result}

    # Older replay collectors also read scenes, aggregation and evidence at the top level.
    fields = {key: result[key] for key in ("task_id", "status", "score", "hard_gates")}
    return {**fields, "metrics": metrics, "details": details, **result}
