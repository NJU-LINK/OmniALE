#!/usr/bin/env python3
"""Portable judge client for OmniALE evaluators.

Gemini Helium only. See README.md for host configuration.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import mimetypes
import os
import re
import time
import urllib.error
from urllib.parse import urlsplit
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_MODEL = "gemini-helium"


def _load_cfg(*, fallback_api_key: str = "", fallback_endpoint: str = "", allow_stream: bool = False) -> dict[str, str]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
    endpoint = os.environ.get("GEMINI_ENDPOINT", "").strip()

    cfg_env = os.environ.get("GEMINI_API_CONFIG", "").strip()
    cfg_path = Path(cfg_env) if cfg_env else (Path.home() / ".gemini/gemini_helium.json")
    if (not api_key or not endpoint) and cfg_path.is_file():
        d = json.loads(cfg_path.read_text(encoding="utf-8"))
        api_key = api_key or str(d.get("api_key", "")).strip()
        model = os.environ.get("GEMINI_MODEL", "").strip() or str(d.get("model", model)).strip()
        endpoint = endpoint or str(d.get("endpoint", "")).strip()

    if (model != DEFAULT_MODEL or os.getenv("OMNIALE_JUDGE_BACKEND", "gemini").strip().lower() != "gemini"
            or os.getenv("GEMINI_THINKING_LEVEL", "HIGH").strip() != "HIGH"):
        raise ValueError("Expected Gemini Helium with HIGH thinking level")
    endpoint = endpoint or fallback_endpoint.strip()
    path = urlsplit(endpoint).path
    methods = ("generateContent", "streamGenerateContent") if allow_stream else ("generateContent",)
    if "/models/" in path and not path.endswith(tuple(f"/models/{DEFAULT_MODEL}:{method}" for method in methods)):
        raise ValueError("Unexpected model in Gemini endpoint")
    api_key = api_key or fallback_api_key.strip()
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY environment variable is not set (and no valid GEMINI_API_CONFIG file found)."
        )
    if not endpoint:
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    return {"model": model, "endpoint": endpoint, "api_key": api_key}


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _strict_json(text: str | bytes) -> Any:
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate key in Gemini response")
            result[key] = value
        return result

    def finite(token):
        value = float(token)
        if not math.isfinite(value):
            raise ValueError("Non-finite value in Gemini response")
        return value

    return json.loads(text, object_pairs_hook=unique, parse_constant=finite, parse_float=finite)


def extract_json(text: str) -> Any:
    # Never salvage a valid inner object from a truncated or ambiguous answer.
    s = text.strip()
    if s.startswith('```'):
        m = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", s, flags=re.I | re.S)
        if not m:
            raise ValueError("Incomplete JSON fence")
        s = m.group(1)
    return _strict_json(s)


def _answer(raw: Any, expect_json: bool) -> Any:
    if not isinstance(raw, dict) or raw.get("modelVersion") != DEFAULT_MODEL:
        raise ValueError("Unexpected modelVersion in Gemini response")
    cands = raw.get("candidates")
    if (raw.get("error") or not isinstance(cands, list) or len(cands) != 1
            or not isinstance(cands[0], dict) or cands[0].get("finishReason") != "STOP"):
        raise ValueError("Incomplete or ambiguous Gemini response")
    content = cands[0].get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list) or not all(isinstance(p, dict) for p in parts):
        raise ValueError("Invalid Gemini response parts")
    text = "\n".join(p["text"] for p in parts if not p.get("thought") and p.get("text")).strip()
    if not text:
        raise ValueError("Empty text in Gemini response")
    return extract_json(text) if expect_json else text


def _post_gemini(
    contents: list[dict[str, Any]],
    out_dir: Path,
    *,
    expect_json: bool = True,
    thinking_level: str | None = None,
    max_output_tokens: int = 32768,
    temperature: float = 0.0,
    timeout_s: int = 300,
    max_retries: int = 5,
    force: bool = False,
    response_mime_type: str | None = None,
    fallback_api_key: str = "",
    fallback_endpoint: str = "",
    cache_only: bool = False,
) -> Any:
    level = thinking_level or os.environ.get("GEMINI_THINKING_LEVEL", "HIGH")
    out_dir = Path(out_dir)
    ans_path = out_dir / ("answer.json" if expect_json else "answer.txt")
    meta_path = out_dir / "meta.json"
    if level != "HIGH" or temperature != 0:
        raise ValueError("Expected HIGH and temperature 0")
    if not cache_only:
        cfg = _load_cfg(fallback_api_key=fallback_api_key, fallback_endpoint=fallback_endpoint)
        out_dir.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "contents": contents,
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
            "thinkingConfig": {"thinkingLevel": level},
        },
    }
    if response_mime_type is not None:
        payload["generationConfig"]["responseMimeType"] = response_mime_type
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    binding = {
        "state": "completed", "backend": "gemini", "model": DEFAULT_MODEL,
        "thinkingLevel": level, "finishReason": "STOP", "expect_json": expect_json,
        "request_sha256": _sha256_bytes(body),
    }
    raw_path = out_dir / "raw_response.json"
    if not force and meta_path.is_file():
        try:
            cached = _strict_json(meta_path.read_bytes())
            raw_bytes = raw_path.read_bytes()
            answer = ans_path.read_bytes()
            if (isinstance(cached, dict) and all(cached.get(k) == v for k, v in binding.items())
                    and cached.get("answer_sha256") == _sha256_bytes(answer)
                    and cached.get("raw_sha256") == _sha256_bytes(raw_bytes)):
                parsed = _answer(_strict_json(raw_bytes), expect_json)
                if expect_json:
                    # JSON equality alone treats true and 1 as the same judgment.
                    if json.dumps(_strict_json(answer)) == json.dumps(parsed):
                        return parsed
                elif answer.decode("utf-8").replace("\r\n", "\n") == parsed.replace("\r\n", "\n"):
                    return parsed
        except (ValueError, TypeError, OSError):
            pass  # Partial or corrupt cache; obtain a new observation.
    if cache_only:
        return None
    auth = os.getenv("GEMINI_AUTH_HEADER", "x-goog-api-key").strip().lower()
    if auth not in {"bearer", "x-goog-api-key"}:
        raise ValueError("Unexpected GEMINI_AUTH_HEADER")
    credentials = ({"Authorization": "Bearer " + cfg["api_key"]} if auth == "bearer"
                   else {"x-goog-api-key": cfg["api_key"]})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # direct HTTPS

    last_err: str | None = None
    for attempt in range(1, max_retries + 1):
        t0 = time.monotonic()
        try:
            req = urllib.request.Request(
                cfg["endpoint"],
                data=body,
                headers={
                    "Content-Type": "application/json",
                    **credentials,
                },
            )
            with opener.open(req, timeout=timeout_s) as resp:
                raw = _strict_json(resp.read().decode("utf-8"))
            elapsed = round(time.monotonic() - t0, 3)

            ret = _answer(raw, expect_json)
            raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            answer_text = json.dumps(ret, ensure_ascii=False, indent=2) + "\n" if expect_json else ret
            ans_path.write_text(answer_text, encoding="utf-8")

            meta = {
                **binding,
                "answer_sha256": _sha256_bytes(ans_path.read_bytes()),
                "raw_sha256": _sha256_bytes(raw_path.read_bytes()),
                "attempt": attempt,
                "elapsed_seconds": elapsed,
                "usageMetadata": raw.get("usageMetadata", {}),
                "evaluated_at": datetime.now(timezone.utc).isoformat(),
            }
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return ret

        except urllib.error.HTTPError as exc:
            last_err = f"Gemini HTTP {exc.code}"
            if exc.code in (429, 500, 502, 503, 504) and attempt < max_retries:
                time.sleep(6 * attempt)
                continue
            raise RuntimeError(last_err) from exc
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt < max_retries:
                time.sleep(5 * attempt)
                continue
            raise RuntimeError(last_err) from exc

    raise RuntimeError(f"Gemini Helium failed after {max_retries} attempts: {last_err}")


def call_text(
    prompt: str,
    out_dir: Path,
    *,
    expect_json: bool = True,
    thinking_level: str = "HIGH",
    force: bool = False,
) -> Any:
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    (Path(out_dir) / "prompt_meta.json").write_text(
        json.dumps(
            {
                "model": os.environ.get("GEMINI_MODEL", DEFAULT_MODEL),
                "thinkingLevel": thinking_level,
                "prompt_chars": len(prompt),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    contents = [{"role": "user", "parts": [{"text": prompt}]}]
    return _post_gemini(contents, out_dir, expect_json=expect_json, thinking_level=thinking_level, force=force)


def _media_part(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    raw = path.read_bytes()
    mime, _ = mimetypes.guess_type(str(path))
    if not mime:
        ext = path.suffix.lower()
        mime = "video/mp4" if ext == ".mp4" else "image/png" if ext == ".png" else "image/jpeg"
    part = {"inlineData": {"mimeType": mime, "data": base64.b64encode(raw).decode("ascii")}}
    info = {"path": str(path), "mime": mime, "bytes": len(raw), "sha256": _sha256_bytes(raw)}
    return part, info


def call_media(
    prompt: str,
    media_paths: Path | list[Path],
    out_dir: Path,
    *,
    expect_json: bool = True,
    thinking_level: str = "HIGH",
    force: bool = False,
    max_retries: int = 5,
) -> Any:
    paths = [media_paths] if isinstance(media_paths, (Path, str)) else list(media_paths)
    parts: list[dict[str, Any]] = []
    minfos = []
    for mp in paths:
        p, inf = _media_part(Path(mp))
        parts.append(p)
        minfos.append(inf)
    parts.append({"text": prompt})
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    (Path(out_dir) / "prompt_meta.json").write_text(
        json.dumps(
            {
                "model": os.environ.get("GEMINI_MODEL", DEFAULT_MODEL),
                "thinkingLevel": thinking_level,
                "media": minfos,
                "prompt_chars": len(prompt),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    contents = [{"role": "user", "parts": parts}]
    return _post_gemini(contents, out_dir, expect_json=expect_json, thinking_level=thinking_level, force=force, max_retries=max_retries)


def call_multiturn(
    contents: list[dict[str, Any]],
    out_dir: Path,
    *,
    expect_json: bool = True,
    thinking_level: str = "HIGH",
    force: bool = False,
) -> Any:
    return _post_gemini(contents, out_dir, expect_json=expect_json, thinking_level=thinking_level, force=force)
