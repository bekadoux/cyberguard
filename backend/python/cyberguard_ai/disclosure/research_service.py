"""Optional internal research inference service; never a source of risk decisions."""
import logging
import hmac
import os
from contextlib import asynccontextmanager
from threading import Lock

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..config import secret, valid_research_token

log = logging.getLogger(__name__)


class PredictionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    text: str = Field(min_length=1, max_length=10000)


def load_model():
    # Lazy import keeps the regular CPU worker independent of ML dependencies.
    import torch
    from .modernbert import ResearchModernBERT
    torch.set_num_threads(2)
    model = ResearchModernBERT(os.environ['AI_DISCLOSURE_RESEARCH_ARTIFACT'],
                             device=os.environ.get('AI_DISCLOSURE_RESEARCH_DEVICE', 'auto'))
    log.info('Disclosure research runtime: device=%s dtype=%s', model.device, model.dtype)
    return model


def create_app(loader=load_model, token=None):
    lock = Lock()

    @asynccontextmanager
    async def lifespan(app):
        app.state.token = secret('AI_DISCLOSURE_RESEARCH_TOKEN') if token is None else token
        if app.state.token and not valid_research_token(app.state.token):
            raise ValueError('Invalid research token')
        app.state.model = loader()
        yield
        app.state.model = None

    app = FastAPI(title='CyberGuard disclosure research only', lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _exc: RequestValidationError):
        # Default validation errors can echo incident text.
        return JSONResponse(status_code=422, content={'detail': 'Invalid research input'})

    @app.get('/readyz')
    def ready():
        if getattr(app.state, 'model', None) is None:
            raise HTTPException(503, 'Research model unavailable')
        model = app.state.model
        result = {'ready': True, 'research_only': True}
        if hasattr(model, 'device') and hasattr(model, 'dtype'):
            result.update(runtime_device=model.device.type, runtime_dtype=str(model.dtype).removeprefix('torch.'))
        return result

    @app.post('/predict')
    def predict(body: PredictionRequest, request: Request):
        expected = app.state.token
        supplied = request.headers.get('authorization', '')
        if expected and not hmac.compare_digest(supplied.encode(), ('Bearer ' + expected).encode()):
            raise HTTPException(401, 'Research authorization required')
        if not body.text.strip():
            raise HTTPException(422, 'Invalid research input')
        if getattr(app.state, 'model', None) is None:
            raise HTTPException(503, 'Research model unavailable')
        # Only one model inference at a time; no unbounded concurrent forwards.
        if not lock.acquire(blocking=False):
            raise HTTPException(503, 'Research model busy')
        try:
            return app.state.model.predict(body.text)
        except Exception:
            log.warning('Disclosure research inference unavailable')
            raise HTTPException(503, 'Research model unavailable') from None
        finally:
            lock.release()

    return app


app = create_app()
