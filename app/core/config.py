from pathlib import Path

from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Unidad de Análisis de Video"
    app_subtitle: str = "Procesamiento, análisis y extracción de evidencia audiovisual digital."
    app_version: str = "0.1.6"
    base_dir: Path = BASE_DIR
    static_dir: Path = BASE_DIR / "app" / "static"
    templates_dir: Path = BASE_DIR / "app" / "templates"
    input_dir: Path = BASE_DIR / "storage" / "inputs"
    output_dir: Path = BASE_DIR / "storage" / "outputs"
    default_user_output_dir: Path = BASE_DIR / "outputs"
    temp_dir: Path = BASE_DIR / "storage" / "temp"
    ffmpeg_bin_dir: Path | None = None
    yolo_model_dir: Path = BASE_DIR / "models" / "yolo"
    yolo_default_model: str = "yolov8n.pt"
    yolo_default_confidence: float = 0.25
    yolo_default_imgsz: int = 640


settings = Settings()
