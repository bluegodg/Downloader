from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates

from app.config import OUTPUT_DIR, TEMPLATES_DIR
from app.services.diagnostics_service import diagnostics_service
from app.services.file_service import file_service
from app.utils.url import build_download_url

router = APIRouter()
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


@router.get('/', response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, 'index.html', {})


@router.get('/history', response_class=HTMLResponse)
async def history(request: Request):
    files = [
        {
            'filename': item.filename,
            'download_url': build_download_url(item.relative_path),
            'size': item.size,
            'size_text': _format_file_size(item.size),
            'modified_at_text': item.modified_at.strftime('%Y-%m-%d %H:%M:%S'),
        }
        for item in file_service.list_output_files()
    ]
    return templates.TemplateResponse(request, 'history.html', {'files': files})


@router.get('/diagnostics', response_class=HTMLResponse)
async def diagnostics(request: Request):
    snapshot = diagnostics_service.build_snapshot()
    return templates.TemplateResponse(request, 'diagnostics.html', snapshot)


@router.get('/downloads/{filename:path}')
async def download_file(filename: str):
    base = OUTPUT_DIR.resolve()
    target = (base / filename).resolve()
    if base not in target.parents and target != base:
        raise HTTPException(status_code=404, detail='file not found')
    if not target.is_file():
        raise HTTPException(status_code=404, detail='file not found')
    return FileResponse(path=target, filename=target.name)


def _format_file_size(size: int) -> str:
    if size < 1024:
        return f'{size} B'
    units = ['KB', 'MB', 'GB']
    value = size / 1024
    unit_index = 0
    while value >= 1024 and unit_index < len(units) - 1:
        value /= 1024
        unit_index += 1
    precision = 1 if value >= 10 or unit_index == 0 else 2
    return f'{value:.{precision}f} {units[unit_index]}'
