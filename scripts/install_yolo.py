"""Install local YOLO dependencies and download initial weights.

Usage:
    python scripts/install_yolo.py
    python scripts/install_yolo.py --cuda cu121
    python scripts/install_yolo.py --model yolov8n.pt
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description="Install local open-source YOLO dependencies.")
    parser.add_argument("--cuda", choices=["none", "cu118", "cu121", "cu124"], default="none")
    parser.add_argument("--model", default="yolov8n.pt", help="Initial Ultralytics model name to download.")
    parser.add_argument("--skip-pip", action="store_true", help="Only verify/download model.")
    args = parser.parse_args()

    if not args.skip_pip:
        upgrade_pip()
        if args.cuda != "none":
            run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "torch",
                    "torchvision",
                    "--index-url",
                    f"https://download.pytorch.org/whl/{args.cuda}",
                ]
            )
        run([sys.executable, "-m", "pip", "install", "-r", str(PROJECT_ROOT / "requirements.txt")])

    ensure_model(args.model)
    print("YOLO local instalado correctamente.")
    return 0


def upgrade_pip() -> None:
    run([sys.executable, "-m", "pip", "install", "--upgrade", "pip"])


def ensure_model(model_name: str) -> None:
    sys.path.insert(0, str(PROJECT_ROOT))
    from app.core.config import settings
    from app.services.object_detection import LocalYoloDetector

    settings.yolo_model_dir.mkdir(parents=True, exist_ok=True)
    detector = LocalYoloDetector(default_model=model_name)
    model_path = detector.ensure_model(allow_download=True)
    print(f"Modelo YOLO listo: {model_path}")


def run(command: list[str]) -> None:
    print("Ejecutando:", " ".join(command))
    subprocess.run(command, cwd=PROJECT_ROOT, check=True)


if __name__ == "__main__":
    raise SystemExit(main())
