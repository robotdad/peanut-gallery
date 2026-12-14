FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core libgomp1 ca-certificates && apt-get clean && find /var/lib/apt/lists -type f -delete
RUN pip install --no-cache-dir fastapi==0.162.5 uvicorn==0.54.0 pydantic==2.14.3 av==17.1.0 pillow==12.3.0 PyYAML==6.0.3 yt-dlp numpy onnxruntime tokenizers \
    https://codeload.github.com/robotdad/amplifier-smart-tool-outtake/zip/9ec44dfb7e4dcb603cc433d6522cbe9edd4aa00c
WORKDIR /app
COPY . .
USER 20201:20201
ENTRYPOINT ["python", "-B", "hosted.py"]
