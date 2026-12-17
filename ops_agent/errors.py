class PolicyRefusal(Exception):
    """A request the backend refuses. The reason code is stable; message and extra are safe to show."""

    def __init__(self, status_code: int, reason: str, message: str, **extra: object) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.reason = reason
        self.message = message
        self.extra = extra
