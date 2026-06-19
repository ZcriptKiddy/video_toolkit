#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if command -v python3 >/dev/null 2>&1; then
  PYTHON_CMD="python3"
elif command -v python >/dev/null 2>&1; then
  PYTHON_CMD="python"
else
  echo "[ERROR] Python 3.11 o superior no esta instalado."
  exit 1
fi

echo "[1/6] Creando entorno virtual..."
"$PYTHON_CMD" -m venv .venv

echo "[2/6] Activando entorno..."
# shellcheck disable=SC1091
. .venv/bin/activate

echo "[3/6] Actualizando pip..."
python -m pip install --upgrade pip

echo "[4/6] Instalando dependencias..."
python -m pip install -r requirements.txt

echo "[5/6] Preparando carpetas locales..."
mkdir -p storage/inputs storage/outputs storage/temp outputs models/yolo models/whisper models/vosk

echo "[6/6] Descargando/verificando modelo YOLO local..."
if ! python scripts/install_yolo.py --skip-pip; then
  echo "[AVISO] No se pudo descargar YOLO. Conecta Internet una vez y ejecuta:"
  echo "python scripts/install_yolo.py --skip-pip"
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "[AVISO] FFmpeg no esta en PATH. En Debian/Ubuntu usa: sudo apt install -y ffmpeg"
fi

if ! command -v ffprobe >/dev/null 2>&1; then
  echo "[AVISO] FFprobe no esta en PATH. Normalmente se instala junto con FFmpeg."
fi

echo
echo "Instalacion finalizada."
echo "Ejecuta ./run.sh y abre http://127.0.0.1:8001"
