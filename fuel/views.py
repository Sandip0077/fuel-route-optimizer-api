"""HTTP views for the fuel API."""

from __future__ import annotations

from django.core.cache import cache
from django.http import Http404, HttpResponse, JsonResponse
from django.views import View
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from fuel.serializers import RouteRequestSerializer
from fuel.services.mapview import leaflet_html
from fuel.services.route_service import calculate_route
from fuel.services.routing import RoutingError


class HealthView(View):
    """Return process health without touching external services."""

    def get(self, request: object) -> JsonResponse:
        return JsonResponse({"status": "ok"})


class RouteView(APIView):
    """Calculate a route from query-string or JSON input."""

    @extend_schema(request=RouteRequestSerializer, responses={200: dict})
    def post(self, request: object) -> Response:
        return self._calculate(request.data)

    @extend_schema(parameters=[RouteRequestSerializer], responses={200: dict})
    def get(self, request: object) -> Response:
        return self._calculate(request.query_params)

    @staticmethod
    def _calculate(data: object) -> Response:
        serializer = RouteRequestSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        try:
            response = calculate_route(serializer.validated_data)
        except RoutingError as exc:
            return Response(
                {"code": "routing_unavailable", "errors": {"route": str(exc)}}, status=502
            )
        result = Response(response)
        result["X-Compute-Time-Ms"] = str(response["meta"]["compute_ms"])
        return result


class RouteMapView(View):
    """Serve a cached route as a Leaflet visualization without provider calls."""

    def get(self, request: object, route_id: str) -> HttpResponse:
        detail = cache.get(f"fuel:route-detail:{route_id}")
        if not detail:
            raise Http404("route map was not found or has expired")
        geojson = detail["response"]["map"]["geojson"]
        return HttpResponse(
            leaflet_html(route_id, geojson), content_type="text/html; charset=utf-8"
        )

