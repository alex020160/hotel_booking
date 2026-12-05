import asyncio
import json
import os
import re
import time
from pathlib import Path
from contextlib import asynccontextmanager
from uuid import uuid4
import httpx
from fastapi import Request
from fastapi.responses import Response, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from common.config import ACCESS_URL, PLACEMENT_URL
from common.web import make_app, Problem, request_id
from gateway.limits import AuthLimiter

ROOT = Path(__file__).resolve().parent.parent
spec = json.loads((ROOT/'openapi.json').read_text(encoding='utf-8'))
spec['paths'] = {p:v for p,v in spec['paths'].items() if p.startswith('/api/v1')}
spec['info']['description'] = 'REST API прототипа системы бронирования.'
routes = [(re.compile('^'+re.sub(r'\{[^}]+\}',r'[^/]+',p)+'$'), set(methods)) for p,methods in spec['paths'].items()]
auth_limiter = AuthLimiter(per_client=int(os.getenv('AUTH_REQUESTS_PER_MINUTE', '60')), total=int(os.getenv('AUTH_TOTAL_PER_MINUTE', '300')))

@asynccontextmanager
async def lifespan(app):
    app.state.client = httpx.AsyncClient(trust_env=False,limits=httpx.Limits(max_connections=40,max_keepalive_connections=20))
    yield
    await app.state.client.aclose()

app = make_app('gateway')
app.router.lifespan_context = lifespan
app.mount('/static',StaticFiles(directory=ROOT/'web'),name='static')

@app.get('/')
async def index():
    return FileResponse(ROOT/'web/index.html')

@app.get('/openapi.json')
async def openapi():
    return JSONResponse(spec)

@app.get('/ready')
async def readiness(request: Request):
    async def probe(base):
        try:
            result = await request.app.state.client.get(base + '/ready', timeout=1.5)
            return result.status_code == 200 and result.json().get('status') == 'ready'
        except (httpx.HTTPError, ValueError):
            return False
    if not all(await asyncio.gather(probe(ACCESS_URL), probe(PLACEMENT_URL))):
        raise Problem(503, 'DEPENDENCY_UNAVAILABLE', 'Система временно не готова к работе')
    return {'status': 'ready', 'service': 'gateway'}

@app.api_route('/api/v1/{path:path}',methods=['GET','POST','PATCH','PUT','DELETE'])
async def proxy(path:str,request:Request):
    matches = [methods for regex,methods in routes if regex.fullmatch(request.url.path)]
    if not matches:
        raise Problem(404,'ROUTE_NOT_FOUND','Маршрут не найден')
    if request.method.lower() not in set().union(*matches):
        raise Problem(405,'METHOD_NOT_ALLOWED','Метод недоступен')
    if path in ['auth/login', 'auth/register'] and request.method == 'POST':
        auth_limiter.check(request.client.host if request.client else 'unknown')
    start = time.monotonic()
    base = ACCESS_URL if path == 'me' or path.split('/')[0] in ['auth','users','guests'] else PLACEMENT_URL
    headers = {k:v for k,v in request.headers.items() if k.lower() in ['authorization','content-type','idempotency-key']}
    headers['X-Request-ID'] = request_id.get() or str(uuid4())
    try:
        async with asyncio.timeout(5):
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > 65536:
                    raise Problem(413,'BODY_TOO_LARGE','Слишком большой запрос')
                body.extend(chunk)
            headers['X-Request-Budget-Ms'] = str(max(1,int((5-(time.monotonic()-start))*1000)))
            upstream = await request.app.state.client.request(request.method,base+'/api/v1/'+path,params=request.query_params,content=bytes(body),headers=headers,timeout=5)
    except (TimeoutError,httpx.TimeoutException):
        raise Problem(504,'UPSTREAM_TIMEOUT','Ответ не получен вовремя; при повторе создания сохраните ключ') from None
    except httpx.HTTPError:
        raise Problem(503,'DEPENDENCY_UNAVAILABLE','Сервис временно недоступен') from None
    result_headers = {k:v for k,v in upstream.headers.items() if k.lower() in ['content-type','www-authenticate','x-user-role','retry-after']}
    return Response(content=upstream.content,status_code=upstream.status_code,headers=result_headers)
