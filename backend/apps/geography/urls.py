from django.urls import path
from apps.analytics.views import CountyGeoJSONView

app_name = "geography"

urlpatterns = [
    path("counties/geojson/", CountyGeoJSONView.as_view(), name="county-geojson"),
]
