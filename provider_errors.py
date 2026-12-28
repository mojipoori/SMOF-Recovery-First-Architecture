"""Provider error classification shared by the Requesty gateway and client.

Only an explicit provider quota/credit exhaustion signal is terminal. Transport,
rate-limit, authentication, malformed response, and server failures remain
recoverable workflow events. Authentication/configuration failures may require
an operator to repair the server environment, but do not masquerade as an
exhausted Requesty balance.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import json
import re


EXHAUSTION_PATTERNS = (
    r"insufficient[_ ]quota",
    r"quota[_ ]exceeded",
    r"credits?[_ ]exhausted",
    r"insufficient[_ ]credits?",
    r"billing[_ ]hard[_ ]limit",
    r"account[_ ]balance[_ ](is[_ ])?insufficient",
    r"no[_ ]credits?[_ ]remaining",
    r"payment[_ ]required",
    r"out[_ ]of[_ ]credits?",
    r"no[_ ]balance",
    r"balance[_ ]too[_ ]low",
    r"credits?[_ ]depleted",
)


@dataclass
class ProviderFailure(RuntimeError):
    message: str
    category: str = "provider_error"
    retryable: bool = True
    provider_exhausted: bool = False
    http_status: int | None = None

    def __str__(self) -> str:
        return self.message


class RequestyExhaustedError(ProviderFailure):
    def __init__(self, message: str, http_status: int | None = None):
        super().__init__(
            message=message,
            category="requesty_exhausted",
            retryable=False,
            provider_exhausted=True,
            http_status=http_status,
        )


def _flatten_error(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, str):
        text = value
        try:
            parsed = json.loads(value)
        except Exception:
            return text
        return _flatten_error(parsed)
    if isinstance(value, dict):
        preferred = []
        for key in ("message", "error", "detail", "code", "type", "status"):
            if key in value:
                preferred.append(_flatten_error(value[key]))
        for key, item in value.items():
            if key not in {"message", "error", "detail", "code", "type", "status"}:
                preferred.append(_flatten_error(item))
        return " ".join(part for part in preferred if part)
    if isinstance(value, (list, tuple)):
        return " ".join(_flatten_error(item) for item in value)
    return str(value) if value is not None else ""


def classify_provider_failure(
    status_code: int | None,
    body: Any,
) -> ProviderFailure:
    """Classify an HTTP/provider error without treating every 429 as exhaustion."""
    message = _flatten_error(body).strip() or f"Provider request failed (HTTP {status_code})."
    lower = message.casefold().replace("-", "_")

    if any(re.search(pattern, lower, re.IGNORECASE) for pattern in EXHAUSTION_PATTERNS):
        return RequestyExhaustedError(message, status_code)

    if status_code == 402:
        # HTTP 402 is a strong billing signal, but require no contradictory
        # indication that it is merely a model-specific parameter issue.
        return RequestyExhaustedError(message, status_code)
    if status_code == 429 or any(
        marker in lower
        for marker in ("rate limit", "too many requests", "throttl", "request rate")
    ):
        return ProviderFailure(message, "rate_limited", True, False, status_code)
    if status_code in (401, 403) or any(
        marker in lower
        for marker in ("invalid api key", "unauthorized", "authentication failed", "permission denied")
    ):
        return ProviderFailure(message, "provider_auth_or_permission", True, False, status_code)
    if (status_code is not None and 500 <= status_code <= 599) or any(
        marker in lower for marker in ("service unavailable", "temporarily unavailable", "upstream overloaded")
    ):
        return ProviderFailure(message, "provider_server_error", True, False, status_code)
    if status_code in (400, 404, 405, 413, 422):
        return ProviderFailure(message, "provider_request_error", False, False, status_code)
    return ProviderFailure(message, "provider_error", True, False, status_code)


def failure_payload(error: BaseException) -> dict[str, Any]:
    if isinstance(error, ProviderFailure):
        return {
            "message": error.message,
            "category": error.category,
            "retryable": error.retryable,
            "provider_exhausted": error.provider_exhausted,
            "http_status": error.http_status,
        }
    return {
        "message": f"{type(error).__name__}: {error}",
        "category": "model_server_error",
        "retryable": True,
        "provider_exhausted": False,
        "http_status": None,
    }


def exception_from_payload(payload: Any) -> ProviderFailure:
    if not isinstance(payload, dict):
        return ProviderFailure(_flatten_error(payload) or "Unknown model server error.")
    message = str(payload.get("message") or "Unknown model server error.")
    if payload.get("provider_exhausted") is True or payload.get("category") == "requesty_exhausted":
        return RequestyExhaustedError(message, payload.get("http_status"))
    return ProviderFailure(
        message=message,
        category=str(payload.get("category") or "model_server_error"),
        retryable=bool(payload.get("retryable", True)),
        provider_exhausted=False,
        http_status=payload.get("http_status") if isinstance(payload.get("http_status"), int) else None,
    )
