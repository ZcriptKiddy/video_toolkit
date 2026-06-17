"""Pixel variation detection service using OpenCV and optional local YOLO."""

from __future__ import annotations

import csv
import logging
import zipfile
from pathlib import Path

from app.core.config import settings
from app.services.job_store import JobStore
from app.services.media_utils import (
    ensure_output_dir,
    format_timecode,
    make_output_info,
    safe_output_stem,
    save_upload_file,
)
from app.services.object_detection import LocalYoloDetector, priority_labels_from_detections


logger = logging.getLogger(__name__)
COCO_PRIORITY_CLASSES = {
    0: "persona",
    2: "vehiculo",
    3: "vehiculo",
    5: "vehiculo",
    7: "vehiculo",
}


class PixelVariationService:
    supported_inputs = {".mp4", ".dav", ".mov", ".asf", ".mkv", ".wmv", ".avi"}

    def __init__(self, job_store: JobStore) -> None:
        self.job_store = job_store

    def prepare_reference(
        self,
        source,
        original_filename: str,
        input_dir: Path,
        temp_dir: Path,
        analysis_id: str,
    ) -> dict:
        try:
            import cv2
        except ImportError as exc:
            raise RuntimeError("opencv-python no está instalado en el entorno local.") from exc

        input_path = save_upload_file(
            source,
            original_filename,
            input_dir,
            analysis_id,
            self.supported_inputs,
        )
        analysis_dir = temp_dir / "pixels" / analysis_id
        analysis_dir.mkdir(parents=True, exist_ok=True)

        capture = cv2.VideoCapture(str(input_path))
        try:
            if not capture.isOpened():
                raise RuntimeError("OpenCV no pudo abrir el video.")

            fps = capture.get(cv2.CAP_PROP_FPS) or 30.0
            total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if total_frames <= 0:
                raise RuntimeError("No se pudo leer la duración del video.")

            duration = max((total_frames - 1) / fps, 0.0)
            selected = self._select_distinct_frames(capture, total_frames)

            frames: list[dict] = []
            frame_width = 0
            frame_height = 0
            for index, (frame_number, frame) in enumerate(selected, start=1):
                frame_height, frame_width = frame.shape[:2]
                key = ("start", "middle", "end")[index - 1]
                frame_path = analysis_dir / f"reference_{key}.jpg"
                if not cv2.imwrite(str(frame_path), frame):
                    raise RuntimeError("No se pudo guardar frame de referencia.")
                timestamp = min(frame_number / fps, duration)
                frames.append(
                    {
                        "key": key,
                        "label": f"Referencia {index}",
                        "frame_number": frame_number,
                        "time": format_timecode(timestamp),
                        "path": str(frame_path),
                    }
                )
        finally:
            capture.release()

        return {
            "analysis_id": analysis_id,
            "input_path": str(input_path),
            "width": frame_width,
            "height": frame_height,
            "fps": fps,
            "total_frames": total_frames,
            "duration_seconds": duration,
            "duration_timecode": format_timecode(duration),
            "frames": frames,
        }

    def run(
        self,
        job_id: str,
        input_path: Path,
        output_dir: Path,
        region: dict,
        search_percent: int,
        reference_frame_number: int = 0,
    ) -> None:
        try:
            import cv2
            import numpy as np
        except ImportError:
            logger.exception("OpenCV/Numpy import failed.")
            self.job_store.update(job_id, status="failed", progress=100, message="No se pudo cargar OpenCV.")
            return

        capture = None
        try:
            ensure_output_dir(output_dir)
            capture = cv2.VideoCapture(str(input_path))
            if not capture.isOpened():
                raise RuntimeError("OpenCV no pudo abrir el video.")

            fps = capture.get(cv2.CAP_PROP_FPS) or 30.0
            total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            reference_frame_number = max(0, min(reference_frame_number, max(total_frames - 1, 0)))
            capture.set(cv2.CAP_PROP_POS_FRAMES, reference_frame_number)
            ok, reference_frame = capture.read()
            if not ok or reference_frame is None:
                raise RuntimeError("No se pudo leer el frame de referencia.")

            frame_height, frame_width = reference_frame.shape[:2]
            x, y, width, height = self._validate_region(region, frame_width, frame_height)
            reference_roi = reference_frame[y : y + height, x : x + width]
            reference_compare = self._comparison_frame(cv2, reference_roi)
            threshold, min_changed_percent, sample_rate = self._auto_parameters(search_percent)
            yolo_detector = self._load_yolo_detector()

            result_dir = self._unique_result_dir(output_dir, input_path.stem, job_id)
            generales_dir = result_dir / "generales"
            acercamientos_dir = result_dir / "acercamientos"
            generales_dir.mkdir(parents=True, exist_ok=True)
            acercamientos_dir.mkdir(parents=True, exist_ok=True)
            csv_path = result_dir / "eventos_variacion_pixeles.csv"
            best_score = -1.0
            best_frame_number = reference_frame_number
            best_full_frame = reference_frame.copy()
            best_region_frame = reference_roi.copy()
            preview_full_path: Path | None = None
            preview_roi_path: Path | None = None
            event_rows: list[dict] = []
            frame_number = 0
            processed_frames = 0

            capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
            self.job_store.update(job_id, status="running", progress=5, message="Analizando variación de píxeles")
            with csv_path.open("w", newline="", encoding="utf-8-sig") as csv_file:
                writer = csv.DictWriter(
                    csv_file,
                    fieldnames=[
                        "Tiempo HH:MM:SS",
                        "Número de frame",
                        "Tipo de variación detectada",
                        "Nivel o porcentaje de diferencia visual",
                        "Ruta de la captura general",
                        "Ruta del acercamiento",
                    ],
                )
                writer.writeheader()

                while True:
                    ok, frame = capture.read()
                    if not ok or frame is None:
                        break

                    if frame_number % sample_rate == 0:
                        roi = frame[y : y + height, x : x + width]
                        roi_compare = self._comparison_frame(cv2, roi)
                        gray = cv2.absdiff(reference_compare, roi_compare)
                        changed_pixels = int(np.count_nonzero(gray >= threshold))
                        total_pixels = int(gray.size)
                        changed_percent = (changed_pixels / total_pixels) * 100 if total_pixels else 0.0
                        mean_difference = float(gray.mean()) if total_pixels else 0.0
                        objects = self._detect_priority_objects(yolo_detector, frame, (x, y, width, height))
                        priority_bonus = 30.0 if "persona" in objects else 18.0 if "vehiculo" in objects else 0.0
                        score = changed_percent + (mean_difference / 255.0) + priority_bonus
                        detected = changed_percent >= min_changed_percent or bool(objects)
                        timestamp_seconds = frame_number / fps

                        if detected:
                            time_label = self._format_hms(timestamp_seconds)
                            object_labels = ", ".join(sorted(objects))
                            if objects and changed_percent >= min_changed_percent:
                                variation_type = f"{object_labels} + movimiento/presencia"
                            elif objects:
                                variation_type = object_labels
                            else:
                                variation_type = "cambio visual o movimiento"

                            file_slug = f"frame_{frame_number:06d}_{time_label.replace(':', '-')}"
                            full_jpg_path = generales_dir / f"{file_slug}.jpg"
                            region_jpg_path = acercamientos_dir / f"{file_slug}_roi.jpg"
                            general_arcname = f"generales/{full_jpg_path.name}"
                            roi_arcname = f"acercamientos/{region_jpg_path.name}"

                            annotated = self._annotate_frame(
                                cv2,
                                frame,
                                (x, y, width, height),
                                frame_number,
                                time_label,
                                variation_type,
                                changed_percent,
                            )
                            roi_large = self._enlarge_roi(cv2, roi, width, height)
                            if not cv2.imwrite(str(full_jpg_path), annotated):
                                raise RuntimeError("No se pudo guardar captura general.")
                            if not cv2.imwrite(str(region_jpg_path), roi_large):
                                raise RuntimeError("No se pudo guardar acercamiento.")

                            if preview_full_path is None:
                                preview_full_path = full_jpg_path
                                preview_roi_path = region_jpg_path

                            csv_row = {
                                "Tiempo HH:MM:SS": time_label,
                                "Número de frame": frame_number,
                                "Tipo de variación detectada": variation_type,
                                "Nivel o porcentaje de diferencia visual": f"{changed_percent:.4f}%",
                                "Ruta de la captura general": general_arcname,
                                "Ruta del acercamiento": roi_arcname,
                            }
                            row = {
                                "frame": frame_number,
                                "tiempo": time_label,
                                "porcentaje_cambiado": f"{changed_percent:.2f}",
                                "prioridad": variation_type,
                                "objetos_detectados": object_labels,
                                "captura_general": general_arcname,
                                "acercamiento": roi_arcname,
                            }
                            writer.writerow(csv_row)
                            event_rows.append(row)

                        if score > best_score:
                            best_score = score
                            best_frame_number = frame_number
                            best_full_frame = frame.copy()
                            best_region_frame = roi.copy()

                    frame_number += 1
                    processed_frames += 1
                    if total_frames and processed_frames % 5 == 0:
                        progress = 5 + int(85 * min(processed_frames / total_frames, 1.0))
                        self.job_store.update(job_id, progress=progress, message="Analizando variación de píxeles")

            self.job_store.update(job_id, progress=92, message="Exportando evidencia")
            if preview_full_path is None or preview_roi_path is None:
                time_label = self._format_hms(best_frame_number / fps)
                preview_full_path = result_dir / "vista_previa_frame_relevante.jpg"
                preview_roi_path = result_dir / "vista_previa_roi_relevante.jpg"
                annotated = self._annotate_frame(
                    cv2,
                    best_full_frame,
                    (x, y, width, height),
                    best_frame_number,
                    time_label,
                    "sin evento relevante",
                    max(best_score, 0.0),
                )
                roi_large = self._enlarge_roi(cv2, best_region_frame, width, height)
                if not cv2.imwrite(str(preview_full_path), annotated):
                    raise RuntimeError("No se pudo guardar vista previa general.")
                if not cv2.imwrite(str(preview_roi_path), roi_large):
                    raise RuntimeError("No se pudo guardar vista previa ROI.")

            zip_path = result_dir / "resultado_variacion_pixeles.zip"

            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("generales/", "")
                archive.writestr("acercamientos/", "")
                for path in sorted(generales_dir.glob("*.jpg")):
                    archive.write(path, arcname=f"generales/{path.name}")
                for path in sorted(acercamientos_dir.glob("*.jpg")):
                    archive.write(path, arcname=f"acercamientos/{path.name}")
                archive.write(csv_path, arcname=csv_path.name)

            summary = {
                "frames_procesados": processed_frames,
                "eventos": len(event_rows),
                "frame_relevante": best_frame_number,
                "porcentaje_busqueda": int(search_percent),
                "yolo_local": "activo" if yolo_detector is not None else "sin modelo local",
            }
            self.job_store.update(
                job_id,
                status="completed",
                progress=100,
                message="Detección de variación completada",
                outputs=[make_output_info(zip_path)],
                result={
                    "summary": summary,
                    "events": event_rows[:80],
                    "full_frame_path": str(preview_full_path),
                    "roi_path": str(preview_roi_path),
                    "csv_path": str(csv_path),
                    "zip_path": str(zip_path),
                    "result_dir": str(result_dir),
                },
            )
        except Exception:
            logger.exception("Pixel variation detection failed for job %s", job_id)
            self.job_store.update(
                job_id,
                status="failed",
                progress=100,
                message="No se pudo completar la detección de variación de píxeles.",
            )
        finally:
            if capture is not None:
                capture.release()

    def _unique_result_dir(self, output_dir: Path, stem: str, job_id: str) -> Path:
        base_name = f"{safe_output_stem(stem)}_variacion_pixeles_{job_id[:8]}"
        candidate = output_dir / base_name
        counter = 1
        while candidate.exists():
            counter += 1
            candidate = output_dir / f"{base_name}_{counter}"
        candidate.mkdir(parents=True, exist_ok=False)
        return candidate

    def _annotate_frame(
        self,
        cv2,
        frame,
        roi_box: tuple[int, int, int, int],
        frame_number: int,
        time_label: str,
        variation_type: str,
        changed_percent: float,
    ):
        x, y, width, height = roi_box
        annotated = frame.copy()
        cv2.rectangle(annotated, (x, y), (x + width, y + height), (255, 0, 255), 3)
        label = f"{time_label} | F{frame_number} | {changed_percent:.2f}% | {variation_type}"
        cv2.putText(
            annotated,
            label[:120],
            (max(x, 8), max(y - 10, 24)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        return annotated

    def _enlarge_roi(self, cv2, roi, width: int, height: int):
        roi_scale = 3 if max(width, height) < 360 else 2
        return cv2.resize(
            roi,
            (max(1, width * roi_scale), max(1, height * roi_scale)),
            interpolation=cv2.INTER_CUBIC,
        )

    def _format_hms(self, seconds: float) -> str:
        total_seconds = max(0, int(round(seconds)))
        hours, remainder = divmod(total_seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"

    def _select_distinct_frames(self, capture, total_frames: int) -> list[tuple[int, object]]:
        import cv2
        import numpy as np

        candidate_numbers = sorted(
            {
                0,
                max(0, total_frames // 6),
                max(0, total_frames // 3),
                max(0, total_frames // 2),
                max(0, (total_frames * 2) // 3),
                max(0, (total_frames * 5) // 6),
                max(0, total_frames - 1),
            }
        )
        candidates: list[tuple[int, object, object]] = []
        for frame_number in candidate_numbers:
            capture.set(cv2.CAP_PROP_POS_FRAMES, frame_number)
            ok, frame = capture.read()
            if not ok or frame is None:
                continue
            thumb = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (64, 36))
            candidates.append((frame_number, frame.copy(), thumb))

        if not candidates:
            raise RuntimeError("No se pudo extraer frame de referencia.")

        selected = [candidates[0]]
        while len(selected) < min(3, len(candidates)):
            selected_numbers = {item[0] for item in selected}
            remaining = [candidate for candidate in candidates if candidate[0] not in selected_numbers]
            next_candidate = max(
                remaining,
                key=lambda candidate: min(
                    float(np.mean(cv2.absdiff(candidate[2], selected_item[2])))
                    for selected_item in selected
                ),
            )
            selected.append(next_candidate)

        while len(selected) < 3:
            selected.append(selected[-1])

        selected.sort(key=lambda item: item[0])
        return [(frame_number, frame) for frame_number, frame, _thumb in selected[:3]]

    def _auto_parameters(self, search_percent: int) -> tuple[int, float, int]:
        percent = max(1, min(int(search_percent), 100))
        sensitivity = percent / 100.0
        threshold = int(round(48 - (38 * sensitivity)))
        min_changed_percent = 5.0 - (4.75 * sensitivity)
        sample_rate = max(1, int(round(100 / percent)))
        return max(6, threshold), max(0.1, min_changed_percent), sample_rate

    def _comparison_frame(self, cv2, frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        height, width = gray.shape[:2]
        longest_side = max(width, height)
        if longest_side <= 360:
            return gray
        scale = 360 / longest_side
        target_size = (max(1, int(width * scale)), max(1, int(height * scale)))
        return cv2.resize(gray, target_size, interpolation=cv2.INTER_AREA)

    def _load_yolo_detector(self):
        try:
            detector = LocalYoloDetector()
            detector.ensure_model(allow_download=True)
            return detector
        except Exception:
            logger.exception("Ultralytics YOLO is not available; pixel analysis will continue without object priority.")
            return None

    def _detect_priority_objects(self, yolo_detector, frame, roi_box: tuple[int, int, int, int]) -> set[str]:
        if yolo_detector is None:
            return set()
        try:
            detections = yolo_detector.detect_frame(
                frame,
                confidence=0.25,
                imgsz=settings.yolo_default_imgsz,
                device="auto",
                allow_download=False,
            )
            return priority_labels_from_detections(detections, roi_box)
        except Exception:
            logger.exception("Local Ultralytics YOLO detection failed.")
            return set()

    def _boxes_overlap(self, first: tuple[int, int, int, int], second: tuple[int, int, int, int]) -> bool:
        ax1, ay1, ax2, ay2 = first
        bx1, by1, bx2, by2 = second
        return max(ax1, bx1) < min(ax2, bx2) and max(ay1, by1) < min(ay2, by2)

    def _validate_region(self, region: dict, frame_width: int, frame_height: int) -> tuple[int, int, int, int]:
        x = int(region.get("x", 0))
        y = int(region.get("y", 0))
        width = int(region.get("width", 0))
        height = int(region.get("height", 0))

        if width <= 0 or height <= 0:
            raise RuntimeError("Selecciona una región válida sobre el frame.")
        if x < 0 or y < 0:
            raise RuntimeError("La región seleccionada queda fuera del frame.")
        if x + width > frame_width or y + height > frame_height:
            raise RuntimeError("La región seleccionada excede los límites del frame.")
        return x, y, width, height
