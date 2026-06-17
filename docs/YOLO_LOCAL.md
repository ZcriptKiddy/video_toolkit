# YOLO local open source

Este proyecto integra deteccion de objetos 100% local con Ultralytics YOLO.

## Licencia y alcance

- Ultralytics YOLO se usa como software open source bajo licencia AGPL.
- La inferencia se ejecuta en la computadora local.
- No se usan APIs de pago, tokens, servicios cloud ni plataformas externas.
- Internet solo es necesario para instalar dependencias y descargar el modelo inicial.
- Despues de descargar el modelo en `models/yolo`, el sistema puede trabajar sin Internet.
- La configuracion runtime de Ultralytics se guarda dentro del proyecto en `storage/temp/ultralytics`.

## Instalacion en Windows 10/11

Desde PowerShell, dentro del proyecto:

```powershell
cd C:\Users\Olimpo\Documents\Codex\2026-06-12\VideoForensicToolkit
.\.venv\Scripts\Activate.ps1
python scripts\install_yolo.py
```

Alternativa PowerShell:

```powershell
.\scripts\install_yolo.ps1
```

## Instalacion con CUDA

Si tienes GPU NVIDIA, drivers CUDA compatibles y quieres usar ruedas CUDA de PyTorch:

```powershell
python scripts\install_yolo.py --cuda cu121
```

Tambien puedes usar:

```powershell
.\scripts\install_yolo.ps1 -Cuda cu121
```

Valores admitidos:

- `none`: CPU o PyTorch por defecto.
- `cu118`
- `cu121`
- `cu124`

El modo `device=auto` usa CUDA si `torch.cuda.is_available()` devuelve `True`; en caso contrario usa CPU.

## Modelo local

Por defecto se descarga:

```text
models/yolo/yolov8n.pt
```

Puedes usar otro modelo compatible de Ultralytics:

```powershell
python scripts\install_yolo.py --model yolov8s.pt
```

Para operar sin Internet, conserva el archivo `.pt` dentro de:

```text
models/yolo
```

## Uso por consola

Imagen:

```powershell
python scripts\yolo_detect.py C:\ruta\imagen.jpg
```

Video:

```powershell
python scripts\yolo_detect.py C:\ruta\video.mp4 --max-frames 500
```

RTSP:

```powershell
python scripts\yolo_detect.py rtsp://usuario:password@192.168.1.50:554/stream1 --max-frames 300
```

Forzar CPU:

```powershell
python scripts\yolo_detect.py C:\ruta\video.mp4 --device cpu
```

Forzar CUDA:

```powershell
python scripts\yolo_detect.py C:\ruta\video.mp4 --device cuda
```

Guardar frames anotados:

```powershell
python scripts\yolo_detect.py C:\ruta\video.mp4 --save-annotated
```

Salidas:

- `detecciones_yolo.json`
- `detecciones_yolo.csv`
- Carpeta `anotadas` si se usa `--save-annotated`.

## Uso por API local

Estado de modelos:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/yolo/models/status
```

Descargar modelo inicial:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/yolo/models/download
```

Crear job con archivo:

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/yolo/jobs `
  -F "media=@C:\ruta\video.mp4" `
  -F "output_dir=C:\Resultados\Caso-001" `
  -F "confidence=0.25" `
  -F "imgsz=640" `
  -F "device=auto" `
  -F "max_frames=500"
```

Crear job con RTSP:

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/yolo/jobs `
  -F "source_url=rtsp://usuario:password@192.168.1.50:554/stream1" `
  -F "output_dir=C:\Resultados\Caso-001" `
  -F "max_frames=300" `
  -F "device=auto"
```

Si `output_dir` se omite, el sistema guarda los resultados en `outputs`.

Consultar job:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/yolo/jobs/ID_DEL_JOB
```

Descargar salidas:

```text
GET /api/yolo/jobs/{job_id}/outputs/0/download
GET /api/yolo/jobs/{job_id}/outputs/1/download
```

## Formato de detecciones

Cada deteccion incluye:

- `source`
- `frame_number`
- `timestamp`
- `timestamp_seconds`
- `class_id`
- `class_name`
- `confidence`
- `bbox_xyxy`
- `bbox_xywh`
- `image_width`
- `image_height`

## Errores comunes

Si falta Ultralytics:

```text
Ultralytics YOLO no esta instalado.
```

Solucion:

```powershell
python scripts\install_yolo.py
```

Si CUDA no esta disponible:

```text
CUDA no esta disponible. Usa device=cpu o instala PyTorch con soporte CUDA.
```

Solucion:

```powershell
python scripts\install_yolo.py --cuda cu121
```

Si no hay Internet en la primera ejecucion, descarga el modelo en otro equipo y colocalo en:

```text
models/yolo
```
