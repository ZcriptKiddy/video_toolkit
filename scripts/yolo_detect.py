"""Run local YOLO object detection from the command line."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import settings
from app.services.object_detection import DetectionParams, LocalYoloDetector


def main() -> int:
    parser = argparse.ArgumentParser(description="Local Ultralytics YOLO inference.")
    parser.add_argument("source", help="Image, video, camera index, or RTSP URL.")
    parser.add_argument("--output-dir", default=str(settings.default_user_output_dir / "yolo"))
    parser.add_argument("--model", default=None, help="Path to local .pt model.")
    parser.add_argument("--conf", type=float, default=settings.yolo_default_confidence)
    parser.add_argument("--imgsz", type=int, default=settings.yolo_default_imgsz)
    parser.add_argument("--device", default="auto", help="auto, cpu, cuda, or GPU index like 0.")
    parser.add_argument("--max-frames", type=int, default=None)
    parser.add_argument("--save-annotated", action="store_true")
    parser.add_argument("--no-download", action="store_true")
    args = parser.parse_args()

    detector = LocalYoloDetector()
    params = DetectionParams(
        confidence=args.conf,
        imgsz=args.imgsz,
        device=args.device,
        max_frames=args.max_frames,
        save_annotated=args.save_annotated,
        allow_download=not args.no_download,
        model_path=Path(args.model) if args.model else None,
    )
    result = detector.detect_source(args.source, Path(args.output_dir), params=params)
    print("Detecciones:", result["summary"]["detections"])
    print("JSON:", result["json_path"])
    print("CSV:", result["csv_path"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
