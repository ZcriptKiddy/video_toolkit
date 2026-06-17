from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.core.config import settings


router = APIRouter()
templates = Jinja2Templates(directory=settings.templates_dir)


@router.get("/", response_class=HTMLResponse)
async def home(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "app_name": settings.app_name,
            "app_subtitle": settings.app_subtitle,
            "version": settings.app_version,
        },
    )


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "phase": "functional-modules"}
