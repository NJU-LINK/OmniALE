#!/usr/bin/env bash
# Download and SHA-256 verify build-time third-party vendor archives for environment/Dockerfile.
#
# Why this script exists:
#   OmniALE does NOT redistribute a prebuilt omniale-container-linux-amd64.tar.zst image because
#   the unified container includes proprietary software (Cockos REAPER 7.86, NVIDIA CUDA base &
#   nvidia-*-cu12 wheels), AGPL-3.0 packages (PyMuPDF, Ultralytics), and GPL-2.0/3.0 binaries
#   (Blender, Shotcut, Surge XT, MuseScore, FFmpeg, SoX, LV2 plugins). Users fetch official
#   upstream archives directly onto their build host before running:
#       bash environment/build.sh unified
#
# Usage:
#   bash fetch_docker_vendors.sh [--vendor-dir environment/vendor] [--dry-run]
#   (downloads Blender 5.2.2, Shotcut 24.08.29, REAPER 7.86, Surge XT 1.3.4,
#    CosyVoice + Matcha-TTS, and official FFmpeg 7.1.1 source with SHA-256 checks)

set -euo pipefail

VENDOR_DIR="environment/vendor"
DRY_RUN=0
WITH_FFMPEG_SRC=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --vendor-dir) VENDOR_DIR="$2"; shift 2 ;;
        --dry-run) DRY_RUN=1; shift ;;
        --with-ffmpeg-source) WITH_FFMPEG_SRC=1; shift ;;
        -h|--help)
            sed -n '2,18p' "$0"
            exit 0
            ;;
        *) echo "Unknown argument: $1" >&2; exit 2 ;;
    esac
done

# Pinned official upstream artifacts (exact SHA-256 verified against environment/Dockerfile & build.sh)
BLENDER_URL="https://download.blender.org/release/Blender5.2/blender-5.2.2-linux-x64.tar.xz"
BLENDER_SHA256="84098912789dc450e95697c4184fb8a90acbe5111c2ba4aede3fecb57806a168"

SHOTCUT_URL="https://github.com/mltframework/shotcut/releases/download/v24.08.29/shotcut-linux-x86_64-240829.txz"
SHOTCUT_SHA256="1b55da80b9a9f6bf4536b706ab117571fa3c4247024a82395e89ca5312d2913e"

REAPER_URL="https://www.reaper.fm/files/7.x/reaper786_linux_x86_64.tar.xz"
REAPER_SHA256="c2f9d8616bd1dc6175993b82451e1c6e352c6761e7ae6d72400a3f3dfb03bedb"

SURGE_URL="https://github.com/surge-synthesizer/releases-xt/releases/download/1.3.4/surge-xt-linux-x64-1.3.4.deb"
SURGE_SHA256="a6e55064487f624147d515b9ae5fc79a568b69746675b2083abde628ca7bb151"

COSYVOICE_REPO="https://github.com/FunAudioLLM/CosyVoice.git"
COSYVOICE_COMMIT="074ca6dc9e80a2f424f1f74b48bdd7d3fea531cc"
MATCHA_REPO="https://github.com/shivammehta25/Matcha-TTS.git"
MATCHA_COMMIT="dd9105b34bf2be2230f4aa1e4769fb586a3c824e"

FFMPEG_SRC_URL="https://ffmpeg.org/releases/ffmpeg-7.1.1.tar.xz"
FFMPEG_SRC_SHA256="733984395e0dbbe5c046abda2dc49a5544e7e0e1e2366bba849222ae9e3a03b1"

fetch_and_verify() {
    local label="$1"
    local url="$2"
    local dest="$3"
    local expected_sha="$4"

    if [[ -f "$dest" ]]; then
        if printf '%s  %s\n' "$expected_sha" "$dest" | sha256sum --check --status -; then
            echo "[OK] $label already verified: $dest"
            return 0
        fi
        echo "[WARN] Checksum mismatch on existing $dest; re-downloading..."
    fi

    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "[DRY-RUN] $label: $url -> $dest (sha256=$expected_sha)"
        return 0
    fi

    mkdir -p "$(dirname "$dest")"
    local tmp="${dest}.part"
    echo "[GET] $label from $url"
    curl --fail --show-error --location --retry 3 --output "$tmp" "$url"
    printf '%s  %s\n' "$expected_sha" "$tmp" | sha256sum --check -
    mv -f "$tmp" "$dest"
    echo "[OK] Verified $label -> $dest"
}

