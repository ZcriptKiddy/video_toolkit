"""Local object detection with Ultralytics YOLO.

The detector is intentionally local-only at inference time. The only network
operation is the optional first-time model download when no local weights exist.
"""

from __future__ import annotations

import csv
import json
import logging
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

from app.core.config import settings
from app.services.job_store import JobStore
from app.services.media_utils import ensure_output_dir, make_output_info, safe_output_stem


logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
VIDEO_EXTENSIONS = {".asf", ".avi", ".dav", ".m4v", ".mkv", ".mov", ".mp4", ".mpeg", ".mpg", ".wmv"}
SUPPORTED_UPLOADS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS
PRIORITY_CLASS_NAMES = {
    "person": "persona",
    "car": "vehiculo",
    "motorcycle": "vehiculo",
    "bus": "vehiculo",
    "truck": "vehiculo",
    "train": "vehiculo",
}


@dataclass(frozen=True)
class DetectionParams:
    confidence: float = settings.yolo_default_confidence
    imgsz: int = settings.yolo_default_imgsz
    device: str = "auto"
    max_frames: int | None = None
    save_annotated: bool = False
    allow_download: bool = True
    model_path: Path | None = None


class LocalYoloDetector:
    """Small production wrapper around Ultralytics YOLO."""

    def __init__(self, model_dir: Path | None = None, default_model: str | None = None) -> None:
        self.model_dir = Path(model_dir or settings.yolo_model_dir)
        self.default_model = default_model or settings.yolo_default_model
        self._model_cache: dict[Path, object] = {}

    def model_status(self) -> dict:
        self.model_dir.mkdir(parents=True, exist_ok=True)
        weights = sorted(self.model_dir.glob("*.pt"))
        return {
            "model_dir": str(self.model_dir),
            "default_model": self.default_model,
            "models": [str(path) for path in weights],
            "has_model": bool(weights),
        }

    def ensure_model(self, model_path: Path | None = None, *, allow_download: bool = True) -> Path:
        self.model_dir.mkdir(parents=True, exist_ok=True)
        if model_path:
            candidate = Path(model_path)
            if candidate.exists() and candidate.is_file():
                return candidate.resolve()
            raise FileNotFoundError(f"Modelo YOLO no encontrado: {candidate}")

        local_model = self.model_dir / self.default_model
        if local_model.exists():
            return local_model.resolve()

        existing_model = next(iter(sorted(self.model_dir.glob("*.pt"))), None)
        if existing_model:
            return existing_model.resolve()

        if not allow_download:
            raise FileNotFoundError(
                f"No hay modelo YOLO local en {self.model_dir}. Ejecuta scripts/install_yolo.py una vez con Internet."
            )

        logger.info("Downloading initial YOLO model %s into %s", self.default_model, self.model_dir)
        try:
            ultralytics_yolo = _import_ultralytics_yolo()
            model = ultralytics_yolo(self.default_model)
            downloaded = _resolve_downloaded_weight_path(model, self.default_model)
            if downloaded and downloaded.exists():
                shutil.copy2(downloaded, local_model)
            elif Path(self.default_model).exists():
                shutil.move(self.default_model, local_model)
            else:
                raise RuntimeError("Ultralytics no reporto la ruta del modelo descargado.")
        except Exception as exc:
            logger.exception("Could not download YOLO model.")
            raise RuntimeError(
                "No se pudo descargar el modelo YOLO inicial. Conecta Internet una vez y ejecuta scripts/install_yolo.py."
            ) from exc

        return local_model.resolve()

    def detect_frame(
        self,
        frame,
        *,
        confidence: float = settings.yolo_default_confidence,
        imgsz: int = settings.yolo_default_imgsz,
        device: str = "auto",
        model_path: Path | None = None,
        allow_download: bool = True,
    ) -> list[dict]:
        model = self._load_model(model_path=model_path, allow_download=allow_download)
        selected_device = self._select_device(device)
        results = model.predict(
            source=frame,
            conf=float(confidence),
            imgsz=int(imgsz),
            device=selected_device,
            verbose=False,
        )
        return _detections_from_result(results[0], source="frame", frame_number=0, timestamp_seconds=0.0)

    def detect_source(
        self,
        source: str | Path,
        output_dir: Path,
        *,
        params: DetectionParams | None = None,
        job_store: JobStore | None = None,
        job_id: str | None = None,
    ) -> dict:
        params = params or DetectionParams()
        output_dir = Path(output_dir)
        ensure_output_dir(output_dir)
        model_path = self.ensure_model(params.model_path, allow_download=params.allow_download)
        model = self._load_model(model_path=model_path, allow_download=False)
        selected_device = self._select_device(params.device)
        source_text = str(source)
        source_kind = infer_source_kind(source_text)
        fps = _probe_fps(source_text) if source_kind == "video" else 0.0
        stem = safe_output_stem(Path(urlparse(source_text).path or source_text).stem or source_kind)
        run_dir = _unique_dir(output_dir, f"{stem}_yolo")
        json_path = run_dir / "detecciones_yolo.json"
        csv_path = run_dir / "detecciones_yolo.csv"
        annotated_dir = run_dir / "anotadas"
        if params.save_annotated:
            annotated_dir.mkdir(parents=True, exist_ok=True)

        records: list[dict] = []
        started_at = time.time()
        processed_frames = 0
        if job_store and job_id:
            job_store.update(job_id, status="running", progress=5, message="Cargando modelo YOLO local")

        try:
            prediction_stream = model.predict(
                source=source_text,
                stream=True,
                conf=float(params.confidence),
                imgsz=int(params.imgsz),
                device=selected_device,
                verbose=False,
            )
            for index, result in enumerate(prediction_stream):
                if params.max_frames is not None and index >= params.max_frames:
                    break
                timestamp_seconds = (index / fps) if fps else 0.0
                frame_records = _detections_from_result(
                    result,
                    source=source_text,
                    frame_number=index,
                    timestamp_seconds=timestamp_seconds,
                )
                records.extend(frame_records)
                processed_frames += 1
                if params.save_annotated and hasattr(result, "plot"):
                    _save_annotated_frame(result, annotated_dir, index, source_kind)
                if job_store and job_id and processed_frames % 10 == 0:
                    progress = 10 + min(80, processed_frames // 2)
                    job_store.update(job_id, progress=progress, message="Ejecutando inferencia YOLO local")

            payload = {
                "source": source_text,
                "source_kind": source_kind,
                "model": str(model_path),
                "device": str(selected_device),
                "confidence_threshold": float(params.confidence),
                "image_size": int(params.imgsz),
                "processed_frames": processed_frames,
                "detections": records,
                "elapsed_seconds": round(time.time() - started_at, 3),
            }
            json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            _write_csv(csv_path, records)
            outputs = [make_output_info(json_path), make_output_info(csv_path)]
            return {
                "summary": {
                    "source_kind": source_kind,
                    "model": str(model_path),
                    "device": str(selected_device),
                    "processed_frames": processed_frames,
                    "detections": len(records),
                    "elapsed_seconds": payload["elapsed_seconds"],
                },
                "detections": records[:200],
                "outputs": outputs,
                "json_path": str(json_path),
                "csv_path": str(csv_path),
                "run_dir": str(run_dir),
            }
        except Exception:
            logger.exception("YOLO detection failed for source %s", source_text)
            raise

    def _load_model(self, model_path: Path | None = None, *, allow_download: bool = True):
        resolved_model_path = self.ensure_model(model_path, allow_download=allow_download)
        cached_model = self._model_cache.get(resolved_model_path)
        if cached_model is not None:
            return cached_model

        ultralytics_yolo = _import_ultralytics_yolo()
        _disable_ultralytics_cloud_features()
        model = ultralytics_yolo(str(resolved_model_path))
        self._model_cache[resolved_model_path] = model
        return model

    def _select_device(self, device: str) -> str | int:
        requested = (device or "auto").strip().lower()
        if requested == "auto":
            try:
                import torch

                return 0 if torch.cuda.is_available() else "cpu"
            except Exception:
                logger.exception("Could not inspect CUDA status; using CPU.")
                return "cpu"
        if requested in {"cuda", "gpu"}:
            try:
                import torch

                if torch.cuda.is_available():
                    return 0
            except Exception:
                logger.exception("Could not inspect CUDA status.")
            raise RuntimeError("CUDA no esta disponible. Usa device=cpu o instala PyTorch con soporte CUDA.")
        if requested in {"cpu", "0"}:
            return requested if requested == "cpu" else 0
        return device


class ObjectDetectionService:
    supported_inputs = SUPPORTED_UPLOADS

    def __init__(self, job_store: JobStore) -> None:
        self.job_store = job_store
        self.detector = LocalYoloDetector()

    def run(
        self,
        job_id: str,
        source: str | Path,
        output_dir: Path,
        params: DetectionParams,
    ) -> None:
        try:
            self.job_store.update(job_id, status="running", progress=1, message="Preparando deteccion YOLO local")
            result = self.detector.detect_source(
                source,
                output_dir,
                params=params,
                job_store=self.job_store,
                job_id=job_id,
            )
            self.job_store.update(
                job_id,
                status="completed",
                progress=100,
                message="Deteccion YOLO completada",
                outputs=result["outputs"],
                result={
                    "summary": result["summary"],
                    "detections": result["detections"],
                    "json_path": result["json_path"],
                    "csv_path": result["csv_path"],
                    "run_dir": result["run_dir"],
                },
            )
        except Exception:
            logger.exception("YOLO job failed: %s", job_id)
            self.job_store.update(
                job_id,
                status="failed",
                progress=100,
                message="No se pudo completar la deteccion YOLO local.",
            )


def infer_source_kind(source: str) -> str:
    lower = source.lower().strip()
    if lower.startswith("rtsp://"):
        return "rtsp"
    suffix = Path(urlparse(lower).path or lower).suffix
    if suffix in IMAGE_EXTENSIONS:
        return "image"
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    if lower.isdigit():
        return "camera"
    return "stream"


def priority_labels_from_detections(detections: Iterable[dict], roi_box: tuple[int, int, int, int]) -> set[str]:
    rx, ry, rw, rh = roi_box
    roi_xyxy = (rx, ry, rx + rw, ry + rh)
    labels: set[str] = set()
    for detection in detections:
        normalized = PRIORITY_CLASS_NAMES.get(str(detection.get("class_name", "")).lower())
        if not normalized:
            continue
        bbox = detection.get("bbox_xyxy") or {}
        det_box = (
            int(bbox.get("x1", 0)),
            int(bbox.get("y1", 0)),
            int(bbox.get("x2", 0)),
            int(bbox.get("y2", 0)),
        )
        if _boxes_overlap(roi_xyxy, det_box):
            labels.add(normalized)
    return labels


def _detections_from_result(result, *, source: str, frame_number: int, timestamp_seconds: float) -> list[dict]:
    names = getattr(result, "names", {}) or {}
    orig_shape = getattr(result, "orig_shape", None) or (0, 0)
    image_height, image_width = int(orig_shape[0] or 0), int(orig_shape[1] or 0)
    boxes = getattr(result, "boxes", None)
    if boxes is None:
        return []

    records: list[dict] = []
    xyxy_values = boxes.xyxy.cpu().numpy() if hasattr(boxes.xyxy, "cpu") else boxes.xyxy
    conf_values = boxes.conf.cpu().numpy() if hasattr(boxes.conf, "cpu") else boxes.conf
    cls_values = boxes.cls.cpu().numpy() if hasattr(boxes.cls, "cpu") else boxes.cls
    for xyxy, confidence, class_id in zip(xyxy_values, conf_values, cls_values, strict=False):
        x1, y1, x2, y2 = [float(value) for value in xyxy]
        class_index = int(class_id)
        class_name = str(names.get(class_index, class_index))
        records.append(
            {
                "source": source,
                "frame_number": int(frame_number),
                "timestamp_seconds": round(float(timestamp_seconds), 3),
                "timestamp": _format_hms(timestamp_seconds),
                "class_id": class_index,
                "class_name": class_name,
                "confidence": round(float(confidence), 6),
                "bbox_xyxy": {
                    "x1": round(x1, 2),
                    "y1": round(y1, 2),
                    "x2": round(x2, 2),
                    "y2": round(y2, 2),
                },
                "bbox_xywh": {
                    "x": round(x1, 2),
                    "y": round(y1, 2),
                    "width": round(max(0.0, x2 - x1), 2),
                    "height": round(max(0.0, y2 - y1), 2),
                },
                "image_width": image_width,
                "image_height": image_height,
            }
        )
    return records


def _write_csv(csv_path: Path, records: list[dict]) -> None:
    fieldnames = [
        "source",
        "frame_number",
        "timestamp",
        "timestamp_seconds",
        "class_id",
        "class_name",
        "confidence",
        "x1",
        "y1",
        "x2",
        "y2",
        "x",
        "y",
        "width",
        "height",
        "image_width",
        "image_height",
    ]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        for record in records:
            bbox_xyxy = record.get("bbox_xyxy", {})
            bbox_xywh = record.get("bbox_xywh", {})
            writer.writerow(
                {
                    "source": record.get("source", ""),
                    "frame_number": record.get("frame_number", 0),
                    "timestamp": record.get("timestamp", ""),
                    "timestamp_seconds": record.get("timestamp_seconds", 0.0),
                    "class_id": record.get("class_id", ""),
                    "class_name": record.get("class_name", ""),
                    "confidence": record.get("confidence", ""),
                    "x1": bbox_xyxy.get("x1", ""),
                    "y1": bbox_xyxy.get("y1", ""),
                    "x2": bbox_xyxy.get("x2", ""),
                    "y2": bbox_xyxy.get("y2", ""),
                    "x": bbox_xywh.get("x", ""),
                    "y": bbox_xywh.get("y", ""),
                    "width": bbox_xywh.get("width", ""),
                    "height": bbox_xywh.get("height", ""),
                    "image_width": record.get("image_width", 0),
                    "image_height": record.get("image_height", 0),
                }
            )


def _save_annotated_frame(result, annotated_dir: Path, frame_number: int, source_kind: str) -> None:
    try:
        import cv2

        image = result.plot()
        output_path = annotated_dir / f"{source_kind}_{frame_number:06d}.jpg"
        cv2.imwrite(str(output_path), image)
    except Exception:
        logger.exception("Could not save annotated YOLO frame.")


def _probe_fps(source: str) -> float:
    try:
        import cv2

        capture = cv2.VideoCapture(source)
        try:
            if not capture.isOpened():
                return 0.0
            return float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        finally:
            capture.release()
    except Exception:
        logger.exception("Could not probe FPS for %s", source)
        return 0.0


def _unique_dir(output_dir: Path, stem: str) -> Path:
    base_name = safe_output_stem(stem)
    candidate = output_dir / base_name
    counter = 1
    while candidate.exists():
        counter += 1
        candidate = output_dir / f"{base_name}_{counter}"
    candidate.mkdir(parents=True, exist_ok=False)
    return candidate


def _format_hms(seconds: float) -> str:
    total_seconds = max(0, int(round(float(seconds or 0.0))))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _boxes_overlap(first: tuple[int, int, int, int], second: tuple[int, int, int, int]) -> bool:
    ax1, ay1, ax2, ay2 = first
    bx1, by1, bx2, by2 = second
    return max(ax1, bx1) < min(ax2, bx2) and max(ay1, by1) < min(ay2, by2)


def _import_ultralytics_yolo():
    try:
        _configure_ultralytics_environment()
        from ultralytics import YOLO

        return YOLO
    except ImportError as exc:
        raise RuntimeError(
            "Ultralytics YOLO no esta instalado. Ejecuta scripts/install_yolo.py para instalar dependencias gratuitas."
        ) from exc


def _disable_ultralytics_cloud_features() -> None:
    _configure_ultralytics_environment()
    try:
        from ultralytics import settings as ultralytics_settings

        local_only_settings = {
            "sync": False,
            "hub": False,
            "clearml": False,
            "comet": False,
            "dvc": False,
            "mlflow": False,
            "neptune": False,
            "raytune": False,
            "tensorboard": False,
            "wandb": False,
        }
        supported_settings = {
            key: value for key, value in local_only_settings.items() if key in ultralytics_settings
        }
        if supported_settings:
            ultralytics_settings.update(supported_settings)
    except Exception:
        logger.exception("Could not update Ultralytics local-only settings.")


def _configure_ultralytics_environment() -> None:
    config_dir = settings.temp_dir / "ultralytics"
    config_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("YOLO_CONFIG_DIR", str(config_dir))
    os.environ.setdefault("ULTRALYTICS_CONFIG_DIR", str(config_dir))
    os.environ.setdefault("ULTRALYTICS_HUB", "False")


def _resolve_downloaded_weight_path(model, model_name: str) -> Path | None:
    candidates = [
        getattr(model, "ckpt_path", None),
        getattr(model, "model_name", None),
        model_name,
        Path.cwd() / model_name,
    ]
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if path.exists() and path.is_file():
            return path
    return None
