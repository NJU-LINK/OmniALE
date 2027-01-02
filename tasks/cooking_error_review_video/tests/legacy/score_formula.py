def apply_total(grade):
    """Add bounded content and quality awards; preserve delivery and unresolved states."""
    if not grade["delivery_pass"] or "content_85" not in grade:
        return grade.copy()
    content = grade["content_85"]
    quality = grade["quality_15"]
    unresolved = grade.get("unresolved_quality_points", 0)
    result = grade.copy()
    result.pop("quality_factor", None)
    result.update(score_formula="content_85 + quality_15",
                  score=content + quality if not unresolved else None,
                  score_interval=[content + quality, content + quality + unresolved])
    return result
