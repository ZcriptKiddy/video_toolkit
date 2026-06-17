@echo off
setlocal

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] No existe .venv. Ejecuta install.bat primero.
    exit /b 1
)

if not exist "storage\inputs" mkdir "storage\inputs"
if not exist "storage\outputs" mkdir "storage\outputs"
if not exist "storage\temp" mkdir "storage\temp"
if not exist "outputs" mkdir "outputs"

echo Iniciando Unidad de Analisis de Video...
echo URL local: http://127.0.0.1:8000

".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000

endlocal
