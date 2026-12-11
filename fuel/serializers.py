"""Input validation for route calculations."""

from __future__ import annotations

from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer[dict[str, object]]):
    start = serializers.CharField(max_length=120, trim_whitespace=True)
    finish = serializers.CharField(max_length=120, trim_whitespace=True)
    corridor_miles = serializers.FloatField(required=False, default=5, min_value=1, max_value=30)
    initial_fuel_miles = serializers.FloatField(
        required=False, default=500, min_value=0, max_value=500
    )

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if attrs["start"] == attrs["finish"]:
            raise serializers.ValidationError(
                {"finish": "must differ from start"}, code="same_location"
            )
        return attrs
