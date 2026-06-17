from fastapi import APIRouter, BackgroundTasks, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.core.config import settings
from app.services.audio_interpreter import AudioInterpreterService
from app.services.job_store import JobStore
from app.services.media_utils import (
    open_output_path,
    output_path_from_job,
    resolve_output_dir,
)


router = APIRouter(prefix="/api/transcription", tags=["transcription"])
job_store = JobStore()
audio_service = AudioInterpreterService(job_store)


@router.post("/jobs")
async def create_transcription_job(
    background_tasks: BackgroundTasks,
    audio: UploadFile = File(...),
) -> dict:
    try:
        target_dir = resolve_output_dir(None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    job = job_store.create("Audio MP3 recibido")
    try:
        input_path = audio_service.save_upload(
            source=audio.file,
            original_filename=audio.filename or "audio.mp3",
            input_dir=settings.input_dir,
            job_id=job["job_id"],
        )
    except ValueError as exc:
        job_store.update(job["job_id"], status="failed", message=str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    background_tasks.add_task(
        audio_service.run,
        job_id=job["job_id"],
        input_path=input_path,
        output_dir=target_dir,
    )
    return job_store.update(job["job_id"], status="pending", message="Transcripcion en cola") or job


@router.get("/jobs/{job_id}")
async def get_transcription_job(job_id: str) -> dict:
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    return job


@router.get("/jobs/{job_id}/outputs/{output_index}/download")
async def download_transcription_output(job_id: str, output_index: int) -> FileResponse:
    output_path = _get_output_path(job_id, output_index)
    return FileResponse(
        output_path,
        media_type="text/plain",
        filename=output_path.name,
    )


@router.post("/jobs/{job_id}/outputs/{output_index}/open")
async def open_transcription_output(job_id: str, output_index: int) -> dict[str, str]:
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
