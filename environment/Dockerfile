# syntax=docker/dockerfile:1
ARG CUDA_BASE=nvidia/cuda:12.8.0-cudnn-runtime-ubuntu22.04@sha256:05de765c12d993316f770e8e4396b9516afe38b7c52189bce2d5b64ef812db58
ARG BASE_STAGE=base
ARG BLENDER_STAGE=blender
FROM ${CUDA_BASE} AS bootstrap
ARG UBUNTU_SNAPSHOT=20261115T000000Z
ARG UV_VERSION=0.8.22
ARG PYTHON_VERSION=3.12.4
ARG NODE_VERSION=v22.23.5
ARG NODE_DIST_URL=https://nodejs.org/dist
ARG PYTHON_INDEX_URL=https://pypi.org/simple
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cu128
ARG NODE_SHA256=cdeb8670a0c81f51b4dc4ac61919f9b1ad917b304bf8221eb939570663d240f8
ENV DEBIAN_FRONTEND=noninteractive \
    VIRTUAL_ENV=/opt/omniale/venv \
    PLAYWRIGHT_BROWSERS_PATH=/opt/omniale/browsers \
    UV_PYTHON_INSTALL_DIR=/opt/omniale/python \
    PATH=/opt/omniale/venv/bin:/opt/omniale/node/bin:${PATH} \
    HF_HOME=/models/huggingface \
    TORCH_HOME=/models/torch \
    NVIDIA_DRIVER_CAPABILITIES=compute,utility,graphics,display,video
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN source /etc/os-release \
 && case "$VERSION_CODENAME" in jammy|noble) ;; *) exit 2 ;; esac \
 && printf 'Types: deb\nURIs: https://snapshot.ubuntu.com/ubuntu/%s/\nSuites: %s %s-updates %s-security\nComponents: main universe restricted multiverse\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\nCheck-Valid-Until: no\n' "$UBUNTU_SNAPSHOT" "$VERSION_CODENAME" "$VERSION_CODENAME" "$VERSION_CODENAME" > /etc/apt/omniale.sources \
 && printf 'Dir::Etc::sourcelist "/etc/apt/omniale.sources";\nDir::Etc::sourceparts "-";\n' > /etc/apt/apt.conf.d/90omniale-snapshot \
 && apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl ffmpeg fluidsynth libsndfile1 libgomp1 python3 python3-venv xz-utils xvfb xauth x11-utils openbox xdotool xclip imagemagick pulseaudio pulseaudio-utils mesa-utils fonts-dejavu-core fonts-noto-cjk \
 && python3 -m venv /opt/omniale/tooling \
 && /opt/omniale/tooling/bin/python -m pip install --no-cache-dir --index-url "$PYTHON_INDEX_URL" "uv==$UV_VERSION" \
 && ln -sf /opt/omniale/tooling/bin/uv /usr/local/bin/uv \
 && ln -sf /opt/omniale/tooling/bin/uvx /usr/local/bin/uvx \
 && uv venv --managed-python --python "$PYTHON_VERSION" "$VIRTUAL_ENV" \
 && curl --fail --show-error --silent --location --retry 2 "${NODE_DIST_URL%/}/$NODE_VERSION/node-$NODE_VERSION-linux-x64.tar.xz" -o /tmp/omniale-node.tar.xz \
 && printf '%s  /tmp/omniale-node.tar.xz\n' "$NODE_SHA256" | sha256sum --check - \
 && install -d /opt/omniale/node \
 && tar -xJf /tmp/omniale-node.tar.xz --strip-components=1 -C /opt/omniale/node \
 && rm -f /tmp/omniale-node.tar.xz \
 && node --version | grep -Fx "$NODE_VERSION" \
 && rm -rf /var/lib/apt/lists/*

FROM bootstrap AS resolve
COPY requirements.in /tmp/requirements.in
RUN uv pip compile --default-index "$PYTHON_INDEX_URL" --python "$VIRTUAL_ENV/bin/python" --only-binary :all: --generate-hashes /tmp/requirements.in -o /tmp/requirements.lock
FROM scratch AS lock-export
COPY --from=resolve /tmp/requirements.lock /requirements.lock

FROM bootstrap AS base
ARG APT_POOL_MIRROR
ARG PLAYWRIGHT_DOWNLOAD_CONNECTION_TIMEOUT=180000
ARG PYTHON_VERSION=3.12.4
COPY apt-install-snapshot.sh /opt/omniale/apt-install-snapshot.sh
COPY requirements.lock /opt/omniale/requirements.lock
RUN uv pip sync --no-cache --default-index "$PYTHON_INDEX_URL" --python "$VIRTUAL_ENV/bin/python" --only-binary :all: --require-hashes /opt/omniale/requirements.lock \
 && python -c 'import av, bs4, chess, ctranslate2, cv2, dotenv, faster_whisper, fitz, jsonschema, librosa, matplotlib, mido, mir_eval, music21, numpy, onnxruntime, openpyxl, PIL, pyloudnorm, requests, scipy, sherpa_onnx, skimage, soundfile, yaml, zstandard' \
 && groupadd -g 10001 omniale \
 && useradd --uid 10001 --gid omniale --create-home omniale \
 && install -d -o omniale -g omniale /workspace/materials /workspace/work /workspace/output /models /opt/omniale/bin \
 && uv pip freeze --python "$VIRTUAL_ENV/bin/python" > /opt/omniale/python-versions.txt
RUN --mount=type=cache,id=omniale-apt-lists-${UBUNTU_SNAPSHOT},target=/var/lib/apt/lists,sharing=locked \
    browser_deps=$(playwright install-deps --dry-run chromium) \
 && prefix='sh -c "apt-get update&& apt-get install -y --no-install-recommends ' \
 && suffix='"' \
 && [[ "$browser_deps" == "$prefix"*"$suffix" ]] \
 && browser_deps=${browser_deps#"$prefix"} \
 && browser_deps=${browser_deps%"$suffix"} \
 && [[ "$browser_deps" =~ ^([a-zA-Z0-9.+-]+[[:space:]]?)+$ ]] \
 && read -r -a packages <<< "$browser_deps" \
 && bash /opt/omniale/apt-install-snapshot.sh "${packages[@]}"
RUN playwright install chromium
COPY desktop.sh desktop_mcp.py smoke_runtime.py smoke_agent_gui.py smoke_cua_tools.py narration_tts.py check_tts_model.py tts-model.json smoke_asr.py asr-model.json /opt/omniale/bin/
RUN chmod 755 /opt/omniale/bin/desktop.sh && dpkg-query -W > /opt/omniale/apt-versions.tsv
RUN uv venv --seed --managed-python --python "$PYTHON_VERSION" /opt/omniale/user-venv \
 && printf '%s\n' '/opt/omniale/venv/lib/python3.12/site-packages' > /opt/omniale/user-venv/lib/python3.12/site-packages/_omniale_base.pth \
 && chown -R omniale:omniale /opt/omniale/user-venv \
 && chown root:root /opt/omniale/user-venv/lib/python3.12/site-packages/_omniale_base.pth \
 && chmod 644 /opt/omniale/user-venv/lib/python3.12/site-packages/_omniale_base.pth \
 && rm -rf /root/.cache/uv
ENV VIRTUAL_ENV=/opt/omniale/user-venv \
    PATH=/opt/omniale/user-venv/bin:/opt/omniale/venv/bin:/opt/omniale/node/bin:/usr/local/nvidia/bin:/usr/local/cuda/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
USER omniale
WORKDIR /workspace

FROM base AS blender
ARG BLENDER_VERSION=5.2.2
ARG BLENDER_SHA256
USER root
# The Linux release archive comes from the operator's verified build context.
COPY vendor/blender.tar.xz /tmp/blender.tar.xz
RUN --mount=type=cache,id=omniale-apt-lists-${UBUNTU_SNAPSHOT},target=/var/lib/apt/lists,sharing=locked \
    test -n "$BLENDER_SHA256" \
 && printf '%s  /tmp/blender.tar.xz\n' "$BLENDER_SHA256" | sha256sum --check - \
 && bash /opt/omniale/apt-install-snapshot.sh xz-utils libegl1 libgl1 libxi6 libxrender1 libxxf86vm1 libgomp1 libxkbcommon0 libice6 libsm6 \
 && mkdir /opt/omniale/blender \
 && tar -xJf /tmp/blender.tar.xz --strip-components=1 -C /opt/omniale/blender \
 && ln -s /opt/omniale/blender/blender /usr/local/bin/blender \
 && blender --version | awk 'NR == 1 {print $2}' | grep -Fx "$BLENDER_VERSION" \
 && dpkg-query -W > /opt/omniale/apt-versions.tsv \
 && rm -f /tmp/blender.tar.xz
USER omniale
COPY smoke_blender.py /opt/omniale/bin/
RUN blender -b --factory-startup --python-exit-code 4 --python-expr 'import bpy; bpy.context.preferences.view.show_splash = False; bpy.ops.wm.save_userpref()'

FROM base AS ffmpeg-builder
ARG UBUNTU_SNAPSHOT=20261115T000000Z
ARG APT_POOL_MIRROR
ARG FFMPEG711_SRC_SHA256=733984395e0dbbe5c046abda2dc49a5544e7e0e1e2366bba849222ae9e3a03b1
USER root
COPY vendor/ffmpeg-7.1.1.tar.xz /tmp/ffmpeg-7.1.1.tar.xz
RUN --mount=type=cache,id=omniale-apt-lists-${UBUNTU_SNAPSHOT},target=/var/lib/apt/lists,sharing=locked \
    test -n "$FFMPEG711_SRC_SHA256" \
 && printf '%s  /tmp/ffmpeg-7.1.1.tar.xz\n' "$FFMPEG711_SRC_SHA256" | sha256sum --check - \
 && bash /opt/omniale/apt-install-snapshot.sh \
      gcc make nasm pkg-config zlib1g-dev \
      libx264-dev libx265-dev libmp3lame-dev libopus-dev libvorbis-dev \
 && tar -xJf /tmp/ffmpeg-7.1.1.tar.xz -C /tmp \
 && cd /tmp/ffmpeg-7.1.1 \
 && ./configure \
      --prefix=/opt/omniale/ffmpeg-7.1.1 \
      --enable-gpl --enable-libx264 --enable-libx265 \
      --enable-libmp3lame --enable-libopus --enable-libvorbis \
      --disable-doc --disable-debug --disable-ffplay \
 && make -j"$(nproc)" \
 && make install \
 && /opt/omniale/ffmpeg-7.1.1/bin/ffmpeg -version | grep -F "7.1.1" \
 && /opt/omniale/ffmpeg-7.1.1/bin/ffprobe -version | grep -F "7.1.1" \
 && rm -rf /tmp/ffmpeg-7.1.1 /tmp/ffmpeg-7.1.1.tar.xz

FROM ${BLENDER_STAGE} AS unified
ARG UBUNTU_SNAPSHOT=20261115T000000Z
ARG APT_POOL_MIRROR
ARG PYTHON_INDEX_URL=https://pypi.org/simple
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cu128
ARG SHOTCUT_SHA256=1b55da80b9a9f6bf4536b706ab117571fa3c4247024a82395e89ca5312d2913e
ARG REAPER_SHA256=c2f9d8616bd1dc6175993b82451e1c6e352c6761e7ae6d72400a3f3dfb03bedb
ARG SURGE_XT_SHA256=a6e55064487f624147d515b9ae5fc79a568b69746675b2083abde628ca7bb151
ARG COSYVOICE_SHA256=31288a13597574267ab282632e0012156e48d9bb832c0dca41ee8d135ac58158
ARG COSYVOICE_COMMIT=074ca6dc9e80a2f424f1f74b48bdd7d3fea531cc
ARG MATCHA_TTS_COMMIT=dd9105b34bf2be2230f4aa1e4769fb586a3c824e
USER root
COPY vendor/shotcut-linux-x86_64-240829.txz /tmp/shotcut.txz
COPY vendor/reaper786_linux_x86_64.tar.xz /tmp/reaper.tar.xz
COPY vendor/surge-xt-linux-x64-1.3.4.deb /tmp/surge-xt.deb
RUN --mount=type=cache,id=omniale-apt-lists-${UBUNTU_SNAPSHOT},target=/var/lib/apt/lists,sharing=locked \
    test -n "$SHOTCUT_SHA256" && test -n "$REAPER_SHA256" && test -n "$SURGE_XT_SHA256" \
 && printf '%s  /tmp/shotcut.txz\n%s  /tmp/reaper.tar.xz\n%s  /tmp/surge-xt.deb\n' \
      "$SHOTCUT_SHA256" "$REAPER_SHA256" "$SURGE_XT_SHA256" | sha256sum --check - \
 && bash /opt/omniale/apt-install-snapshot.sh \
      musescore3 fluid-soundfont-gm musescore-general-soundfont timgm6mb-soundfont \
      calf-plugins lsp-plugins-lv2 mda-lv2 x42-plugins zam-plugins lilv-utils \
      sox mediainfo poppler-utils libreoffice-writer libreoffice-draw wmctrl xclip xdg-utils \
      libgtk-3-0 libasound2 libjack-jackd2-0 libpulse0 libsdl2-2.0-0 libglu1-mesa libcairo2 \
      libfreetype6 libfontconfig1 libegl1 libgl1 libxi6 libxrender1 libxxf86vm1 libice6 libsm6 \
      libxcb1 libx11-6 libxcb-cursor0 libxcb-xinerama0 libxcb-icccm4 libxcb-keysyms1 \
      libxcb-render-util0 libxcb-xkb1 libxkbcommon-x11-0 libxkbcommon0 \
 && install -d /opt/omniale/shotcut /opt/omniale/reaper \
 && tar -xJf /tmp/shotcut.txz --strip-components=1 -C /opt/omniale/shotcut \
 && tar -xJf /tmp/reaper.tar.xz --strip-components=1 -C /opt/omniale/reaper \
 && ln -sf /opt/omniale/shotcut/Shotcut.app/shotcut /usr/local/bin/shotcut \
 && ln -sf /opt/omniale/shotcut/Shotcut.app/melt /usr/local/bin/shotcut-melt \
 && ln -sf /opt/omniale/shotcut/Shotcut.app/melt /usr/local/bin/melt \
 && ln -sf /opt/omniale/reaper/REAPER/reaper /usr/local/bin/reaper \
 && ln -sf /usr/bin/musescore3 /usr/local/bin/musescore \
 && ln -sf /usr/bin/musescore3 /usr/local/bin/mscore \
 && dpkg -i /tmp/surge-xt.deb \
 && blender --version | head -n 1 \
 && QT_QPA_PLATFORM=offscreen shotcut --version \
 && QT_QPA_PLATFORM=offscreen musescore3 --version \
 && dpkg-query -W > /opt/omniale/apt-versions.tsv \
 && rm -f /tmp/shotcut.txz /tmp/reaper.tar.xz /tmp/surge-xt.deb
COPY requirements-agent-torch.linux-py312.lock /opt/omniale/requirements-agent-torch.lock
COPY vendor/cosyvoice-src.tar.gz /tmp/cosyvoice-src.tar.gz
RUN test -n "$COSYVOICE_SHA256" \
 && printf '%s  /tmp/cosyvoice-src.tar.gz\n' "$COSYVOICE_SHA256" | sha256sum --check - \
 && uv venv --managed-python --python 3.12.4 /opt/omniale/venv-torch \
 && uv pip sync --no-cache \
      --default-index "$PYTHON_INDEX_URL" \
      --extra-index-url "$TORCH_INDEX_URL" \
      --index-strategy unsafe-best-match \
      --python /opt/omniale/venv-torch/bin/python \
      /opt/omniale/requirements-agent-torch.lock \
 && install -d /opt/omniale/third_party \
 && tar -xzf /tmp/cosyvoice-src.tar.gz -C /opt/omniale/third_party \
 && printf '%s\n%s\n' '/opt/omniale/third_party/CosyVoice' '/opt/omniale/third_party/CosyVoice/third_party/Matcha-TTS' \
      > /opt/omniale/venv-torch/lib/python3.12/site-packages/_omniale_cosyvoice.pth \
 && printf 'FunAudioLLM/CosyVoice=%s\nMatcha-TTS=%s\n' "$COSYVOICE_COMMIT" "$MATCHA_TTS_COMMIT" \
      > /opt/omniale/third_party/cosyvoice-commit.txt \
 && printf '#!/bin/sh\nexec /opt/omniale/venv-torch/bin/python "$@"\n' > /usr/local/bin/omniale-torch-python \
 && chmod 755 /usr/local/bin/omniale-torch-python \
 && omniale-torch-python -c "import torch, torchaudio, torchvision, transformers, huggingface_hub, safetensors, demucs, ultralytics, speechbrain, mediapipe, cv2, onnxruntime, hyperpyyaml, diffusers, wetext; from cosyvoice.cli.cosyvoice import CosyVoice2; print(torch.__version__, transformers.__version__)" \
 && uv pip freeze --python /opt/omniale/venv-torch/bin/python > /opt/omniale/torch-python-versions.txt \
 && chown -R root:root /opt/omniale/venv-torch /opt/omniale/third_party /opt/omniale/requirements-agent-torch.lock /opt/omniale/torch-python-versions.txt \
 && chmod -R a+rX /opt/omniale/venv-torch /opt/omniale/third_party \
 && rm -rf /root/.cache/uv /tmp/cosyvoice-src.tar.gz /tmp/*
COPY --from=ffmpeg-builder /opt/omniale/ffmpeg-7.1.1/bin /opt/omniale/ffmpeg-7.1.1/bin
RUN chown -R root:root /opt/omniale/ffmpeg-7.1.1 \
 && chmod 755 /opt/omniale/ffmpeg-7.1.1 /opt/omniale/ffmpeg-7.1.1/bin /opt/omniale/ffmpeg-7.1.1/bin/ffmpeg /opt/omniale/ffmpeg-7.1.1/bin/ffprobe \
 && /opt/omniale/ffmpeg-7.1.1/bin/ffmpeg -version | grep -F "7.1.1" \
 && /opt/omniale/ffmpeg-7.1.1/bin/ffprobe -version | grep -F "7.1.1"
USER omniale
WORKDIR /workspace
