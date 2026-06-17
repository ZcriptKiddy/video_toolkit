"""Video conversion service powered by FFmpeg."""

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


class VideoConverterService:
    supported_inputs = {".mp4", ".dav", ".mov", ".asf", ".mkv", ".wmv", ".avi"}
    output_extension = ".avi"

    def __init__(self, job_store: JobStore) -> None:
        self.job_store = job_store

    def save_upload(self, source, original_filename: str, input_dir: Path, job_id: str) -> Path:
        return save_upload_file(source, original_filename, input_dir, job_id, self.supported_inputs)

    def run(
        self,
        job_id: str,
        input_path: Path,
        output_dir: Path,
        convert_to_avi: bool,
        extract_audio: bool,
    ) -> None:
        try:
            ensure_ffmpeg()
            ensure_output_dir(output_dir)
            duration = probe_duration(input_path)
            outputs: list[dict] = []

            if convert_to_avi:
                avi_path = unique_output_path(output_dir, input_path.stem, ".avi")
                run_ffmpeg_with_progress(
                    job_store=self.job_store,
                    job_id=job_id,
                    command=[
                        "ffmpeg",
                        "-hide_banner",
                        "-y",
                        "-i",
                        str(input_path),
                        "-c:v",
                        "mpeg4",
                        "-q:v",
                        "3",
                        "-c:a",
                        "mp3",
                        str(avi_path),
                    ],
                    duration=duration,
                    start_progress=0,
                    end_progress=80 if extract_audio else 100,
                    message="Convirtiendo video a AVI",
                )
                outputs.append(make_output_info(avi_path))

            if extract_audio:
                mp3_path = unique_output_path(output_dir, input_path.stem, ".mp3")
                run_ffmpeg_with_progress(
                    job_store=self.job_store,
                    job_id=job_id,
                    command=[
                        "ffmpeg",
                        "-hide_banner",
                        "-y",
                        "-i",
                        str(input_path),
                        "-vn",
                        "-codec:a",
                        "libmp3lame",
                        "-q:a",
                        "2",
                        str(mp3_path),
                    ],
                    duration=duration,
                    start_progress=80 if convert_to_avi else 0,
                    end_progress=100,
                    message="Extrayendo audio MP3",
                )
                outputs.append(make_output_info(mp3_path))

            self.job_store.update(
                job_id,
                status="completed",
                progress=100,
                message="Proceso completado",
                outputs=outputs,
            )
        except Exception:
            logger.exception("Video conversion failed for job %s", job_id)
            self.job_store.update(
                job_id,
                status="failed",
                progress=100,
                message="No se pudo completar la conversión. Revisa el archivo de entrada e intenta nuevamente.",
            )
