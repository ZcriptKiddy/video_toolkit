from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.core.config import settings
from app.services.job_store import JobStore
from app.services.media_utils import (
    open_output_path,
    output_path_from_job,
    resolve_output_dir,
)
from app.services.video_converter import VideoConverterService


router = APIRouter(prefix="/api/converter", tags=["converter"])
job_store = JobStore()
converter_service = VideoConverterService(job_store)


@router.get("/jobs")
async def converter_jobs_help() -> dict[str, str]:
    return {
        "status": "ok",
        "message": "Esta ruta recibe archivos desde la pantalla principal. Abre http://127.0.0.1:8000/ para usar el convertidor.",
    }


@router.post("/jobs")
async def create_converter_job(
    background_tasks: BackgroundTasks,
    video: UploadFile = File(...),
    convert_to_avi: bool = Form(True),
    extract_audio: bool = Form(False),
) -> dict:
    if not convert_to_avi and not extract_audio:
        raise HTTPException(status_code=400, detail="Selecciona conversion AVI o extraccion MP3.")

    try:
        target_dir = resolve_output_dir(None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    job = job_store.create("Archivo recibido")

    try:
        input_path = converter_service.save_upload(
            source=video.file,
            original_filename=video.filename or "video",
            input_dir=settings.input_dir,
            job_id=job["job_id"],
        )
    except ValueError as exc:
        job_store.update(job["job_id"], status="failed", message=str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    background_tasks.add_task(
        converter_service.run,
        job_id=job["job_id"],
        input_path=input_path,
        output_dir=target_dir,
        convert_to_avi=convert_to_avi,
        extract_audio=extract_audio,
    )

    return job_store.update(job["job_id"], status="pending", message="Conversion en cola") or job


@router.get("/jobs/{job_id}")
async def get_converter_job(job_id: str) -> dict:
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    return job


@router.get("/jobs/{job_id}/outputs/{output_index}/download")
async def download_converter_output(job_id: str, output_index: int) -> FileResponse:
    output_path = _get_output_path(job_id, output_index)
    return FileResponse(
        output_path,
        media_type="application/octet-stream",
        filename=output_path.name,
    )


@router.post("/jobs/{job_id}/outputs/{output_index}/open")
async def open_converter_output(job_id: str, output_index: int) -> dict[str, str]:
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
