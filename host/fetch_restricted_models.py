#!/usr/bin/env python3
"""Download and SHA-256 verify restricted third-party models & browser binaries excluded from OmniALE HF archives.

Excluded components (fetched directly from official upstream publishers):
  Evaluator (1):
    - dinov3      : timm/vit_base_patch16_dinov3.lvd1689m (326.71 MiB, Meta DINOv3 License)
  Agent host mounts (5 = 4 models + Chrome 140):
    - chrome140   : Google Chrome for Testing 140.0.7339.16 + WidevineCDM (168.47 MiB zip / 361.40 MiB unpacked, Proprietary)
    - yolov8n     : Ultralytics/YOLOv8 yolov8n.pt (6.23 MiB, AGPL-3.0)
    - syncnet_v2  : SyncNet v2 + S3FD weights (137.73 MiB, Oxford VGG research-only / S3FD)
    - sensevoice  : FunAudioLLM SenseVoiceSmall INT8 sherpa-onnx (228.45 MiB, FunASR MODEL_LICENSE)
    - kokoro      : Kokoro INT8 Multi-Lang v1.1 (185.18 MiB, Apache-2.0 weights + GPL-3.0+ espeak-ng-data)

Usage examples:
  python3 fetch_restricted_models.py --list
  python3 fetch_restricted_models.py --dry-run
  python3 fetch_restricted_models.py --accept-licenses --eval-dir ./cache/eval-models --models-dir ./cache/models --vendor-dir ./cache/vendor
  python3 fetch_restricted_models.py --verify-only --eval-dir ./cache/eval-models --models-dir ./cache/models --vendor-dir ./cache/vendor
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

HF_ENDPOINT = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")

DINOV3_REV = "c6a5fb7d12bbd3cf3b0079253141c3332aaed7da"
YOLOV8_REV = "27f858f2dc238503a66ce10248cf7ec71a3ded5d"
SYNCNET_MIRROR_REV = "578864b01530e0b5096c2435d27d5588d7029c44"
SENSEVOICE_REV = "2365baeacb507f821a0c8120fcee3d484dba7a07"
KOKORO_REV = "155831f1b4ba23b1f5c058be6a61df90cefb2a37"


def hf_resolve(repo: str, rev: str, path: str) -> str:
    return f"{HF_ENDPOINT}/{repo}/resolve/{rev}/{path}"


ITEMS: dict[str, dict] = {
    "dinov3": {
        "group": "eval",
        "name": "Meta DINOv3 ViT-B/16 (timm port)",
        "license": "Meta DINOv3 License (custom restrictive license; see https://ai.meta.com/resources/models-and-libraries/dinov3-license/)",
        "upstream": "https://huggingface.co/timm/vit_base_patch16_dinov3.lvd1689m (official Meta gated repo: https://huggingface.co/facebook/dinov3-vitb16-pretrain-lvd1689m)",
        "revision": DINOV3_REV,
        "target_root": "eval",
        "subdir": f"huggingface/hub/models--timm--vit_base_patch16_dinov3.lvd1689m/snapshots/{DINOV3_REV}",
        "refs_main": (f"huggingface/hub/models--timm--vit_base_patch16_dinov3.lvd1689m/refs/main", DINOV3_REV),
        "files": [
            {
                "path": "config.json",
                "size": 669,
                "hash_type": "sha256",
                "digest": "5ca17ece8677541aa067db570946330ecca4125b713a51e89be9e7ec97395e94",
                "urls": [hf_resolve("timm/vit_base_patch16_dinov3.lvd1689m", DINOV3_REV, "config.json")],
            },
            {
                "path": "model.safetensors",
                "size": 342579728,
                "hash_type": "sha256",
                "digest": "1f9ed8a2378d65e24bb710ba522ac9fa7be4e036d7aefb4384ce022833926332",
                "urls": [hf_resolve("timm/vit_base_patch16_dinov3.lvd1689m", DINOV3_REV, "model.safetensors")],
            },
        ],
    },
    "chrome140": {
        "group": "agent",
        "name": "Google Chrome for Testing 140.0.7339.16 (linux64)",
        "license": "Proprietary (Google Chrome Terms of Service & Widevine CDM License; non-redistributable)",
        "upstream": "https://googlechromelabs.github.io/chrome-for-testing/",
        "revision": "140.0.7339.16",
        "target_root": "vendor",
        "subdir": "chrome-linux64",
        "zip_archive": {
            "url": "https://storage.googleapis.com/chrome-for-testing-public/140.0.7339.16/linux64/chrome-linux64.zip",
            "size": 176652297,
            "sha256": "ced1841af7400a153e23cef3e39a7f9247034a0f1ce845b36b22904920db63e2",
            "expected_binary": "chrome",
        },
    },
    "yolov8n": {
        "group": "agent",
        "name": "Ultralytics YOLOv8n",
        "license": "GNU AGPL-3.0 (or Ultralytics Enterprise Commercial License)",
        "upstream": "https://huggingface.co/Ultralytics/YOLOv8",
        "revision": YOLOV8_REV,
        "target_root": "models",
        "subdir": "vision/yolov8n",
        "files": [
            {
                "path": "yolov8n.pt",
                "size": 6534387,
                "hash_type": "sha256",
                "digest": "31e20dde3def09e2cf938c7be6fe23d9150bbbe503982af13345706515f2ef95",
                "urls": [hf_resolve("Ultralytics/YOLOv8", YOLOV8_REV, "yolov8n.pt")],
            },
        ],
    },
    "syncnet_v2": {
        "group": "agent",
        "name": "SyncNet v2 + S3FD Face Detector",
        "license": "Oxford VGG research-only terms (syncnet_v2.model) / S3FD academic weights",
        "upstream": "https://www.robots.ox.ac.uk/~vgg/software/lipsync/",
        "revision": SYNCNET_MIRROR_REV,
        "target_root": "models",
        "subdir": "av/syncnet_v2",
        "files": [
            {
                "path": "syncnet_v2.model",
                "size": 54573114,
                "hash_type": "sha256",
                "digest": "961e8696f888fce4f3f3a6c3d5b3267cf5b343100b238e79b2659bff2c605442",
                "urls": [
                    "https://www.robots.ox.ac.uk/~vgg/software/lipsync/data/syncnet_v2.model",
                    hf_resolve("nawta/syncnet", SYNCNET_MIRROR_REV, "syncnet_v2.model"),
                ],
            },
            {
                "path": "sfd_face.pth",
                "size": 89844381,
                "hash_type": "sha256",
                "digest": "d54a87c2b7543b64729c9a25eafd188da15fd3f6e02f0ecec76ae1b30d86c491",
                "urls": [
                    "https://www.robots.ox.ac.uk/~vgg/software/lipsync/data/sfd_face.pth",
                    hf_resolve("nawta/syncnet", SYNCNET_MIRROR_REV, "sfd_face.pth"),
                ],
            },
            {
                "path": "README.md",
                "size": 1943,
                "hash_type": "sha256",
                "digest": "f2d7664c97865c8bf527efb500e75a1addb7a7ab0eee11ffec61be4db06b7b06",
                "urls": [hf_resolve("nawta/syncnet", SYNCNET_MIRROR_REV, "README.md")],
            },
        ],
    },
    "sensevoice": {
        "group": "agent",
        "name": "SenseVoiceSmall INT8 (sherpa-onnx)",
        "license": "FunASR Model Open Source License (MODEL_LICENSE v1.1)",
        "upstream": "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17",
        "revision": SENSEVOICE_REV,
        "target_root": "models",
        "subdir": "asr/sherpa-onnx-sense-voice-int8",
        "files": [
            {
                "path": "LICENSE",
                "size": 71,
                "hash_type": "sha256",
                "digest": "221c6df10b0931a5629adad671ea48fb7747e034c414b6d2bfa275bc3dd4ea17",
                "urls": [hf_resolve("csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17", SENSEVOICE_REV, "LICENSE")],
            },
            {
                "path": "README.md",
                "size": 104,
                "hash_type": "sha256",
                "digest": "763991a00edaea534ab36bf1b7cf89e61e911666dcfabbba71f91f9f7c593a63",
                "urls": [hf_resolve("csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17", SENSEVOICE_REV, "README.md")],
            },
            {
                "path": "model.int8.onnx",
                "size": 239233841,
                "hash_type": "sha256",
                "digest": "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
                "urls": [hf_resolve("csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17", SENSEVOICE_REV, "model.int8.onnx")],
            },
            {
                "path": "tokens.txt",
                "size": 315894,
                "hash_type": "sha256",
                "digest": "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
                "urls": [hf_resolve("csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17", SENSEVOICE_REV, "tokens.txt")],
            },
        ],
    },
    "kokoro": {
        "group": "agent",
        "name": "Kokoro INT8 Multi-Lang v1.1 (with espeak-ng-data)",
        "license": "Apache-2.0 (Kokoro weights/lexicons) + GNU GPL-3.0-or-later (espeak-ng-data)",
        "upstream": "https://huggingface.co/csukuangfj/kokoro-int8-multi-lang-v1_1",
        "revision": KOKORO_REV,
        "target_root": "models",
        "subdir": "tts/kokoro-int8-multi-lang-v1_1",
        "manifest_backed": "environment/tts-model.json",
        "core_files": [
            {"path": "model.int8.onnx", "size": 114299010, "hash_type": "sha256", "digest": "bda15858163726a492d02a9a727bc263551b86ac77f90812c4b30ff41d380e26"},
            {"path": "voices.bin", "size": 53790720, "hash_type": "sha256", "digest": "e64a5a581d8c2a350d848f51c3121657cd83aa07ed6109172177345874a7244c"},
            {"path": "lexicon-us-en.txt", "size": 5956885, "hash_type": "sha256", "digest": "7daaab53a181be9885b853a8582bf1838186317e5dadacbcef9c426d6fa0da14"},
            {"path": "lexicon-zh.txt", "size": 2119465, "hash_type": "sha256", "digest": "11111d8cd695fba2ace1367a1d0a708b586e6ef5c1f9be91da5d7eef129b651c"},
            {"path": "tokens.txt", "size": 1111, "hash_type": "git_blob_sha1", "digest": "615ded432c9d405350bbbce619ee3548147f9713"},
            {"path": "LICENSE", "size": 11358, "hash_type": "git_blob_sha1", "digest": "d645695673349e3947e8e5ae42332d0ac3164cd7"},
        ],
    },
}


def compute_digest(path: Path, hash_type: str) -> str:
    if hash_type == "sha256":
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    if hash_type == "git_blob_sha1":
        size = path.stat().st_size
        h = hashlib.sha1()
        h.update(f"blob {size}\0".encode("ascii"))
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    raise ValueError(f"Unsupported hash_type: {hash_type}")


def verify_file(path: Path, expected_size: int | None, hash_type: str, expected_digest: str) -> tuple[bool, str]:
    if not path.is_file():
        return False, "missing"
    actual_size = path.stat().st_size
    if expected_size is not None and actual_size != expected_size:
        return False, f"size mismatch ({actual_size} != {expected_size})"
    actual_digest = compute_digest(path, hash_type)
    if actual_digest != expected_digest:
        return False, f"{hash_type} mismatch ({actual_digest[:12]} != {expected_digest[:12]})"
    return True, "ok"


def download_to(urls: list[str], dest: Path, hf_token: str | None = None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_err: Exception | None = None
    for url in urls:
        headers = {"User-Agent": "OmniALE-Fetch/1.0"}
        if hf_token and ("huggingface.co" in url or HF_ENDPOINT in url):
            headers["Authorization"] = f"Bearer {hf_token}"
        req = urllib.request.Request(url, headers=headers)
        tmp = dest.with_suffix(dest.suffix + ".part")
        try:
            with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
                shutil.copyfileobj(resp, out, length=1024 * 1024)
            tmp.replace(dest)
            return
        except Exception as exc:
            if tmp.exists():
                tmp.unlink()
            last_err = exc
            print(f"    [warn] failed {url}: {exc}", file=sys.stderr)
    raise RuntimeError(f"All download URLs failed for {dest.name}: {last_err}")


def load_kokoro_files(tts_manifest: Path | None) -> list[dict]:
    repo = "csukuangfj/kokoro-int8-multi-lang-v1_1"
    if tts_manifest and tts_manifest.is_file():
        data = json.loads(tts_manifest.read_text(encoding="utf-8"))
        files = []
        for entry in data.get("files", []):
            files.append({
                "path": entry["path"],
                "size": entry["size"],
                "hash_type": entry["hash_type"],
                "digest": entry["digest"],
                "urls": [hf_resolve(repo, KOKORO_REV, entry["path"])],
            })
        return files
    print(
        "[warn] environment/tts-model.json not found; falling back to core 6 files only "
        "(pass --tts-manifest path/to/environment/tts-model.json to also fetch all 355 espeak-ng-data files).",
        file=sys.stderr,
    )
    return [
        {**entry, "urls": [hf_resolve(repo, KOKORO_REV, entry["path"])]}
        for entry in ITEMS["kokoro"]["core_files"]
    ]


def handle_chrome(item: dict, root: Path, args: argparse.Namespace) -> bool:
    dest_dir = root / item["subdir"]
    spec = item["zip_archive"]
    binary = dest_dir / spec["expected_binary"]
    marker = dest_dir / ".omniale-chrome-zip.sha256"
    if binary.is_file() and marker.is_file() and marker.read_text(encoding="utf-8").strip() == spec["sha256"]:
        print(f"  [OK] {item['name']} already verified at {dest_dir}")
        return True
    if args.verify_only:
        print(f"  [FAIL] {item['name']}: not installed or missing verified marker at {dest_dir}")
        return False
    if args.dry_run:
        print(f"  [DRY-RUN] would download {spec['url']} ({spec['size']:,} B, sha256={spec['sha256'][:16]}...) -> {dest_dir}")
        return True

    with tempfile.TemporaryDirectory(prefix="omniale-chrome-") as td:
        zpath = Path(td) / "chrome-linux64.zip"
        print(f"  [GET] {spec['url']} ({spec['size']/(1024**2):.2f} MiB)...")
        download_to([spec["url"]], zpath)
        ok, msg = verify_file(zpath, spec["size"], "sha256", spec["sha256"])
        if not ok:
            raise RuntimeError(f"Chrome zip verification failed: {msg}")
        if dest_dir.exists():
            shutil.rmtree(dest_dir)
        dest_dir.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zpath, "r") as zf:
            for info in zf.infolist():
                zf.extract(info, dest_dir.parent)
                extracted = dest_dir.parent / info.filename
                unix_mode = (info.external_attr >> 16) & 0o777
                if unix_mode and extracted.is_file():
                    os.chmod(extracted, unix_mode)
        if binary.is_file() and os.name != "nt":
            os.chmod(binary, os.stat(binary).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        marker.write_text(spec["sha256"] + "\n", encoding="utf-8")
        print(f"  [OK] Unpacked & verified {item['name']} -> {dest_dir}")
    return True


def handle_files_item(key: str, item: dict, root: Path, args: argparse.Namespace, hf_token: str | None) -> bool:
    dest_dir = root / item["subdir"]
    files = load_kokoro_files(args.tts_manifest) if key == "kokoro" else item["files"]
    all_ok = True
    missing_or_bad = []
    for f in files:
        target = dest_dir / f["path"]
        ok, reason = verify_file(target, f.get("size"), f["hash_type"], f["digest"])
        if not ok:
            missing_or_bad.append((f, target, reason))
    if not missing_or_bad:
        print(f"  [OK] {item['name']}: all {len(files)} file(s) verified at {dest_dir}")
        return True
    if args.verify_only:
        print(f"  [FAIL] {item['name']}: {len(missing_or_bad)}/{len(files)} file(s) missing or mismatched:")
        for f, _, reason in missing_or_bad[:10]:
            print(f"      - {f['path']}: {reason}")
        return False
    if args.dry_run:
        total_b = sum(f.get("size", 0) for f, _, _ in missing_or_bad)
        print(
            f"  [DRY-RUN] {item['name']}: would fetch {len(missing_or_bad)}/{len(files)} file(s) "
            f"({total_b/(1024**2):.2f} MiB) -> {dest_dir}"
        )
        return True

    workers = max(1, min(getattr(args, "workers", 8), len(missing_or_bad)))
    if workers == 1:
        for idx, (f, target, _) in enumerate(missing_or_bad, 1):
            if len(missing_or_bad) <= 10 or idx in (1, len(missing_or_bad)) or f.get("size", 0) > 1_000_000:
                print(f"  [GET {idx}/{len(missing_or_bad)}] {f['path']} ({f.get('size', 0)/(1024**2):.2f} MiB)...")
            download_to(f["urls"], target, hf_token=hf_token)
            ok, reason = verify_file(target, f.get("size"), f["hash_type"], f["digest"])
            if not ok:
                target.unlink(missing_ok=True)
                raise RuntimeError(f"Checksum mismatch after downloading {f['path']}: {reason}")
    else:
        print(f"  [GET] Fetching {len(missing_or_bad)} file(s) with {workers} parallel workers...")
        def _fetch_one(entry):
            f, target, _ = entry
            download_to(f["urls"], target, hf_token=hf_token)
            ok, reason = verify_file(target, f.get("size"), f["hash_type"], f["digest"])
            if not ok:
                target.unlink(missing_ok=True)
                raise RuntimeError(f"Checksum mismatch after downloading {f['path']}: {reason}")
            return f["path"]
        done = 0
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_fetch_one, entry) for entry in missing_or_bad]
            for fut in as_completed(futs):
                path_done = fut.result()
                done += 1
                if len(missing_or_bad) <= 10 or done in (1, len(missing_or_bad)) or done % 50 == 0:
                    print(f"  [OK {done}/{len(missing_or_bad)}] {path_done}")
    if "refs_main" in item:
        ref_rel, rev = item["refs_main"]
        ref_path = root / ref_rel
        ref_path.parent.mkdir(parents=True, exist_ok=True)
        ref_path.write_text(rev + "\n", encoding="utf-8")
    print(f"  [OK] {item['name']}: verified {len(files)}/{len(files)} file(s) at {dest_dir}")
    return all_ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="List all fetch-only restricted components and their licenses.")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be downloaded without writing files.")
    parser.add_argument("--verify-only", action="store_true", help="Verify existing files against pinned SHA-256/SHA-1 checksums.")
    parser.add_argument("--accept-licenses", action="store_true", help="Confirm you have reviewed and accepted all upstream licenses/EULAs.")
    parser.add_argument("--eval-only", action="store_true", help="Operate only on evaluator-side restricted models (dinov3).")
    parser.add_argument("--agent-only", action="store_true", help="Operate only on agent-side restricted models & Chrome 140.")
    parser.add_argument("--items", nargs="+", choices=sorted(ITEMS.keys()), help="Explicit subset of items to fetch/verify.")
    parser.add_argument("--eval-dir", type=Path, default=Path("./cache/eval-models"), help="Host evaluator models root (HF_HOME parent).")
    parser.add_argument("--models-dir", type=Path, default=Path("./cache/models"), help="Agent /models mount root.")
    parser.add_argument("--vendor-dir", type=Path, default=Path("./cache/vendor"), help="Agent /vendor mount root (for chrome-linux64).")
    parser.add_argument("--tts-manifest", type=Path, default=Path("environment/tts-model.json"), help="Path to environment/tts-model.json (for full 361-file Kokoro verification).")
    parser.add_argument("--hf-token", default=os.environ.get("HF_TOKEN"), help="Optional Hugging Face token (defaults to HF_TOKEN env var).")
    parser.add_argument("--workers", type=int, default=8, help="Parallel download workers for multi-file items such as Kokoro (default: 8).")
    args = parser.parse_args()

    if args.list:
        for k, v in ITEMS.items():
            print(f"{k:12s} [{v['group']:5s}] {v['name']}\n    License : {v['license']}\n    Upstream: {v['upstream']}\n    Revision: {v['revision']}")
        return 0

    selected = list(ITEMS.keys())
    if args.items:
        selected = args.items
    elif args.eval_only and not args.agent_only:
        selected = [k for k, v in ITEMS.items() if v["group"] == "eval"]
    elif args.agent_only and not args.eval_only:
        selected = [k for k, v in ITEMS.items() if v["group"] == "agent"]

    if not args.dry_run and not args.verify_only and not args.accept_licenses:
        print("ERROR: Restricted upstream components require explicit license acknowledgement.", file=sys.stderr)
        print("Review each component's terms with --list, then re-run with --accept-licenses.", file=sys.stderr)
        return 2

    roots = {"eval": args.eval_dir, "models": args.models_dir, "vendor": args.vendor_dir}
    ok_all = True
    for k in selected:
        item = ITEMS[k]
        print(f"\n==> [{k}] {item['name']}")
        print(f"    License : {item['license']}")
        if "zip_archive" in item:
            ok = handle_chrome(item, roots[item["target_root"]], args)
        else:
            ok = handle_files_item(k, item, roots[item["target_root"]], args, args.hf_token)
        ok_all = ok_all and ok
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
