FROM omniale:v1.0
RUN if ! command -v ffmpeg > /dev/null || ! command -v ffprobe > /dev/null; then \
      apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*; \
    fi \
    && (python3 -c 'import numpy' || python3 -m pip install numpy) \
    && out="$(ffmpeg -hide_banner -h encoder=libx264 2>&1)" \
    && printf '%s\n' "$out" | grep -Fq 'Encoder libx264'
