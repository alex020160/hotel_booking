class Problem(Exception):
    """An expected application failure, translated to HTTP at the API boundary."""

    def __init__(self, status, code, message, headers=None):
        self.status, self.code, self.message = status, code, message
        self.headers = headers or {}
