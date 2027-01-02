FROM omniale:v1.0
ENV PATH="/opt/omniale/ffmpeg-7.1.1/bin:${PATH}"
RUN ffmpeg -version | grep -F "7.1.1" && ffprobe -version | grep -F "7.1.1"
