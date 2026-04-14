from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.schemas.download import DownloadRequest
from app.schemas.parse import ParseRequest
from app.services.download_service import download_service
from app.services.parse_service import parse_service
from app.utils.errors import DownloaderError
from app.utils.logging import get_logger

logger = get_logger(__name__)

router = APIRouter()


@router.post('/parse')
async def parse_source(payload: ParseRequest):
    try:
        result = await parse_service.parse_source(payload.source)
        logger.info(
            'parse success platform=%s content_type=%s resources=%s',
            result.platform,
            result.content_type,
            len(result.resources),
        )
        return {'success': True, 'data': result.model_dump(mode='json')}
    except DownloaderError as exc:
        logger.warning('parse failed code=%s status=%s', exc.code, exc.status_code)
        return JSONResponse(
            status_code=exc.status_code,
            content={'success': False, 'error': {'code': exc.code, 'message': exc.message}},
        )
    except Exception:
        logger.exception('parse internal error')
        return JSONResponse(
            status_code=500,
            content={'success': False, 'error': {'code': 'internal_error', 'message': '服务内部错误，请稍后重试。'}},
        )


@router.post('/download')
async def download(payload: DownloadRequest):
    try:
        result = await download_service.execute(payload)
        logger.info(
            'download success platform=%s content_type=%s output_mode=%s filename=%s size=%s',
            payload.platform,
            payload.content_type,
            payload.output_mode,
            result.filename,
            result.size,
        )
        return {'success': True, 'data': result.model_dump(mode='json')}
    except DownloaderError as exc:
        logger.warning(
            'download failed platform=%s content_type=%s code=%s status=%s',
            payload.platform,
            payload.content_type,
            exc.code,
            exc.status_code,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={'success': False, 'error': {'code': exc.code, 'message': exc.message}},
        )
    except Exception:
        logger.exception(
            'download internal error platform=%s content_type=%s output_mode=%s',
            payload.platform,
            payload.content_type,
            payload.output_mode,
        )
        return JSONResponse(
            status_code=500,
            content={'success': False, 'error': {'code': 'internal_error', 'message': '服务内部错误，请稍后重试。'}},
        )
