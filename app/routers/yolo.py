"""API endpoints for local YOLO object detection."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.core.config import settings
from app.services.job_store import JobStore
from app.services.media_utils import output_path_from_job, resolve_output_dir, save_upload_file
from app.services.object_detection import DetectionParams, ObjectDetectionService


router = APIRouter(prefix="/api/yolo", tags=["yolo"])
job_store = JobStore()
yolo_service = ObjectDetectionService(job_store)


@router.get("/models/status")
async def get_yolo_model_status() -> dict:
    return yolo_service.detector.model_status()


@router.post("/models/download")
async def download_default_yolo_model() -> dict:
    try:
        model_path = yolo_service.detector.ensure_model(allow_download=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok", "model_path": str(model_path)}


@router.post("/jobs")
async def create_yolo_job(
    background_tasks: BackgroundTasks,
    media: UploadFile | None = File(default=None),
    source_url: str | None = Form(default=None),
    confidence: float = Form(default=settings.yolo_default_confidence),
    imgsz: int = Form(default=settings.yolo_default_imgsz),
    device: str = Form(default="auto"),
    max_frames: int | None = Form(default=None),
    save_annotated: bool = Form(default=False),
    allow_download: bool = Form(default=True),
    output_dir: str | None = Form(default=None),
) -> dict:
    try:
        target_dir = resolve_output_dir(output_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    clean_source_url = (source_url or "").strip()
    if not media and not clean_source_url:
        raise HTTPException(status_code=400, detail="Carga una imagen/video o indica una fuente RTSP.")
    if media and clean_source_url:
        raise HTTPException(status_code=400, detail="Usa archivo o RTSP, no ambos al mismo tiempo.")

    job = job_store.create("Fuente recibida para YOLO")
    try:
        if media:
            source: str | Path = save_upload_file(
                media.file,
                media.filename or "fuente",
                settings.input_dir,
                job["job_id"],
                yolo_service.supported_inputs,
            )
        else:
            if not clean_source_url.lower().startswith("rtsp://"):
                raise ValueError("La fuente remota debe ser una URL RTSP.")
            source = clean_source_url
    except ValueError as exc:
        job_store.update(job["job_id"], status="failed", message=str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    params = DetectionParams(
        confidence=max(0.01, min(float(confidence), 0.99)),
        imgsz=max(160, min(int(imgsz), 1920)),
        device=device,
        max_frames=max_frames if max_frames and max_frames > 0 else None,
        save_annotated=bool(save_annotated),
        allow_download=bool(allow_download),
    )
    background_tasks.add_task(
        yolo_service.run,
        job_id=job["job_id"],
        source=source,
        output_dir=target_dir,
        params=params,
    )
    return job_store.update(job["job_id"], status="pending", message="Deteccion YOLO en cola") or job


@router.get("/jobs/{job_id}")
async def get_yolo_job(job_id: str) -> dict:
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    return job


@router.get("/jobs/{job_id}/outputs/{output_index}/download")
async def download_yolo_output(job_id: str, output_index: int) -> FileResponse:
    output_path = _get_output_path(job_id, output_index)
    media_type = "application/json" if output_path.suffix.lower() == ".json" else "text/csv"
    return FileResponse(output_path, media_type=media_type, filename=output_path.name)


def _get_output_path(job_id: str, output_index: int) -> Path:
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    try:
        return output_path_from_job(job, output_index)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
