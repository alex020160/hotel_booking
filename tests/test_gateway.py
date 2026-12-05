import asyncio
import httpx
from gateway.limits import AuthLimiter


def gateway_module(monkeypatch):
    # No database or running services are needed for transport-boundary checks.
    monkeypatch.setenv('SERVICE_KEY','local-gateway-test-key-1234567890')
    from gateway import main
    return main


def test_gateway_limits_public_auth_without_forwarding(monkeypatch):
    gateway=gateway_module(monkeypatch)
    monkeypatch.setattr(gateway,'auth_limiter',AuthLimiter(per_client=2,total=10))
    calls=[]
    async def scenario():
        async with gateway.app.router.lifespan_context(gateway.app):
            async def upstream(*args,**kwargs):
                calls.append(args)
                return httpx.Response(401,json={'code':'LOGIN_FAILED','message':'Ошибка входа','request_id':'test'})
            monkeypatch.setattr(gateway.app.state.client,'request',upstream)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app),base_url='http://test') as client:
                assert (await client.post('/api/v1/auth/login',json={})).status_code==401
                assert (await client.post('/api/v1/auth/register',json={})).status_code==401
                response=await client.post('/api/v1/auth/register',json={})
                assert response.status_code==429 and int(response.headers['retry-after'])>=1
                assert response.json()['code']=='AUTH_RATE_LIMIT' and len(calls)==2
    asyncio.run(scenario())


def test_gateway_rejects_large_stream_before_forwarding(monkeypatch):
    gateway=gateway_module(monkeypatch)
    monkeypatch.setattr(gateway,'auth_limiter',AuthLimiter())
    async def scenario():
        async with gateway.app.router.lifespan_context(gateway.app):
            async def forbidden(*args,**kwargs):
                raise AssertionError('Oversized body reached a backend')
            async def chunks():
                for _ in range(4):yield b'x'*20000
            monkeypatch.setattr(gateway.app.state.client,'request',forbidden)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app),base_url='http://test') as client:
                response=await client.post('/api/v1/auth/register',content=chunks())
                assert response.status_code==413 and response.json()['code']=='BODY_TOO_LARGE'
    asyncio.run(scenario())


def test_gateway_readiness_detects_unavailable_service(monkeypatch):
    gateway=gateway_module(monkeypatch)
    async def scenario():
        async with gateway.app.router.lifespan_context(gateway.app):
            async def unavailable(*args,**kwargs):
                return httpx.Response(503,json={'status':'unavailable'})
            monkeypatch.setattr(gateway.app.state.client,'request',unavailable)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app),base_url='http://test') as client:
                assert (await client.get('/health')).status_code==200
                response=await client.get('/ready')
                assert response.status_code==503 and response.json()['code']=='DEPENDENCY_UNAVAILABLE'
    asyncio.run(scenario())


def test_unexpected_error_preserves_request_id_and_hides_details(monkeypatch):
    gateway=gateway_module(monkeypatch)
    rid='9c83a5f2-c5c1-434e-98d7-c5ef3d0bf2ef'
    async def scenario():
        async with gateway.app.router.lifespan_context(gateway.app):
            async def fail(*args,**kwargs):
                raise RuntimeError('private exception details')
            monkeypatch.setattr(gateway.app.state.client,'request',fail)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app),base_url='http://test') as client:
                response=await client.get('/api/v1/hotels',headers={'X-Request-ID':rid})
                assert response.status_code==500 and response.headers['x-request-id']==rid
                assert response.json()['request_id']==rid and response.json()['code']=='INTERNAL_ERROR'
                assert 'private exception details' not in response.text
    asyncio.run(scenario())
