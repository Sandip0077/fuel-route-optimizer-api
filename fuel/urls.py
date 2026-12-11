"""Versioned fuel API routes."""

from django.urls import path

from fuel.views import HealthView, RouteView

urlpatterns = [path("health", HealthView.as_view(), name="health")]
urlpatterns += [path("route", RouteView.as_view(), name="route")]

