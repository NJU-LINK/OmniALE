"""Prepare anonymous audio questions and collect independent listening decisions."""

import argparse
import base64
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

MODEL = "gemini-helium"
PROMPTS = Path(__file__).resolve().parent / "judge_prompts"
QUESTIONS = json.loads((PROMPTS / "questions.json").read_text(encoding="utf-8"))
TEMPLATE = (PROMPTS / "listening.txt").read_text(encoding="utf-8").strip()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def prompt(question):
    options = "\n".join(f"{k}. {v}" for k, v in question["options"].items())
    return TEMPLATE.replace("{options}", options)


def identity(movie_hash):
    spec = json.dumps([TEMPLATE, QUESTIONS], ensure_ascii=False)
    return {"movie_sha256": movie_hash, "model": MODEL, "questions_sha256": digest(spec.encode())}


def prepare(movie, folder):
    pcm = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(movie),
            "-map",
            "0:a:0",
            "-t",
            "7",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-f",
            "s16le",
            "-",
        ]
    )
    if len(pcm) != 7 * 48000 * 4:
        raise ValueError("Expected seven seconds of stereo audio")
    folder.mkdir(parents=True, exist_ok=False)
    manifest = identity(digest(movie.read_bytes()))
    manifest["clips"] = {}
    for q in QUESTIONS:
        start, end = [round(t * 48000) * 4 for t in q["window_s"]]
        buf = io.BytesIO()
        with wave.open(buf, "wb") as stream:
            stream.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
            stream.writeframes(pcm[start:end])
        data = buf.getvalue()
        (folder / (q["id"] + ".wav")).write_bytes(data)
        manifest["clips"][q["id"]] = digest(data)
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def grade(review, movie_hash, *, partial=False):
    if any(review.get(k) != v for k, v in identity(movie_hash).items()):
        raise ValueError("Review does not match this film, model or question set")
    choices = review["choices"]
    if (
        not isinstance(choices, dict)
        or not set(choices) <= {q["id"] for q in QUESTIONS}
        or (not partial and len(choices) != len(QUESTIONS))
    ):
        raise ValueError("Expected six distinct answers")
    scores = {}
    for q in QUESTIONS:
        if partial and q["id"] not in choices:
            continue
        choice = choices[q["id"]]
        if not isinstance(choice, str) or choice not in q["options"]:
            if partial:
                continue
            raise ValueError("Invalid choice")
        scores[q["id"]] = int(choice == q["target"])
    return scores


def load_judge():
    common = Path(__file__).resolve().parents[3] / "evaluation" / "common"
    sys.path.insert(0, str(common))
    import helium_review as helium

    key, base_url, auth = helium.resolve_api_config()
    if not key:
        raise ValueError("Set GEMINI_API_KEY for mech listening")
    url = helium.endpoint(base_url)
    endpoint = urlsplit(url)
    host = (endpoint.hostname or "").encode("idna").decode("ascii").rstrip(".").lower()
    if (
        "%" in endpoint.netloc
        or not endpoint.path.endswith(f"/models/{MODEL}:generateContent")
        or any(host == domain or host.endswith("." + domain)
               for domain in ("dashscope.aliyuncs.com",))
    ):
        raise ValueError("Expected a native Gemini Helium generateContent endpoint")
    credentials = {"Authorization": "Bearer " + key} if auth == "bearer" else {"x-goog-api-key": key}
    opener = build_opener(ProxyHandler({}), helium.NoRedirect())

    def judge(prompt_text, clip):
        audio = {"mimeType": "audio/wav", "data": base64.b64encode(clip).decode("ascii")}
        body = helium.json_bytes({
            "contents": [{"role": "user", "parts": [{"inlineData": audio}, {"text": prompt_text}]}],
            "generationConfig": {
                "thinkingConfig": {"thinkingLevel": "HIGH"},
                "temperature": 0,
                "candidateCount": 1,
                "responseMimeType": "application/json",
            },
        })
        request = Request(url, data=body, headers={"Content-Type": "application/json", **credentials})
        with opener.open(request, timeout=300) as response:
            answer, reported_model = helium.verdict(response.read())
        if reported_model != MODEL:
            raise ValueError("Unexpected modelVersion in Gemini response")
        return answer

    return judge


def ask(q, clip, judge):
    answer = judge(prompt(q), clip)
    if not isinstance(answer, dict) or set(answer) != {"choice"}:
        raise ValueError("Expected one choice from A through D")
    choice = answer["choice"]
    if not isinstance(choice, str) or choice not in q["options"]:
        raise ValueError("Expected one choice from A through D")
    return choice


def save(path, data):
    """Publish a complete snapshot even when the process is interrupted."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(json.dumps(data, indent=2, allow_nan=False).encode())
    tmp.replace(path)


def collect(review, clips, judge, path):
    if path.exists():
        previous = json.loads(path.read_text(encoding="utf-8"))
        valid = grade(previous, review["movie_sha256"], partial=True)
        review["choices"] = {k: previous["choices"][k] for k in valid}
    else:
        review["choices"] = {}
    save(path, review)
    for q in QUESTIONS:
        name = q["id"]
        if name in review["choices"]:
            continue
        try:
            choice = ask(q, clips[name], judge)
        except (OSError, RuntimeError, ValueError) as error:
            print(f"{name}: {error}", file=sys.stderr)
            continue
        review["choices"][name] = choice
        save(path, review)
    return len(review["choices"]) == len(QUESTIONS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clips", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((args.clips / "manifest.json").read_text(encoding="utf-8"))
    review = identity(manifest["movie_sha256"])
    if any(manifest[k] != v for k, v in review.items()):
        raise ValueError("Incompatible question set")
    clips = {}
    for q in QUESTIONS:
        path = args.clips / (q["id"] + ".wav")
        if path.is_symlink() or path.stat().st_size > 400000:
            raise ValueError("Invalid clip")
        clip = path.read_bytes()
        if digest(clip) != manifest["clips"][q["id"]]:
            raise ValueError("Clip checksum mismatch")
        clips[q["id"]] = clip
    try:
        judge = load_judge()
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    if not collect(review, clips, judge, args.output):
        print("Saved available answers. Unanswered questions score zero.")


if __name__ == "__main__":
    main()
