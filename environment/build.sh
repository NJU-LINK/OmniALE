#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
profile="${1:-unified}"
case "$profile" in lock|base|blender|unified) ;; *) echo 'Usage: build.sh [lock|base|blender|unified]' >&2; exit 2 ;; esac
cuda_base="${CUDA_BASE:-$(sed -n 's/^ARG CUDA_BASE=//p' Dockerfile)}"
if [[ ! "$cuda_base" =~ ^(docker\.io/)?nvidia/cuda:.*-ubuntu(22|24)\.04@sha256:[0-9a-f]{64}$ ]]; then
    echo 'CUDA_BASE must name a CUDA Ubuntu 22.04 or 24.04 tag and its digest.' >&2
    exit 2
fi
apt_snapshot="${UBUNTU_SNAPSHOT:-20261115T000000Z}"
[[ "$apt_snapshot" =~ ^20[0-9]{6}T[0-9]{6}Z$ ]]
build_options=(--platform linux/amd64 --build-arg "CUDA_BASE=$cuda_base" --build-arg "UBUNTU_SNAPSHOT=$apt_snapshot")
if [[ -n "${BUILD_NETWORK:-}" ]]; then
    build_options+=(--network "$BUILD_NETWORK")
fi
for source in APT_POOL_MIRROR NODE_DIST_URL PYTHON_INDEX_URL TORCH_INDEX_URL PLAYWRIGHT_DOWNLOAD_CONNECTION_TIMEOUT BASE_STAGE BLENDER_STAGE; do
    if [[ -n "${!source:-}" ]]; then
        build_options+=(--build-arg "$source=${!source}")
    fi
done
if [[ "$profile" == lock ]]; then
    if [[ -e requirements.lock ]]; then
        echo 'requirements.lock already exists. Review and move it before re-resolving.' >&2
        exit 2
    fi
    lock_dir="$(mktemp -d "${TMPDIR:-/tmp}/omniale-pylock.XXXXXXXX")"
    trap 'rm -f -- "$lock_dir/requirements.lock"; rmdir -- "$lock_dir"' EXIT
    docker buildx build "${build_options[@]}" --target lock-export --output "type=local,dest=$lock_dir" .
    test -s "$lock_dir/requirements.lock"
    cp --no-clobber -- "$lock_dir/requirements.lock" requirements.lock
    sha256sum requirements.lock
    exit 0
fi
if [[ ! -s requirements.lock ]]; then
    echo 'Run build.sh lock on this Linux server before building the runtime images.' >&2
    exit 2
fi
args=("${build_options[@]}" --target "$profile")
required=()
if [[ "$profile" == blender || ( "$profile" == unified && "${BLENDER_STAGE:-blender}" == blender ) ]]; then
    blender_sha256="${BLENDER_SHA256:-84098912789dc450e95697c4184fb8a90acbe5111c2ba4aede3fecb57806a168}"
    [[ "$blender_sha256" =~ ^[0-9a-f]{64}$ ]]
    required+=(vendor/blender.tar.xz)
    args+=(--build-arg "BLENDER_SHA256=$blender_sha256")
fi
case "$profile" in
    base) image='omniale-base:gpu' ;;
    blender)
        image='omniale-blender:5.2.2'
        ;;
    unified)
        if [[ -z "${COSYVOICE_SHA256:-}" && -f vendor/.vendor-sha256.env ]]; then
            # shellcheck disable=SC1091
            source vendor/.vendor-sha256.env
        fi
        shotcut_sha256="${SHOTCUT_SHA256:-1b55da80b9a9f6bf4536b706ab117571fa3c4247024a82395e89ca5312d2913e}"
        reaper_sha256="${REAPER_SHA256:-c2f9d8616bd1dc6175993b82451e1c6e352c6761e7ae6d72400a3f3dfb03bedb}"
        surge_sha256="${SURGE_XT_SHA256:-a6e55064487f624147d515b9ae5fc79a568b69746675b2083abde628ca7bb151}"
        ffmpeg_src_sha256="${FFMPEG711_SRC_SHA256:-733984395e0dbbe5c046abda2dc49a5544e7e0e1e2366bba849222ae9e3a03b1}"
        [[ "$shotcut_sha256" =~ ^[0-9a-f]{64}$ && "$reaper_sha256" =~ ^[0-9a-f]{64}$ && "$surge_sha256" =~ ^[0-9a-f]{64}$ && "$ffmpeg_src_sha256" =~ ^[0-9a-f]{64}$ ]]
        required+=(vendor/shotcut-linux-x86_64-240829.txz vendor/reaper786_linux_x86_64.tar.xz
                  vendor/surge-xt-linux-x64-1.3.4.deb vendor/cosyvoice-src.tar.gz
                  vendor/ffmpeg-7.1.1.tar.xz requirements-agent-torch.linux-py312.lock)
        args+=(--build-arg "SHOTCUT_SHA256=$shotcut_sha256" --build-arg "REAPER_SHA256=$reaper_sha256" --build-arg "SURGE_XT_SHA256=$surge_sha256" --build-arg "FFMPEG711_SRC_SHA256=$ffmpeg_src_sha256")
        if [[ -n "${COSYVOICE_SHA256:-}" ]]; then
            [[ "$COSYVOICE_SHA256" =~ ^[0-9a-f]{64}$ ]]
            args+=(--build-arg "COSYVOICE_SHA256=$COSYVOICE_SHA256")
        fi
        image='omniale:v1.0'
        ;;
esac
missing=0
for file in "${required[@]}"; do
    if [[ ! -s "$file" ]]; then
        printf 'Missing build input: environment/%s\n' "$file" >&2
        missing=1
    fi
done
if ((missing)); then exit 2; fi
docker build "${args[@]}" --tag "$image" .
docker image inspect "$image" --format '{{.Id}} {{.Size}}'
smoke_options=(--rm)
if [[ -n "${SMOKE_NETWORK:-}" ]]; then
    smoke_options+=(--network "$SMOKE_NETWORK")
fi
docker run "${smoke_options[@]}" "$image" sh -c 'cat /etc/os-release; ffmpeg -version | head -n 1; python --version; node --version; uv --version; playwright --version; cat /opt/omniale/python-versions.txt'
