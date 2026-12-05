import logging
import time
from contextlib import asynccontextmanager
from uuid import UUID, uuid4
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException
from common.config import SERVICE_KEY

from common.context import deadline, request_id
from common.errors import Problem
from common.transport import client

log = logging.getLogger('hotel')
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(name)s %(message)s')
# HTTPX must not log authentication requests or URL query parameters.
logging.getLogger('httpx').setLevel(logging.WARNING)

def error(status, code, message, headers=None):
    headers = {**(headers or {}), **({'WWW-Authenticate': 'Bearer'} if status == 401 else {})}
    return JSONResponse({'code': code, 'message': message, 'request_id': request_id.get() or str(uuid4())}, status_code=status, headers=headers)

def make_app(name):
    @asynccontextmanager
    async def lifespan(app):
        yield
        client.close()

    app = FastAPI(title=name, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware('http')
    async def trace(request: Request, call_next):
        try:
            rid = str(UUID(request.headers.get('X-Request-ID', '')))
        except ValueError:
            rid = str(uuid4())
        try:
            budget = min(5000, max(1, int(request.headers.get('X-Request-Budget-Ms', '5000'))))
        except ValueError:
            budget = 5000
        rt = request_id.set(rid)
        dt = deadline.set(time.monotonic() + budget / 1000)
        start = time.monotonic()
        try:
            try:
                response = await call_next(request)
            except Exception as exc:
                log.error('request_id=%s unexpected_type=%s', rid, type(exc).__name__)
                response = error(500, 'INTERNAL_ERROR', 'Внутренняя ошибка')
            response.headers['X-Request-ID'] = rid
            if request.url.path.startswith('/api/v1'):
                response.headers['Cache-Control'] = 'no-store'
            response.headers['X-Content-Type-Options'] = 'nosniff'
            log.info('request_id=%s method=%s path=%s status=%s duration_ms=%.1f', rid, request.method, request.url.path, response.status_code, (time.monotonic()-start)*1000)
            return response
        finally:
            deadline.reset(dt)
            request_id.reset(rt)

    @app.exception_handler(Problem)
    async def business_error(request, exc):
        return error(exc.status, exc.code, exc.message, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return error(422, 'VALIDATION_ERROR', 'Проверьте поля и формат запроса')

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error(exc.status_code, 'HTTP_ERROR', 'Ресурс или метод недоступен')

    @app.exception_handler(DBAPIError)
    async def database_error(request, exc):
        return error(503, 'DATABASE_UNAVAILABLE', 'Операция с базой данных не завершена')

    @app.exception_handler(PoolTimeout)
    async def pool_error(request, exc):
        return error(503, 'DATABASE_BUSY', 'База данных занята; повторите запрос')

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        log.error('request_id=%s unexpected_type=%s', request_id.get(), type(exc).__name__)
        return error(500, 'INTERNAL_ERROR', 'Внутренняя ошибка')

    @app.get('/health')
    def health():
        return {'status': 'ok', 'service': name}
    return app

def service_only(request: Request):
    import secrets
    if not secrets.compare_digest(request.headers.get('X-Service-Key', ''), SERVICE_KEY):
        raise Problem(403, 'SERVICE_KEY_REQUIRED', 'Внутренний интерфейс')

def role(context, *roles):
    if context['role'] not in roles:
        raise Problem(403, 'FORBIDDEN', 'Недостаточно полномочий')

def bearer(request):
    scheme, _, token = request.headers.get('Authorization', '').partition(' ')
    if scheme.lower() != 'bearer' or not token or len(token) > 256:
        raise Problem(401, 'SESSION_REQUIRED', 'Требуется вход')
    return token
