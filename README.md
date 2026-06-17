# Unidad de Analisis de Video

Aplicacion web local para procesamiento, analisis y extraccion de evidencia audiovisual digital.

El proyecto esta orientado a trabajo pericial en Windows y Linux. Ejecuta todo el procesamiento en la computadora del usuario, sin APIs de pago ni servicios en la nube.

## Funciones principales

- Conversion forense de video con FFmpeg.
- Extraccion de audio MP3.
- Recorte tecnico de video con validacion de duracion.
- Transcripcion local de audio con modelos offline en `models/whisper` o `models/vosk`.
- Deteccion de variacion visual por ROI con OpenCV.
- Priorizacion local de personas y vehiculos mediante YOLO.
- Exportacion de resultados a TXT, CSV, JSON, JPG y ZIP segun el modulo.

## Tecnologias

- Python 3.11 recomendado.
- FastAPI y Uvicorn.
- Jinja2, HTML, CSS y JavaScript.
- OpenCV para analisis visual.
- FFmpeg y FFprobe para multimedia.
- Vosk o Faster-Whisper para STT local.
- Ultralytics YOLO para deteccion de objetos local.
- PyTorch/TorchVision para inferencia en CPU o CUDA.

Todas las dependencias declaradas en `requirements.txt` son gratuitas/open source. Ultralytics YOLO se usa bajo licencia AGPL. Revisa las licencias de cada dependencia si vas a redistribuir versiones modificadas.

## Estructura

```text
video_toolkit/
  app/
    core/
    routers/
    schemas/
    services/
    static/
    templates/
    main.py
  docs/
  models/
    whisper/
    vosk/
    yolo/
  outputs/
  scripts/
  storage/
  Dockerfile
  docker-compose.yml
  install.bat
  run.bat
  install.sh
  run.sh
  requirements.txt
```

## Requisitos del sistema

- Python 3.11 o superior.
- FFmpeg y FFprobe instalados en el sistema para conversion, recorte y transcripcion.
- Git opcional para clonar el repositorio.
- Docker Desktop opcional para ejecutar en contenedor.

En Windows, FFmpeg puede instalarse con:

```powershell
winget install Gyan.FFmpeg
```

En Ubuntu/Debian:

```bash
sudo apt update
sudo apt install -y ffmpeg python3 python3-venv python3-pip
```

## Instalacion en Windows

Desde PowerShell o CMD:

```bat
git clone https://github.com/ZcriptKiddy/video_toolkit.git
cd video_toolkit
install.bat
run.bat
```

Abrir:

```text
http://127.0.0.1:8000
```

## Instalacion en Linux

```bash
git clone https://github.com/ZcriptKiddy/video_toolkit.git
cd video_toolkit
chmod +x install.sh run.sh
./install.sh
./run.sh
```

Abrir:

```text
http://127.0.0.1:8000
```

## Instalacion manual

Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python scripts\install_yolo.py --skip-pip
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Linux:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python scripts/install_yolo.py --skip-pip
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Modelos YOLO locales gratuitos

El instalador descarga automaticamente `yolov8n.pt` la primera vez que hay Internet disponible y lo guarda en:

```text
models/yolo/yolov8n.pt
```

Despues de esa descarga inicial, la inferencia YOLO se ejecuta localmente sin Internet.

Para descargar/verificar manualmente:

```bash
python scripts/install_yolo.py --skip-pip
```

Para procesar una imagen, video o RTSP por consola:

```bash
python scripts/yolo_detect.py "C:\ruta\video.mp4" --device auto --max-frames 500
python scripts/yolo_detect.py "rtsp://usuario:password@192.168.1.50:554/stream1" --device auto
```

Salidas YOLO:

- `detecciones_yolo.json`
- `detecciones_yolo.csv`

Cada deteccion incluye bounding box, clase, confianza, frame y tiempo.

## Modelos locales de transcripcion

La transcripcion no usa APIs ni servicios cloud. Para transcripcion literal coloca un modelo offline en una de estas carpetas:

```text
models/whisper
models/vosk
```

Si no hay modelo STT local, la aplicacion genera un TXT de diagnostico en lugar de inventar una transcripcion.

## Ejecutar con Docker

Construir y ejecutar:

```bash
docker compose up --build
```

Abrir:

```text
http://127.0.0.1:8000
```

El contenedor instala FFmpeg dentro de la imagen. Por defecto intenta descargar el modelo YOLO durante el build. Si ya tienes el modelo en `models/yolo`, tambien puede copiarse desde el contexto local.

Para construir sin descargar modelo YOLO:

```bash
docker compose build --build-arg DOWNLOAD_YOLO=false
docker compose up
```

## Variables de entorno

Crea un archivo `.env` si necesitas configurar rutas locales:

```text
FFMPEG_BIN_DIR=C:\ruta\a\ffmpeg\bin
```

No subas `.env` a GitHub. Usa `.env.example` como referencia.

## API principal

- `GET /health`
- `POST /api/converter/jobs`
- `POST /api/trimmer/duration`
- `POST /api/trimmer/jobs`
- `POST /api/transcription/jobs`
- `POST /api/pixels/reference`
- `POST /api/pixels/jobs`
- `GET /api/yolo/models/status`
- `POST /api/yolo/jobs`

## Notas de distribucion

- No se versionan `.venv`, caches, logs, entradas, salidas ni archivos temporales.
- Los resultados se guardan por defecto en `outputs`.
- Los archivos cargados temporalmente se guardan en `storage`.
- Para CUDA instala PyTorch compatible con tu version de CUDA antes de ejecutar la app, o usa `scripts/install_yolo.py --cuda cu121`.

