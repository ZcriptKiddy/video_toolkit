"""Offline audio transcription service using local speech-to-text models."""

from __future__ import annotations

import json
import logging
import subprocess
import wave
from datetime import datetime
from pathlib import Path

from app.core.config import settings
from app.services.job_store import JobStore
from app.services.media_utils import (
    ensure_ffmpeg,
    ensure_output_dir,
    format_timecode,
    make_output_info,
    probe_duration,
    save_upload_file,
    unique_output_path,
)


logger = logging.getLogger(__name__)
MISSING_MODEL_TEXT = (
    "No hay un modelo local de reconocimiento de voz instalado. "
    "Para obtener la transcripcion literal en espanol, coloca un modelo offline en "
    "models/whisper o models/vosk."
)


class AudioInterpreterService:
    supported_inputs = {".mp3", ".wav", ".m4a", ".aac", ".mp4", ".avi", ".mov", ".mkv", ".wmv"}
    language = "es"
    max_speakers = 3

    def __init__(self, job_store: JobStore) -> None:
        self.job_store = job_store

    def save_upload(self, source, original_filename: str, input_dir: Path, job_id: str) -> Path:
        return save_upload_file(source, original_filename, input_dir, job_id, self.supported_inputs)

    def run(
        self,
        job_id: str,
        input_path: Path,
        output_dir: Path,
        model_size: str = "local",
    ) -> None:
        try:
            ensure_ffmpeg()
            ensure_output_dir(output_dir)
            duration = self._safe_duration(input_path)
            wav_path = settings.temp_dir / "transcription" / f"{job_id}.wav"
            wav_path.parent.mkdir(parents=True, exist_ok=True)

            self.job_store.update(job_id, status="running", progress=8, message="Preparando audio")
            self._extract_wav(input_path, wav_path)

            records, engine_name, diagnostic = self._transcribe_local(job_id, wav_path, duration)
            if diagnostic:
                records = self._diagnostic_records(duration, diagnostic)

            self._complete_txt_job(
                job_id=job_id,
                input_path=input_path,
                output_dir=output_dir,
                engine_name=engine_name,
                records=records,
                diagnostic=diagnostic,
            )
        except Exception:
            logger.exception("Audio transcription failed for job %s.", job_id)
            try:
                self._complete_txt_job(
                    job_id=job_id,
                    input_path=input_path,
                    output_dir=output_dir,
                    engine_name="Transcripcion local",
                    records=self._diagnostic_records(0.0, "No fue posible procesar el audio. Revisa el archivo y FFmpeg."),
                    diagnostic="No fue posible procesar el audio. Revisa el archivo y FFmpeg.",
                )
            except Exception:
                logger.exception("Fallback TXT generation failed for job %s.", job_id)
                self.job_store.update(job_id, status="failed", progress=100, message="Error al generar archivo TXT.")

    def _safe_duration(self, input_path: Path) -> float:
        try:
            return probe_duration(input_path)
        except Exception:
            logger.exception("Audio duration probe failed; continuing.")
            return 0.0

    def _extract_wav(self, input_path: Path, wav_path: Path) -> None:
        command = [
            "ffmpeg",
            "-hide_banner",
            "-y",
            "-i",
            str(input_path),
            "-ar",
            "16000",
            "-ac",
            "1",
            str(wav_path),
        ]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "FFmpeg no pudo extraer el audio.")

    def _transcribe_local(self, job_id: str, wav_path: Path, duration: float) -> tuple[list[dict], str, str]:
        whisper_dir = settings.base_dir / "models" / "whisper"
        vosk_dir = settings.base_dir / "models" / "vosk"

        if self._has_local_model(whisper_dir):
            try:
                self.job_store.update(job_id, progress=20, message="Transcribiendo audio en espanol")
                records = self._transcribe_whisper(job_id, wav_path, whisper_dir, duration)
                if records:
                    return records, "Faster-Whisper local", ""
            except Exception:
                logger.exception("Faster-Whisper local transcription failed; trying Vosk.")

        if self._has_local_model(vosk_dir):
            try:
                self.job_store.update(job_id, progress=20, message="Transcribiendo audio en espanol")
                records = self._transcribe_vosk(job_id, wav_path, vosk_dir, duration)
                if records:
                    return records, "Vosk local", ""
            except Exception:
                logger.exception("Vosk local transcription failed.")

        return [], "Sin modelo STT local", MISSING_MODEL_TEXT

    def _transcribe_whisper(self, job_id: str, wav_path: Path, whisper_dir: Path, duration: float) -> list[dict]:
        from faster_whisper import WhisperModel

        try:
            model = WhisperModel(str(whisper_dir), device="cpu", compute_type="int8", local_files_only=True)
        except TypeError:
            model = WhisperModel(str(whisper_dir), device="cpu", compute_type="int8")

        segments, _info = model.transcribe(
            str(wav_path),
            language=self.language,
            beam_size=5,
            vad_filter=True,
            task="transcribe",
        )

        records: list[dict] = []
        for segment in segments:
            text = segment.text.strip()
            if not text:
                continue
            records.append(self._record(float(segment.start), float(segment.end), text))
            progress = 20 + int(65 * min(float(segment.end) / max(duration, 1.0), 1.0))
            self.job_store.update(job_id, progress=progress, message="Transcribiendo audio en espanol")
        return records

    def _transcribe_vosk(self, job_id: str, wav_path: Path, vosk_dir: Path, duration: float) -> list[dict]:
        import vosk

        vosk.SetLogLevel(-1)
        model = vosk.Model(str(vosk_dir))
        records: list[dict] = []
        with wave.open(str(wav_path), "rb") as wav_file:
            recognizer = vosk.KaldiRecognizer(model, wav_file.getframerate())
            recognizer.SetWords(True)
            total_frames = max(wav_file.getnframes(), 1)
            index = 1

            while True:
                data = wav_file.readframes(4000)
                if not data:
                    break
                if recognizer.AcceptWaveform(data):
                    self._append_vosk_result(records, recognizer.Result(), index)
                    index += 1
                progress = 20 + int(65 * min((wav_file.tell() / total_frames), 1.0))
                self.job_store.update(job_id, progress=progress, message="Transcribiendo audio en espanol")

            self._append_vosk_result(records, recognizer.FinalResult(), index)
        return records

    def _append_vosk_result(self, records: list[dict], payload: str, index: int) -> None:
        result = json.loads(payload or "{}")
        text = (result.get("text") or "").strip()
        if not text:
            return
        words = result.get("result") or []
        start = float(words[0]["start"]) if words else float(index - 1)
        end = float(words[-1]["end"]) if words else start
        records.append(self._record(start, end, text))

    def _record(self, start: float, end: float, text: str) -> dict:
        return {
            "start": start,
            "end": end,
            "start_label": format_timecode(start),
            "end_label": format_timecode(end),
            "text": text,
        }

    def _diagnostic_records(self, duration: float, text: str) -> list[dict]:
        end = max(float(duration or 0), 1.0)
        return [self._record(0.0, end, text)]

    def _complete_txt_job(
        self,
        job_id: str,
        input_path: Path,
        output_dir: Path,
        engine_name: str,
        records: list[dict],
        diagnostic: str = "",
    ) -> None:
        ensure_output_dir(output_dir)
        records = self._assign_speakers(records)
        self.job_store.update(job_id, progress=92, message="Generando archivo TXT")
        txt_path = unique_output_path(output_dir, f"{input_path.stem}_transcripcion", ".txt")
        self._write_txt(
            txt_path=txt_path,
            input_name=input_path.name,
            engine_name=engine_name,
            records=records,
            diagnostic=diagnostic,
        )
        message = "Transcripcion completada. Archivo TXT generado."
        if diagnostic:
            message = "Archivo TXT generado con diagnostico de transcripcion."
        self.job_store.update(
            job_id,
            status="completed",
            progress=100,
            message=message,
            outputs=[make_output_info(txt_path)],
        )

    def _assign_speakers(self, records: list[dict]) -> list[dict]:
        speaker_index = 1
        previous_end = None
        for record in records:
            start = float(record.get("start") or 0)
            if previous_end is not None and start - previous_end >= 1.4:
                speaker_index = (speaker_index % self.max_speakers) + 1
            record["speaker"] = f"Interlocutor {speaker_index}"
            previous_end = float(record.get("end") or start)
        return records

    def _has_local_model(self, model_dir: Path) -> bool:
        return (
            model_dir.exists()
            and model_dir.is_dir()
            and any(path.name != ".gitkeep" for path in model_dir.iterdir())
        )

    def _write_txt(
        self,
        txt_path: Path,
        input_name: str,
        engine_name: str,
        records: list[dict],
        diagnostic: str = "",
    ) -> None:
        lines = [
            "Unidad de Análisis de Video",
            "Transcripción local de audio",
            f"Archivo: {input_name}",
            "Idioma: Español",
            f"Motor: {engine_name}",
            f"Generado: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
            "Separación por interlocutores: heurística local por pausas entre segmentos",
            "",
        ]
        if diagnostic:
            lines.extend([
                "Diagnóstico",
                "",
                diagnostic,
                "",
                "Nota técnica: el archivo contiene audio, pero no se debe presentar detección de sonido como transcripción literal.",
                "",
            ])
        lines.extend(["Transcripción", ""])
        for record in records:
            lines.append(
                f"[{record['start_label']} - {record['end_label']}] "
                f"{record['speaker']}: {record['text']}"
            )

        lines.extend(["", "Texto continuo", ""])
        lines.append(" ".join(record["text"] for record in records))
        txt_path.write_text("\n".join(lines), encoding="utf-8")
