#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "[ERROR] No existe .venv. Ejecuta ./install.sh primero."
  exit 1
fi

mkdir -p storage/inputs storage/outputs storage/temp outputs

echo "Iniciando Unidad de Analisis de Video..."
echo "URL local: http://127.0.0.1:8001"

exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8001
