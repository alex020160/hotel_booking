import pytest
from common.errors import Problem
from gateway.limits import AuthLimiter


def test_rate_limit_has_retry_after_and_recovers():
    limiter=AuthLimiter(per_client=2,total=10,window=60)
    limiter.check('a',now=0);limiter.check('a',now=1)
    with pytest.raises(Problem) as failure:
        limiter.check('a',now=2)
    assert failure.value.status==429 and failure.value.headers=={'Retry-After':'58'}
    limiter.check('other',now=2)
    limiter.check('a',now=60)


def test_global_budget_survives_client_eviction():
    limiter=AuthLimiter(per_client=5,total=3,max_clients=2)
    for client in ['a','b','c']:limiter.check(client,now=1)
    assert len(limiter.clients)==2
    with pytest.raises(Problem):limiter.check('a',now=2)
    assert len(limiter.clients)==2 and len(limiter.requests)==3
    limiter.check('new',now=62)
