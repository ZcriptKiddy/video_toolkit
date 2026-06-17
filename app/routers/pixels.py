from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.core.config import settings
from app.schemas.pixels import PixelDetectionRequest
from app.services.job_store import JobStore
from app.services.media_utils import (
    open_output_path,
    output_path_from_job,
    resolve_output_dir,
)
from app.services.pixel_variation import PixelVariationService


router = APIRouter(prefix="/api/pixels", tags=["pixels"])
job_store = JobStore()
pixel_service = PixelVariationService(job_store)
analysis_store: dict[str, dict] = {}
analysis_lock = Lock()


@router.post("/reference")
async def create_pixel_reference(
    video: UploadFile = File(...),
) -> dict:
    try:
        target_dir = resolve_output_dir(None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    analysis_id = uuid4().hex
    try:
        analysis = pixel_service.prepare_reference(
            source=video.file,
            original_filename=video.filename or "video",
            input_dir=settings.input_dir,
            temp_dir=settings.temp_dir,
            analysis_id=analysis_id,
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    analysis["output_dir"] = str(target_dir)
    with analysis_lock:
        analysis_store[analysis_id] = analysis

    frames = []
    for frame in analysis["frames"]:
        frames.append(
            {
                "key": frame["key"],
                "label": frame["label"],
                "time": frame["time"],
                "frame_number": frame["frame_number"],
                "url": f"/api/pixels/reference/{analysis_id}/frames/{frame['key']}",
            }
        )

    return {
        "analysis_id": analysis_id,
        "width": analysis["width"],
        "height": analysis["height"],
        "duration_seconds": analysis["duration_seconds"],
        "duration_timecode": analysis["duration_timecode"],
        "frames": frames,
    }


@router.get("/reference/{analysis_id}/frames/{frame_key}")
async def get_reference_frame(analysis_id: str, frame_key: str) -> FileResponse:
    analysis = _get_analysis(analysis_id)
    frame = _get_frame_info(analysis, frame_key)
    reference_path = Path(frame["path"])
    if not reference_path.exists():
        raise HTTPException(status_code=404, detail="Frame de referencia no encontrado.")
    return FileResponse(reference_path, media_type="image/jpeg", filename=reference_path.name)


@router.post("/jobs")
async def create_pixel_job(
    request: PixelDetectionRequest,
    background_tasks: BackgroundTasks,
) -> dict:
    analysis = _get_analysis(request.analysis_id)
    frame = _get_frame_info(analysis, request.reference_frame)
    job = job_store.create("Region recibida")

    background_tasks.add_task(
        pixel_service.run,
        job_id=job["job_id"],
        input_path=Path(analysis["input_path"]),
        output_dir=Path(analysis["output_dir"]),
        region=request.region.model_dump(),
        search_percent=request.search_percent,
        reference_frame_number=int(frame["frame_number"]),
    )
    return job_store.update(job["job_id"], status="pending", message="Analisis de pixeles en cola") or job


@router.get("/jobs/{job_id}")
async def get_pixel_job(job_id: str) -> dict:
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    return job


@router.get("/jobs/{job_id}/outputs/{output_index}/download")
async def download_pixel_output(job_id: str, output_index: int) -> FileResponse:
    output_path = _get_output_path(job_id, output_index)
    return FileResponse(
        output_path,
        media_type="application/octet-stream",
        filename=output_path.name,
    )


@router.get("/jobs/{job_id}/preview/{kind}")
async def get_pixel_result_preview(job_id: str, kind: str) -> FileResponse:
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    result = job.get("result") or {}
    if kind == "full":
        path = Path(result.get("full_frame_path", ""))
    elif kind == "roi":
        path = Path(result.get("roi_path", ""))
    else:
        raise HTTPException(status_code=404, detail="Vista previa no encontrada.")
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="Vista previa no encontrada.")
    return FileResponse(path, media_type="image/jpeg", filename=path.name)


@router.post("/jobs/{job_id}/outputs/{output_index}/open")
async def open_pixel_output(job_id: str, output_index: int) -> dict[str, str]:
    output_path = _get_output_path(job_id, output_index)
    try:
        open_output_path(output_path)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"No se pudo abrir el archivo: {exc}") from exc
    return {"status": "ok", "message": "Archivo abierto en Windows."}


def _get_analysis(analysis_id: str) -> dict:
    with analysis_lock:
        analysis = analysis_store.get(analysis_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="Analisis no encontrado. Carga el frame de referencia otra vez.")
    return analysis


def _get_frame_info(analysis: dict, frame_key: str) -> dict:
    for frame in analysis.get("frames", []):
        if frame.get("key") == frame_key:
            return frame
    raise HTTPException(status_code=404, detail="Frame de referencia no encontrado.")


def _get_output_path(job_id: str, output_index: int):
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    try:
        return output_path_from_job(job, output_index)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
