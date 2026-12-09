from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/",           admin.site.urls),
    path("api/analytics/",   include("apps.analytics.urls",  namespace="analytics")),
    path("api/geography/",   include("apps.geography.urls",  namespace="geography")),
]
