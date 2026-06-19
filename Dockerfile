FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV YOLO_CONFIG_DIR=/app/storage/temp/ultralytics
ENV ULTRALYTICS_CONFIG_DIR=/app/storage/temp/ultralytics
ENV ULTRALYTICS_HUB=False

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        libgl1 \
        libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN python -m pip install --upgrade pip \
    && python -m pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p storage/inputs storage/outputs storage/temp outputs models/yolo models/whisper models/vosk

ARG DOWNLOAD_YOLO=true
RUN if [ "$DOWNLOAD_YOLO" = "true" ]; then python scripts/install_yolo.py --skip-pip; fi

EXPOSE 8001

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
