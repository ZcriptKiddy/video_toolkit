"""Shared media helpers for local forensic jobs."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import logging
import json
from collections import deque
from pathlib import Path, PureWindowsPath
from uuid import uuid4

from app.core.config import settings
from app.services.job_store import JobStore


logger = logging.getLogger(__name__)
TIME_PATTERN = re.compile(r"time=(\d{2}):(\d{2}):(\d{2}(?:\.\d+)?)")
MMSS_PATTERN = re.compile(r"^(\d{2,3}):([0-5]\d)$")
MAX_SAFE_STEM_LENGTH = 96
MAX_UPLOAD_STEM_LENGTH = 48
RESERVED_WINDOWS_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


def validate_windows_output_dir(raw_path: str) -> Path:
    value = (raw_path or "").strip().strip('"')
    if not value:
        raise ValueError("Indica una carpeta destino.")

    if any(ord(char) < 32 for char in value):
        raise ValueError("La ruta destino contiene caracteres de control no validos.")

    pure_path = PureWindowsPath(value)
    is_unc = value.startswith("\\\\") and len(pure_path.parts) >= 1
    is_drive_absolute = bool(pure_path.drive and pure_path.root)
    if not (is_drive_absolute or is_unc):
        raise ValueError("Usa una ruta absoluta de Windows, por ejemplo C:\\Resultados\\Caso-001.")

    parts = pure_path.parts[1:] if pure_path.anchor else pure_path.parts
    invalid_chars = set('<>"|?*')
    for part in parts:
        if not part:
            continue
        if any(char in invalid_chars or char == ":" for char in part):
            raise ValueError(f"La carpeta '{part}' contiene caracteres no permitidos en Windows.")
        normalized = part.rstrip(" .").upper()
        if normalized in RESERVED_WINDOWS_NAMES:
            raise ValueError(f"La carpeta '{part}' usa un nombre reservado de Windows.")
        if part.endswith((" ", ".")):
            raise ValueError(f"La carpeta '{part}' termina con espacio o punto, no valido en Windows.")

    return Path(value)


def resolve_output_dir(raw_path: str | None, *, create_default: bool = True) -> Path:
    value = (raw_path or "").strip().strip('"')
    default_dir = settings.default_user_output_dir

    if not value:
        return _prepare_output_dir(default_dir, create=create_default)

    expanded_value = os.path.expandvars(value)
    candidate = Path(expanded_value).expanduser()
    if not candidate.is_absolute():
        candidate = (settings.base_dir / candidate).resolve()

    try:
        _validate_windows_path_text(str(candidate))
    except ValueError as exc:
        logger.exception("Invalid output path rejected: %s", raw_path)
        raise ValueError("Selecciona una carpeta válida para guardar el archivo.") from exc

    return _prepare_output_dir(candidate, create=True)


def _prepare_output_dir(path: Path, *, create: bool) -> Path:
    try:
        if create:
            path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.exception("Could not create output directory: %s", path)
        raise ValueError("Selecciona una carpeta válida para guardar el archivo.") from exc

    if not path.exists() or not path.is_dir():
        logger.error("Output path is not a directory: %s", path)
        raise ValueError("Selecciona una carpeta válida para guardar el archivo.")

    probe_path = path / f".write_test_{uuid4().hex}.tmp"
    try:
        probe_path.write_text("ok", encoding="utf-8")
        probe_path.unlink(missing_ok=True)
    except OSError as exc:
        logger.exception("Output directory is not writable: %s", path)
        raise ValueError("Selecciona una carpeta válida para guardar el archivo.") from exc

    return path


def _validate_windows_path_text(path_text: str) -> None:
    if any(ord(char) < 32 for char in path_text):
        raise ValueError("Control characters are not valid in Windows paths.")

    pure_path = PureWindowsPath(path_text)
    is_unc = path_text.startswith("\\\\") and len(pure_path.parts) >= 1
    is_drive_absolute = bool(pure_path.drive and pure_path.root)
    if not (is_drive_absolute or is_unc):
        raise ValueError("Path must be absolute after resolution.")

    parts = pure_path.parts[1:] if pure_path.anchor else pure_path.parts
    invalid_chars = set('<>"|?*')
    for part in parts:
        if not part:
            continue
        if any(char in invalid_chars or char == ":" for char in part):
            raise ValueError(f"Invalid Windows path characters in {part}.")
        normalized = part.rstrip(" .").upper()
        if normalized in RESERVED_WINDOWS_NAMES:
            raise ValueError(f"Reserved Windows path component {part}.")
        if part.endswith((" ", ".")):
            raise ValueError(f"Path component ends with space or dot: {part}.")


def ensure_output_dir(output_dir: Path) -> None:
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"No se pudo crear o usar la carpeta destino: {exc}") from exc

    if not output_dir.is_dir():
        raise RuntimeError("La ruta destino existe, pero no es una carpeta.")

    _prepare_output_dir(output_dir, create=False)


def save_upload_file(
    source,
    original_filename: str,
    input_dir: Path,
    job_id: str,
    supported_inputs: set[str],
) -> Path:
    extension = Path(original_filename).suffix.lower()
    if extension not in supported_inputs:
        allowed = ", ".join(sorted(supported_inputs))
        raise ValueError(f"Formato no permitido. Usa uno de estos: {allowed}.")

    safe_stem = safe_output_stem(Path(original_filename).stem, max_length=MAX_UPLOAD_STEM_LENGTH)
    destination = input_dir / f"{job_id}_{safe_stem}{extension}"

    try:
        input_dir.mkdir(parents=True, exist_ok=True)
        with destination.open("wb") as target:
            shutil.copyfileobj(source, target)
    except OSError as exc:
        logger.exception("Could not save uploaded file to %s", destination)
        raise ValueError("No se pudo guardar el archivo de entrada. Usa un archivo local con nombre valido.") from exc

    return destination


def safe_output_stem(stem: str, max_length: int = MAX_SAFE_STEM_LENGTH) -> str:
    clean_stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", stem).strip(" ._")
    if max_length > 0 and len(clean_stem) > max_length:
        clean_stem = clean_stem[:max_length].rstrip(" ._")
    return clean_stem or "resultado"


def unique_output_path(output_dir: Path, stem: str, extension: str) -> Path:
    clean_stem = safe_output_stem(stem)
    candidate = output_dir / f"{clean_stem}{extension}"
    if not candidate.exists():
        return candidate
    return output_dir / f"{clean_stem}_{uuid4().hex[:8]}{extension}"


def make_output_info(path: Path) -> dict:
    size = path.stat().st_size if path.exists() else 0
    return {
        "name": path.name,
        "path": str(path),
        "size": size,
        "extension": path.suffix.lower(),
    }


def output_path_from_job(job: dict, output_index: int) -> Path:
    outputs = job.get("outputs") or []
    if output_index < 0 or output_index >= len(outputs):
        raise ValueError("Archivo de salida no encontrado.")

    output = outputs[output_index]
    raw_path = output.get("path") if isinstance(output, dict) else output
    path = Path(raw_path)
    if not path.exists() or not path.is_file():
        raise ValueError("El archivo de salida ya no existe en disco.")
    return path


def open_output_path(path: Path) -> None:
    if os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]
        return

    opener = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([opener, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def ensure_ffmpeg(require_probe: bool = True) -> None:
    _prepend_configured_ffmpeg_path()
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg no esta disponible en el PATH de Windows.")
    if require_probe and not shutil.which("ffprobe"):
        raise RuntimeError("FFprobe no esta disponible en el PATH de Windows.")


def probe_duration(input_path: Path) -> float:
    _prepend_configured_ffmpeg_path()
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(input_path),
            ],
            capture_output=True,
            text=True,
            check=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise RuntimeError("FFprobe no esta disponible en el PATH de Windows.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        raise RuntimeError(f"FFprobe no pudo leer la duracion del archivo. {detail}") from exc

    try:
        return max(float(result.stdout.strip()), 1.0)
    except ValueError:
        return 1.0


def probe_media_info(input_path: Path) -> dict:
    _prepend_configured_ffmpeg_path()
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(input_path),
            ],
            capture_output=True,
            text=True,
            check=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise RuntimeError("FFprobe no esta disponible en el PATH de Windows.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        raise RuntimeError(f"FFprobe no pudo leer la metadata del archivo. {detail}") from exc

    payload = json.loads(result.stdout or "{}")
    streams = payload.get("streams") or []
    video_stream = next((stream for stream in streams if stream.get("codec_type") == "video"), {})
    format_info = payload.get("format") or {}
    duration = _safe_float(video_stream.get("duration")) or _safe_float(format_info.get("duration")) or 1.0
    fps = _parse_frame_rate(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate"))
    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)

    return {
        "duration_seconds": max(float(duration), 1.0),
        "duration_timecode": format_timecode(float(duration)),
        "fps": fps,
        "width": width,
        "height": height,
        "resolution": f"{width}x{height}" if width and height else "No disponible",
    }


def _safe_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_frame_rate(value) -> float:
    raw_value = str(value or "").strip()
    if "/" in raw_value:
        numerator, denominator = raw_value.split("/", 1)
        try:
            denominator_value = float(denominator)
            if denominator_value == 0:
                return 0.0
            return round(float(numerator) / denominator_value, 3)
        except ValueError:
            return 0.0
    return round(_safe_float(raw_value) or 0.0, 3)


def run_ffmpeg_with_progress(
    *,
    job_store: JobStore,
    job_id: str,
    command: list[str],
    duration: float,
    start_progress: int,
    end_progress: int,
    message: str,
) -> None:
    job_store.update(job_id, status="running", progress=start_progress, message=message)
    stderr_tail: deque[str] = deque(maxlen=16)
    process = subprocess.Popen(
        command,
        stderr=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    if process.stderr:
        for line in process.stderr:
            clean_line = line.strip()
            if clean_line:
                stderr_tail.append(clean_line)
            seconds = parse_ffmpeg_time(line)
            if seconds is None:
                continue
            ratio = min(seconds / duration, 1.0)
            progress = start_progress + int((end_progress - start_progress) * ratio)
            job_store.update(job_id, progress=progress, message=message)

    return_code = process.wait()
    if return_code != 0:
        raise RuntimeError(format_ffmpeg_error(return_code, list(stderr_tail)))

    job_store.update(job_id, progress=end_progress, message=message)


def parse_ffmpeg_time(line: str) -> float | None:
    match = TIME_PATTERN.search(line)
    if not match:
        return None

    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def format_ffmpeg_error(return_code: int, stderr_lines: list[str]) -> str:
    details = " ".join(stderr_lines[-5:]).strip()
    lower_details = details.lower()

    if "permission denied" in lower_details:
        hint = "FFmpeg no pudo leer o escribir el archivo por permisos o porque esta abierto."
    elif "no such file or directory" in lower_details:
        hint = "FFmpeg no encontro una ruta de entrada o salida."
    elif "invalid data found" in lower_details:
        hint = "El archivo parece danado o el formato no es compatible con FFmpeg."
    elif "unknown encoder" in lower_details:
        hint = "FFmpeg no tiene disponible el codificador solicitado."
    elif "could not write header" in lower_details:
        hint = "FFmpeg no pudo crear el archivo de salida."
    else:
        hint = "FFmpeg finalizo con error."

    if details:
        return f"{hint} Codigo {return_code}. Detalle: {details}"
    return f"{hint} Codigo {return_code}."


def parse_timecode(value: str, field_name: str) -> int:
    clean_value = (value or "").strip()

    if MMSS_PATTERN.match(clean_value):
        minutes, seconds = clean_value.split(":")
        return int(minutes) * 60 + int(seconds)

    hms_match = re.match(r"^(\d{2,3}):([0-5]\d):([0-5]\d)$", clean_value)
    if hms_match:
        hours, minutes, seconds = hms_match.groups()
        return int(hours) * 3600 + int(minutes) * 60 + int(seconds)

    raise ValueError(f"{field_name} debe estar en formato MM:SS o HH:MM:SS.")


def parse_hhmm(value: str, field_name: str) -> int:
    return parse_timecode(value, field_name)


def format_hhmm(seconds: float) -> str:
    total_minutes = max(0, int(seconds // 60))
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours:02d}:{minutes:02d}"


def format_timecode(seconds: float) -> str:
    total_seconds = max(0, int(round(seconds)))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def list_windows_roots() -> list[str]:
    roots: list[str] = []
    if os.name == "nt":
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            root = Path(f"{letter}:\\")
            if root.exists():
                roots.append(str(root))
    roots.append(str(settings.default_user_output_dir))
    return list(dict.fromkeys(roots))


def list_child_directories(path: str | None = None) -> dict:
    if not path:
        default_dir = resolve_output_dir(None)
        return {
            "current_path": str(default_dir),
            "parent_path": None,
            "roots": list_windows_roots(),
            "directories": _safe_directory_listing(default_dir),
        }

    candidate = Path(os.path.expandvars(path)).expanduser()
    if not candidate.is_absolute():
        candidate = (settings.base_dir / candidate).resolve()

    try:
        _validate_windows_path_text(str(candidate))
    except ValueError as exc:
        logger.exception("Invalid browse path: %s", path)
        raise ValueError("Selecciona una carpeta válida para guardar el archivo.") from exc

    if not candidate.exists() or not candidate.is_dir():
        raise ValueError("Selecciona una carpeta válida para guardar el archivo.")

    parent = str(candidate.parent) if candidate.parent != candidate else None
    return {
        "current_path": str(candidate),
        "parent_path": parent,
        "roots": list_windows_roots(),
        "directories": _safe_directory_listing(candidate),
    }


def _safe_directory_listing(path: Path) -> list[dict[str, str]]:
    directories: list[dict[str, str]] = []
    try:
        for child in path.iterdir():
            try:
                if child.is_dir():
                    directories.append({"name": child.name, "path": str(child)})
            except OSError:
                logger.exception("Could not inspect directory child: %s", child)
    except OSError as exc:
        logger.exception("Could not list directory: %s", path)
        raise ValueError("No se pudo leer la carpeta seleccionada.") from exc

    directories.sort(key=lambda item: item["name"].lower())
    return directories


def _prepend_configured_ffmpeg_path() -> None:
    configured_path = os.getenv("FFMPEG_BIN_DIR")
    if not configured_path:
        try:
            from app.core.config import settings

            configured_path = str(settings.ffmpeg_bin_dir) if settings.ffmpeg_bin_dir else ""
        except Exception:
            configured_path = ""

    if not configured_path:
        return

    bin_dir = Path(configured_path).expanduser()
    if not bin_dir.exists() or not bin_dir.is_dir():
        return

    current_parts = os.environ.get("PATH", "").split(os.pathsep)
    normalized_bin_dir = str(bin_dir).lower()
    if any(part.lower() == normalized_bin_dir for part in current_parts if part):
        return

    os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
