"""One error type for every expected failure, rendered as friendly JSON.

Unexpected exceptions are caught in main.py, logged with a traceback and a
reference id, and the user only sees a short message with that id.
"""
from typing import Any, Dict, List, Optional


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        field_errors: Optional[List[Dict[str, Any]]] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.field_errors = field_errors or []
        self.extra = extra or {}

    def to_dict(self) -> Dict[str, Any]:
        body: Dict[str, Any] = {"error": {"code": self.code, "message": self.message}}
        if self.field_errors:
            body["error"]["fields"] = self.field_errors
        body["error"].update(self.extra)
        return body
