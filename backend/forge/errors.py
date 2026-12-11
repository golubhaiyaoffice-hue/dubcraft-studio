"""The one structured error type shared by every layer.

It lives in its own module so the lowest-level helpers (``paths``) can raise a
machine-readable code without importing the project model, which imports them.

The HTTP status is carried on the exception: a client distinguishes "you asked
wrongly" (400), "that project is gone" (404), "revision conflict" (409) and
"this build does not do that yet" (501) from the code alone, never by parsing a
message.
"""
from __future__ import annotations


class ProjectError(RuntimeError):
    """Structured refusal. Raise with code + reason + next action."""

    #: Default HTTP mapping; ``None`` means "derive from the code".
    http_status: int | None = None

    def __init__(self, code: str, reason: str, next_action: str = "",
                 retryable: bool = False, http_status: int | None = None):
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason
        self.next_action = next_action
        self.retryable = retryable
        if http_status is not None:
            self.http_status = http_status

    def as_dict(self) -> dict:
        return {"ok": False, "code": self.code, "reason": self.reason,
                "next_action": self.next_action, "retryable": self.retryable}
