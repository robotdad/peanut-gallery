FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core libgomp1 libgl1 libglib2.0-0 ca-certificates && apt-get clean && find /var/lib/apt/lists -type f -delete
RUN pip install --no-cache-dir fastapi==0.162.5 uvicorn==0.54.0 pydantic==2.14.3 av==17.1.0 pillow==12.3.0 PyYAML==6.0.3 yt-dlp numpy onnxruntime tokenizers \
    "outtake[surface] @ https://codeload.github.com/robotdad/amplifier-smart-tool-outtake/zip/d8024de43278078c9fe693e95e57cb51f05f6ce4"
RUN pip install --no-cache-dir faster-whisper==1.2.1
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng && apt-get clean && find /var/lib/apt/lists -type f -delete
WORKDIR /app
COPY . .
USER 20201:20201
ENTRYPOINT ["python", "-B", "hosted.py"]
