"""Manual live-news refresh endpoint (single API worker)."""
import logging
import math
import threading
import time

from fastapi import APIRouter, HTTPException
from .. import config, deps
from ..live_news import refresh_news

router = APIRouter()
logger = logging.getLogger(__name__)
COOLDOWN_SECONDS = 300
_lock = threading.Lock()
_last_refresh = None


@router.post('/news/refresh')
def refresh():
    global _last_refresh
    if not config.FINNHUB_API_KEY:
        raise HTTPException(503, 'Set FINNHUB_API_KEY in backend/.env and restart the API.')
    if not config.CORPUS_PATH.exists():
        raise HTTPException(503, 'Run python ingest.py before refreshing news.')
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, 'A news refresh is already running.')
    try:
        if _last_refresh is not None:
            wait = math.ceil(COOLDOWN_SECONDS - (time.monotonic() - _last_refresh))
            if wait > 0:
                raise HTTPException(429, f'Please wait {wait} more seconds', headers={'Retry-After': str(wait)})
        try:
            with deps.index_lock:
                added = refresh_news()
        except Exception:
            logger.exception('News refresh failed')
            raise HTTPException(502, 'News refresh failed. Check backend logs and Finnhub configuration.') from None
        finally:
            _last_refresh = time.monotonic()
        return {'added': added}
    finally:
        _lock.release()
