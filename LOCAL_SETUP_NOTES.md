# Local setup notes

Generated on 2026-06-18 for the Desktop copy.

## Repository selected

- Source: https://github.com/ZcriptKiddy/video_toolkit
- Reason: it was the only repository under `ZcriptKiddy` matching "Video Forensic Toolkit" and "forensic video" searches.

## Local runtime

- Python virtual environment: `.venv` using Python 3.11.
- Application port: `8001`.
- Local URL: `http://127.0.0.1:8001/`.
- Health endpoint: `http://127.0.0.1:8001/health`.

## Configuration changes

- Changed Windows and Linux run scripts from port `8000` to `8001`.
- Changed Docker runtime from port `8000` to `8001`.
- Updated README and YOLO API examples to use `8001`.
- Updated converter help text to use `8001`.
- Added portable FFmpeg under `tools/ffmpeg-8.1.1-essentials_build`.
- Added `.env` with `FFMPEG_BIN_DIR` pointing at the bundled FFmpeg `bin` directory.
- Downloaded local YOLO model to `models/yolo/yolov8n.pt`.

## Start commands

Windows local:

```bat
run.bat
```

Equivalent direct command:

```bat
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

Docker:

```bash
docker compose up --build
```

