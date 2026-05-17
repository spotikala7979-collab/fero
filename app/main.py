from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api.routes import router
from app.core.config import app_settings
from app.core.logging import configure_logging, get_logger
from app.engines.radar import radar_engine
from app.engines.whale import whale_engine
from app.services.liquidation_service import liquidation_service

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

BASE_DIR  = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
logger    = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    if app_settings.enable_collectors:
        logger.info("Starting collectors")
        radar_engine.start()
        whale_engine.start()
        liquidation_service.start()
    else:
        logger.info("Collectors disabled by ENABLE_COLLECTORS=false")
    try:
        yield
    finally:
        logger.info("Stopping collectors")
        radar_engine.stop()
        whale_engine.stop()
        liquidation_service.stop()


app = FastAPI(title=app_settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=app_settings.cors_origins,
    allow_methods=["GET"],
    allow_headers=["*"],
)

app.include_router(router)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.get("/", response_class=HTMLResponse)
def radar_page(request: Request):
    return templates.TemplateResponse("radar.html", {"request": request, "app_name": app_settings.app_name})


@app.get("/whale", response_class=HTMLResponse)
def whale_page(request: Request):
    return templates.TemplateResponse("whale.html", {"request": request, "app_name": app_settings.app_name})
