from django.urls import path
from .views import (
    ClaimFinancialsView,
    ClinicalPrevalenceByBGView,
    CountyGeoJSONView,
    CountyProfilesView,
    EncounterUtilizationView,
    MedicationUtilizationView,
    PayerMixSummaryView,
    PopulationHealthSummaryView,
    RiskStratificationView,
)

app_name = "analytics"

urlpatterns = [
    path("population-health/",     PopulationHealthSummaryView.as_view(), name="population-health"),
    path("clinical-prevalence/",   ClinicalPrevalenceByBGView.as_view(),  name="clinical-prevalence"),
    path("encounter-utilization/", EncounterUtilizationView.as_view(),    name="encounter-utilization"),
    path("medication-utilization/",MedicationUtilizationView.as_view(),   name="medication-utilization"),
    path("risk-stratification/",   RiskStratificationView.as_view(),      name="risk-stratification"),
    path("payer-mix/",             PayerMixSummaryView.as_view(),         name="payer-mix"),
    path("claim-financials/",      ClaimFinancialsView.as_view(),         name="claim-financials"),
    path("county-profiles/",       CountyProfilesView.as_view(),          name="county-profiles"),
    path("county-geojson/",        CountyGeoJSONView.as_view(),           name="county-geojson"),
]
