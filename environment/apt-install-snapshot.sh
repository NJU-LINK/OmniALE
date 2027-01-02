#!/usr/bin/env bash
set -euo pipefail

# Get candidate versions and SHA-256 hashes from APT's signed snapshot indices.
archive=/var/cache/apt/archives
source /etc/os-release
architecture=$(dpkg --print-architecture)
snapshot_index="/var/lib/apt/lists/snapshot.ubuntu.com_ubuntu_${UBUNTU_SNAPSHOT}_dists"
shopt -s nullglob

has_complete_index() {
    local suite component
    local -a package_indices
    for suite in "$VERSION_CODENAME" "$VERSION_CODENAME-updates" "$VERSION_CODENAME-security"; do
        [[ -s "${snapshot_index}_${suite}_InRelease" ]] || return 1
        for component in main universe restricted multiverse; do
            package_indices=("${snapshot_index}_${suite}_${component}_binary-${architecture}_Packages"*)
            (( ${#package_indices[@]} > 0 )) || return 1
        done
    done
}

if ! has_complete_index; then
    for attempt in 1 2 3; do
        if apt-get -o APT::Update::Error-Mode=any -o Acquire::Retries=4 update && has_complete_index; then
            break
        fi
        if (( attempt == 3 )); then
            printf 'APT could not fetch all indices for Ubuntu snapshot %s\n' "$UBUNTU_SNAPSHOT" >&2
            exit 1
        fi
    done
fi
install -d -m 0700 -o _apt -g root "$archive/partial"
plan=$(mktemp)
trap 'rm -f -- "$plan"' EXIT
apt-get -o Acquire::ForceHash=SHA256 --print-uris -y --no-install-recommends install "$@" > "$plan"

fetch_deb() {
    local uri="$1" filename="$2" digest="$3" destination temporary candidate
    [[ "$uri" == https://snapshot.ubuntu.com/ubuntu/*/pool/* ]]
    [[ "$filename" =~ ^[a-zA-Z0-9._+~%:-]+\.deb$ && "$digest" =~ ^SHA256:[a-f0-9]{64}$ ]]
    destination="$archive/$filename"
    if [[ -s "$destination" ]] && printf '%s  %s\n' "${digest#SHA256:}" "$destination" | sha256sum --check --status; then
        return
    fi
    temporary="$archive/partial/$filename.omniale"
    rm -f -- "$temporary"
    if [[ -n "${APT_POOL_MIRROR:-}" ]]; then
        candidate="${APT_POOL_MIRROR%/}/pool/${uri#*/pool/}"
        if /usr/lib/apt/apt-helper -o Acquire::Retries=0 -o Acquire::http::Timeout=15 -o Acquire::https::Timeout=15 download-file "$candidate" "$temporary" "$digest"; then
            mv -- "$temporary" "$destination"
            return
        fi
        rm -f -- "$temporary"
    fi
    /usr/lib/apt/apt-helper -o Acquire::Retries=4 -o Acquire::https::Timeout=30 download-file "$uri" "$temporary" "$digest"
    mv -- "$temporary" "$destination"
}
export archive APT_POOL_MIRROR
export -f fetch_deb
awk '/^\047https:\/\// {print substr($1,2,length($1)-2), $2, $4}' "$plan" \
    | xargs -r -n 3 -P 8 bash -e -u -o pipefail -c 'fetch_deb "$@"' fetch-deb
apt-get -y --no-download --no-install-recommends install "$@"
