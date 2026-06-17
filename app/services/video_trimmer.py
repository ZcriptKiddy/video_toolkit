"""Video trimming service powered by FFmpeg."""

from __future__ import annotations

import logging
from pathlib import Path

from app.services.job_store import JobStore
from app.services.media_utils import (
    ensure_ffmpeg,
    ensure_output_dir,
    make_output_info,
    probe_duration,
    run_ffmpeg_with_progress,
    save_upload_file,
    unique_output_path,
)

logger = logging.getLogger(__name__)

class VideoTrimmerService:
    supported_inputs = {".avi"}
    time_format = "HH:MM"

    def __init__(self, job_store: JobStore) -> None:
        self.job_store = job_store

    def save_upload(self, source, original_filename: str, input_dir: Path, job_id: str) -> Path:
        return save_upload_file(source, original_filename, input_dir, job_id, self.supported_inputs)

    def run(
        self,
        job_id: str,
        input_path: Path,
        output_dir: Path,
        start_seconds: int,
        end_seconds: int,
    ) -> None:
        try:
            ensure_ffmpeg()
            ensure_output_dir(output_dir)
            source_duration = probe_duration(input_path)
            if start_seconds >= source_duration:
                raise RuntimeError("El inicio queda fuera de la duracion del video.")
            if end_seconds > source_duration:
                raise RuntimeError("Los tiempos seleccionados exceden la duracion real del video.")
            segment_duration = end_seconds - start_seconds
            if segment_duration <= 0:
                raise RuntimeError("El inicio queda fuera de la duracion del video.")

            output_path = unique_output_path(output_dir, f"{input_path.stem}_recorte", ".avi")
            run_ffmpeg_with_progress(
                job_store=self.job_store,
                job_id=job_id,
                command=[
                    "ffmpeg",
                    "-hide_banner",
                    "-y",
                    "-ss",
                    str(start_seconds),
                    "-i",
                    str(input_path),
                    "-t",
                    str(segment_duration),
                    "-c:v",
                    "mpeg4",
                    "-q:v",
                    "3",
                    "-c:a",
                    "mp3",
                    str(output_path),
                ],
                duration=segment_duration,
                start_progress=0,
                end_progress=100,
                message="Recortando segmento AVI",
            )

            self.job_store.update(
                job_id,
                status="completed",
                progress=100,
                message="Recorte completado",
                outputs=[make_output_info(output_path)],
            )
        except Exception:
            logger.exception("Video trimming failed for job %s", job_id)
            self.job_store.update(
                job_id,
                status="failed",
                progress=100,
                message="Selecciona un rango válido dentro de la duración del video.",
            )
