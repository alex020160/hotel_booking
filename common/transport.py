import httpx
from common.config import SERVICE_KEY
from common.context import remaining, request_id
from common.errors import Problem

client = httpx.Client(timeout=1.0, trust_env=False)


def internal(base, method, path, body=None):
    try:
        result = client.request(
            method, base + path, json=body, timeout=min(1.0, remaining()),
            headers={
                'X-Service-Key': SERVICE_KEY,
                'X-Request-ID': request_id.get(),
                'X-Request-Budget-Ms': str(max(1, int(remaining() * 1000))),
            },
        )
    except httpx.HTTPError:
        raise Problem(503, 'DEPENDENCY_UNAVAILABLE', 'Сервис временно недоступен') from None
    if result.status_code >= 500:
        raise Problem(503, 'DEPENDENCY_UNAVAILABLE', 'Сервис временно недоступен')
    return result
