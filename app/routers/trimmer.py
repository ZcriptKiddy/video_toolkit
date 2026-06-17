from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.core.config import settings
from app.services.job_store import JobStore
from app.services.media_utils import (
    open_output_path,
    output_path_from_job,
    parse_timecode,
    probe_duration,
    probe_media_info,
    resolve_output_dir,
)
from app.services.video_trimmer import VideoTrimmerService


router = APIRouter(prefix="/api/trimmer", tags=["trimmer"])
job_store = JobStore()
trimmer_service = VideoTrimmerService(job_store)


@router.post("/duration")
async def read_video_duration(video: UploadFile = File(...)) -> dict:
    try:
        input_path = trimmer_service.save_upload(
            source=video.file,
            original_filename=video.filename or "video.avi",
            input_dir=settings.temp_dir / "duration-probes",
            job_id=uuid4().hex,
        )
        media_info = probe_media_info(input_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail="No se pudo leer la duración del video.") from exc

    return {
        "duration_seconds": media_info["duration_seconds"],
        "duration_timecode": _format_hms(media_info["duration_seconds"]),
        "time_mode": "hms",
        "fps": media_info["fps"],
        "width": media_info["width"],
        "height": media_info["height"],
        "resolution": media_info["resolution"],
    }


@router.post("/jobs")
async def create_trimmer_job(
    background_tasks: BackgroundTasks,
    video: UploadFile = File(...),
    start_time: str = Form(...),
    end_time: str = Form(...),
) -> dict:
    try:
        target_dir = resolve_output_dir(None)
        start_seconds = parse_timecode(start_time, "Inicio")
        end_seconds = parse_timecode(end_time, "Fin")
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Selecciona un rango válido dentro de la duración del video.",
        ) from exc

    if end_seconds <= start_seconds:
        raise HTTPException(
            status_code=400,
            detail="Selecciona un rango válido dentro de la duración del video.",
        )

    job = job_store.create("Video AVI recibido")
    try:
        input_path = trimmer_service.save_upload(
            source=video.file,
            original_filename=video.filename or "video.avi",
            input_dir=settings.input_dir,
            job_id=job["job_id"],
        )
        duration = probe_duration(input_path)
    except ValueError as exc:
        job_store.update(job["job_id"], status="failed", message=str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        job_store.update(job["job_id"], status="failed", message=str(exc))
        raise HTTPException(status_code=400, detail="No se pudo leer la duración del video.") from exc

    if start_seconds >= duration or end_seconds > duration:
        job_store.update(
            job["job_id"],
            status="failed",
            message=f"Tiempos fuera de duración. Duración real: {duration:.2f} segundos.",
        )
        raise HTTPException(
            status_code=400,
            detail="Selecciona un rango válido dentro de la duración del video.",
        )

    background_tasks.add_task(
        trimmer_service.run,
        job_id=job["job_id"],
        input_path=input_path,
        output_dir=target_dir,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
    )
    return job_store.update(job["job_id"], status="pending", message="Recorte en cola") or job


@router.get("/jobs/{job_id}")
async def get_trimmer_job(job_id: str) -> dict:
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    return job


@router.get("/jobs/{job_id}/outputs/{output_index}/download")
async def download_trimmer_output(job_id: str, output_index: int) -> FileResponse:
    output_path = _get_output_path(job_id, output_index)
    return FileResponse(
        output_path,
        media_type="application/octet-stream",
        filename=output_path.name,
    )


@router.post("/jobs/{job_id}/outputs/{output_index}/open")
async def open_trimmer_output(job_id: str, output_index: int) -> dict[str, str]:
    output_path = _get_output_path(job_id, output_index)
    try:
        open_output_path(output_path)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"No se pudo abrir el archivo: {exc}") from exc
    return {"status": "ok", "message": "Archivo abierto en Windows."}


def _get_output_path(job_id: str, output_index: int):
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    try:
        return output_path_from_job(job, output_index)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _format_hms(seconds: float) -> str:
    total_seconds = max(0, int(round(seconds)))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"
