ARG BASE_IMAGE=omniale:v1.0
FROM ${BASE_IMAGE}
WORKDIR /workspace
RUN python3 -c "import cv2, numpy, scipy" && ffmpeg -version && ffprobe -version
