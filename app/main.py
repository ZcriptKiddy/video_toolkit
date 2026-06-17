import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import settings
from app.routers import converter, pages, pixels, transcription, trimmer, yolo


def create_app() -> FastAPI:
    settings.temp_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=settings.temp_dir / "app.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=settings.app_subtitle,
    )
    app.mount("/static", StaticFiles(directory=settings.static_dir), name="static")

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logging.getLogger(__name__).exception("Unhandled request error: %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "detail": "No se pudo completar la operacion. Revisa el archivo de entrada e intenta nuevamente.",
            },
        )

    app.include_router(pages.router)
    app.include_router(converter.router)
    app.include_router(trimmer.router)
    app.include_router(transcription.router)
    app.include_router(pixels.router)
    app.include_router(yolo.router)
    return app


app = create_app()
