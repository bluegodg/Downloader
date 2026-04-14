from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import APP_NAME, STATIC_DIR
from app.routers.api import router as api_router
from app.routers.pages import router as pages_router
from app.utils.logging import configure_logging, get_logger

configure_logging()
logger = get_logger(__name__)

app = FastAPI(title=APP_NAME)
app.mount('/static', StaticFiles(directory=str(STATIC_DIR)), name='static')
app.include_router(pages_router)
app.include_router(api_router, prefix='/api', tags=['api'])

logger.info('application ready')


@app.get('/health')
def health() -> dict[str, str]:
    return {'status': 'ok'}
