#!/usr/bin/env bash
# Read-only preflight. The GPU Docker probe is run separately with an explicitly selected image.
set -u
printf 'UTC: '
date -u +%FT%TZ
printf 'Linux: '
uname -srvmo
cat /etc/os-release
printf 'CPU count: '
nproc
printf 'Memory:\n'
free -h
printf 'User workspace space:\n'
df -h "$HOME"
if command -v docker >/dev/null; then
    docker version --format 'Client {{.Client.Version}} / Server {{.Server.Version}}' || true
    docker info --format 'Storage {{.DockerRootDir}} / runtimes {{range $name,$runtime := .Runtimes}}{{$name}} {{end}}' || true
    docker_root=$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || true)
    if [ -n "$docker_root" ]; then df -h "$docker_root" 2>/dev/null || true; fi
    docker system df || true
else
    echo 'Docker CLI missing'
fi
if command -v nvidia-smi >/dev/null; then
    nvidia-smi --query-gpu=index,name,memory.total,memory.free,driver_version --format=csv || true
else
    echo 'nvidia-smi missing'
fi
if command -v curl >/dev/null; then
    for url in https://registry-1.docker.io/v2/ https://snapshot.ubuntu.com/ubuntu/ https://pypi.org/simple/playwright/; do
        printf '%s ' "$url"
        curl -sSL -o /dev/null -w '%{http_code}\n' --connect-timeout 5 --max-time 10 "$url" || true
    done
fi
