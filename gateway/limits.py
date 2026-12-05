import math
import time
from collections import OrderedDict, deque
from common.errors import Problem


class AuthLimiter:
    """Bounded admission control for the single Gateway process."""

    def __init__(self, per_client=60, total=300, window=60, max_clients=1024):
        if min(per_client, total, window, max_clients) <= 0:
            raise ValueError('Authentication limits must be positive')
        self.per_client, self.total = per_client, total
        self.window, self.max_clients = window, max_clients
        self.clients = OrderedDict()
        self.requests = deque()

    def check(self, client, now=None):
        # Called on the event loop, with no await inside the state update.
        now = time.monotonic() if now is None else now
        while self.requests and self.requests[0] <= now - self.window:
            self.requests.popleft()
        history = self.clients.pop(client, deque())
        while history and history[0] <= now - self.window:
            history.popleft()
        self.clients[client] = history
        while len(self.clients) > self.max_clients:
            self.clients.popitem(last=False)
        queue = history if len(history) >= self.per_client else self.requests
        if len(history) >= self.per_client or len(self.requests) >= self.total:
            wait = max(1, math.ceil(queue[0] + self.window - now))
            raise Problem(429, 'AUTH_RATE_LIMIT', 'Слишком много попыток. Повторите позже.', {'Retry-After': str(wait)})
        history.append(now)
        self.requests.append(now)
