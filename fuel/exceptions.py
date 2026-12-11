"""Consistent API error responses."""

from __future__ import annotations

from typing import Any

from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler


class UnprocessableEntity(APIException):
    status_code = 422
    default_code = "unprocessable_location"
    default_detail = "The request cannot be fulfilled for this location."


def _error_code(detail: Any, fallback: str) -> str:
    if isinstance(detail, dict) and detail:
        return _error_code(next(iter(detail.values())), fallback)
    if isinstance(detail, list) and detail:
        return _error_code(detail[0], fallback)
    return str(getattr(detail, "code", fallback))


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    response = exception_handler(exc, context)
    if response is not None:
        default_code = getattr(exc, "default_code", "validation_error")
        response.data = {
            "code": _error_code(response.data, default_code),
            "errors": response.data,
        }
    return response

