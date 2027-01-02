"""Read organizer media metadata independently of packaging manifest shape."""
import math


def source_durations(materials, probe):
    result = {}
    for recording in ("A", "B", "C"):
        path = materials / "input" / (recording + ".mp4")
        if not path.is_file():
            raise RuntimeError(f"Missing organizer source: {path.name}")
        try:
            info = probe(path)
            duration = float(info["format"]["duration"])
            if not math.isfinite(duration) or duration <= 0:
                raise ValueError("nonpositive or nonfinite duration")
            streams = {row.get("codec_type") for row in info["streams"]}
            if not {"video", "audio"} <= streams:
                raise ValueError("source must contain video and audio")
        except Exception as exc:
            raise RuntimeError(f"Cannot inspect organizer source {path.name}: {exc}") from exc
        result[recording] = duration
    return result