echo "=== OmniALE Docker Build-Time Official Upstream Fetch ==="
echo "Target vendor directory: $VENDOR_DIR"
echo "NOTE: Cockos REAPER 7.86 is proprietary commercial shareware (https://www.reaper.fm/purchase.php)."
echo "      By downloading REAPER directly from reaper.fm you agree to Cockos's evaluation/licensing terms."
echo

fetch_and_verify "Blender 5.2.2 LTS (GPL-2.0+/3.0+)" "$BLENDER_URL" "$VENDOR_DIR/blender.tar.xz" "$BLENDER_SHA256"
fetch_and_verify "Shotcut 24.08.29 (GPL-3.0+)"       "$SHOTCUT_URL" "$VENDOR_DIR/shotcut-linux-x86_64-240829.txz" "$SHOTCUT_SHA256"
fetch_and_verify "Cockos REAPER 7.86 (Proprietary)"  "$REAPER_URL"  "$VENDOR_DIR/reaper786_linux_x86_64.tar.xz" "$REAPER_SHA256"
fetch_and_verify "Surge XT 1.3.4 (GPL-3.0+)"         "$SURGE_URL"   "$VENDOR_DIR/surge-xt-linux-x64-1.3.4.deb" "$SURGE_SHA256"

# Prepare CosyVoice (Apache-2.0) + Matcha-TTS (MIT) from pinned upstream commits
COSY_TAR="$VENDOR_DIR/cosyvoice-src.tar.gz"
if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[DRY-RUN] CosyVoice ($COSYVOICE_COMMIT) + Matcha-TTS ($MATCHA_COMMIT) -> $COSY_TAR"
else
    if [[ ! -f "$COSY_TAR" ]]; then
        mkdir -p "$VENDOR_DIR"
        WORK="$(mktemp -d "${TMPDIR:-/tmp}/omniale-cosyvoice.XXXXXXXX")"
        trap 'rm -rf "$WORK"' EXIT
        echo "[GIT] Cloning FunAudioLLM/CosyVoice @ $COSYVOICE_COMMIT ..."
        git clone --no-checkout "$COSYVOICE_REPO" "$WORK/CosyVoice"
        git -C "$WORK/CosyVoice" checkout --detach "$COSYVOICE_COMMIT"
        echo "[GIT] Cloning Matcha-TTS @ $MATCHA_COMMIT ..."
        rm -rf "$WORK/CosyVoice/third_party/Matcha-TTS"
        git clone --no-checkout "$MATCHA_REPO" "$WORK/CosyVoice/third_party/Matcha-TTS"
        git -C "$WORK/CosyVoice/third_party/Matcha-TTS" checkout --detach "$MATCHA_COMMIT"
        # Verify exact commits before archiving
        [[ "$(git -C "$WORK/CosyVoice" rev-parse HEAD)" == "$COSYVOICE_COMMIT" ]]
        [[ "$(git -C "$WORK/CosyVoice/third_party/Matcha-TTS" rev-parse HEAD)" == "$MATCHA_COMMIT" ]]
        rm -rf "$WORK/CosyVoice/.git" "$WORK/CosyVoice/third_party/Matcha-TTS/.git"
        tar --sort=name --mtime='UTC 2026-01-01' --owner=0 --group=0 --numeric-owner \
            -C "$WORK" -czf "$COSY_TAR" CosyVoice
    fi
    COSY_LOCAL_SHA="$(sha256sum "$COSY_TAR" | awk '{print $1}')"
    printf 'COSYVOICE_SHA256=%s\n' "$COSY_LOCAL_SHA" > "$VENDOR_DIR/.vendor-sha256.env"
    echo "[OK] CosyVoice archive ready: $COSY_TAR (sha256=$COSY_LOCAL_SHA; recorded in $VENDOR_DIR/.vendor-sha256.env)"
fi

# Fetch official FFmpeg 7.1.1 source tarball (compiled cleanly inside the Dockerfile ffmpeg-builder stage)
fetch_and_verify "FFmpeg 7.1.1 official source (GPL/LGPL)" "$FFMPEG_SRC_URL" "$VENDOR_DIR/ffmpeg-7.1.1.tar.xz" "$FFMPEG_SRC_SHA256"
