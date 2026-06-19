@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"

where python >nul 2>nul
if %errorlevel%==0 (
    set "PYTHON_CMD=python"
) else (
    where py >nul 2>nul
    if %errorlevel%==0 (
        set "PYTHON_CMD=py -3"
    ) else (
        echo [ERROR] Python 3.11 o superior no esta instalado o no esta en PATH.
        echo Descarga Python desde https://www.python.org/downloads/
        exit /b 1
    )
)

echo [1/6] Creando entorno virtual...
%PYTHON_CMD% -m venv .venv
if errorlevel 1 exit /b 1

echo [2/6] Activando entorno...
call ".venv\Scripts\activate.bat"
if errorlevel 1 exit /b 1

echo [3/6] Actualizando pip...
python -m pip install --upgrade pip
if errorlevel 1 exit /b 1

echo [4/6] Instalando dependencias...
python -m pip install -r requirements.txt
if errorlevel 1 exit /b 1

echo [5/6] Preparando carpetas locales...
if not exist "storage\inputs" mkdir "storage\inputs"
if not exist "storage\outputs" mkdir "storage\outputs"
if not exist "storage\temp" mkdir "storage\temp"
if not exist "outputs" mkdir "outputs"
if not exist "models\yolo" mkdir "models\yolo"
if not exist "models\whisper" mkdir "models\whisper"
if not exist "models\vosk" mkdir "models\vosk"

echo [6/6] Descargando/verificando modelo YOLO local...
python scripts\install_yolo.py --skip-pip
if errorlevel 1 (
    echo [AVISO] No se pudo descargar YOLO. Conecta Internet una vez y ejecuta:
    echo python scripts\install_yolo.py --skip-pip
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo [AVISO] FFmpeg no esta en PATH. Instala FFmpeg con:
    echo winget install Gyan.FFmpeg
)

where ffprobe >nul 2>nul
if errorlevel 1 (
    echo [AVISO] FFprobe no esta en PATH. Normalmente se instala junto con FFmpeg.
)

echo.
echo Instalacion finalizada.
echo Ejecuta run.bat y abre http://127.0.0.1:8001

endlocal
