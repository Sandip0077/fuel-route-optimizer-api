"""HTTP views for the fuel API."""

from __future__ import annotations

from django.http import JsonResponse
from django.views import View


class HealthView(View):
    """Return process health without touching external services."""

    def get(self, request: object) -> JsonResponse:
        return JsonResponse({"status": "ok"})

