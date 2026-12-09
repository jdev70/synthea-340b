"""
analytics/views.py
==================
DRF API views for each analytics materialized view.

Endpoints
---------
  GET  /api/analytics/population-health/        JSON + ?format=csv
  GET  /api/analytics/clinical-prevalence/      JSON + ?format=csv
  GET  /api/analytics/encounter-utilization/    JSON + ?format=csv
  GET  /api/analytics/medication-utilization/   JSON + ?format=csv
  GET  /api/analytics/risk-stratification/      JSON + ?format=csv
  GET  /api/analytics/payer-mix/                JSON + ?format=csv
  GET  /api/analytics/claim-financials/         JSON + ?format=csv

All views support:
  ?format=json        — default, DRF JSON renderer
  ?format=csv         — streaming CSV (Tableau Public compatible)
  ?page=N&page_size=N — pagination (JSON only; CSV streams full result)

Tableau Public notes
--------------------
Tableau Public cannot run a live Web Data Connector against a private server.
Instead, use the ?format=csv endpoints to download flat CSV files and upload
them as file-based data sources.  Each CSV starts with a header row.
The risk-stratification endpoint is the primary flat table; all other views
are pre-aggregated summaries for dashboards.
"""

import csv
import io
from typing import Any

from django.db import connection
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from django.http import StreamingHttpResponse

from .serializers import (
    ClaimFinancialsSerializer,
    ClinicalPrevalenceByBGSerializer,
    CountyGeoJSONSerializer,
    CountyHealthProfileSerializer,
    EncounterUtilizationSerializer,
    MedicationUtilizationSerializer,
    PayerMixSummarySerializer,
    PopulationHealthSummarySerializer,
    RiskStratificationSerializer,
)

# ── helpers ───────────────────────────────────────────────────────────────────

DEFAULT_PAGE_SIZE = 1000
MAX_PAGE_SIZE     = 5000


def _dictfetchall(cursor) -> list[dict]:
    """Return all rows from cursor as a list of dicts."""
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _paginate(rows: list, request) -> tuple[list, dict]:
    """Simple offset pagination.  Returns (page_rows, pagination_meta)."""
    try:
        page      = max(1, int(request.query_params.get("page", 1)))
        page_size = min(MAX_PAGE_SIZE, max(1, int(request.query_params.get("page_size", DEFAULT_PAGE_SIZE))))
    except (ValueError, TypeError):
        page, page_size = 1, DEFAULT_PAGE_SIZE

    total   = len(rows)
    start   = (page - 1) * page_size
    end     = start + page_size
    return rows[start:end], {
        "total":      total,
        "page":       page,
        "page_size":  page_size,
        "pages":      (total + page_size - 1) // page_size,
    }


class _EchoBuffer:
    """Minimal write-buffer for StreamingHttpResponse CSV output."""
    def write(self, value):
        return value


def _stream_csv(rows: list[dict], filename: str) -> StreamingHttpResponse:
    """Stream rows as a downloadable CSV file."""
    if not rows:
        response = StreamingHttpResponse("", content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response

    pseudo_buffer = _EchoBuffer()
    writer = csv.DictWriter(pseudo_buffer, fieldnames=list(rows[0].keys()), lineterminator="\r\n")

    def generate():
        yield writer.writeheader() or ",".join(rows[0].keys()) + "\r\n"
        for row in rows:
            yield writer.writerow(row) or ""

    # Build full CSV in memory (simpler; rows are pre-aggregated / bounded)
    output = io.StringIO()
    w = csv.DictWriter(output, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
    output.seek(0)

    response = StreamingHttpResponse(output, content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _view_response(view_name: str, serializer_class, filename: str, request, order_by: str = "1"):
    """
    Shared handler: query a materialized view, paginate (JSON) or stream (CSV).
    Falls back gracefully when the view does not yet exist.
    """
    fmt = request.query_params.get("format", "json").lower()

    try:
        with connection.cursor() as cur:
            cur.execute(f"SELECT * FROM {view_name} ORDER BY {order_by}")
            rows = _dictfetchall(cur)
    except Exception as exc:
        return Response(
            {"error": f"View '{view_name}' is not available. Run: python manage.py build_analytics_views",
             "detail": str(exc)},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    if fmt == "csv":
        return _stream_csv(rows, filename)

    page_rows, meta = _paginate(rows, request)
    serializer = serializer_class(page_rows, many=True)
    return Response({"pagination": meta, "results": serializer.data})


# ── view classes ──────────────────────────────────────────────────────────────

class PopulationHealthSummaryView(APIView):
    """
    Population health summary broken down by county / city / demographics / risk tier.

    Supports ?format=csv for Tableau Public flat-file import.
    Supports ?page=N&page_size=N for JSON pagination.
    """
    def get(self, request):
        return _view_response(
            "mv_population_health_summary",
            PopulationHealthSummarySerializer,
            "population_health_summary.csv",
            request,
            order_by="county, city, gender, race, age_decade",
        )


class ClinicalPrevalenceByBGView(APIView):
    """
    Condition prevalence rates per Census Block Group — drives SDoH choropleth maps.

    Supports ?format=csv for Tableau Public flat-file import.
    """
    def get(self, request):
        return _view_response(
            "mv_clinical_prevalence_by_bg",
            ClinicalPrevalenceByBGSerializer,
            "clinical_prevalence_by_block_group.csv",
            request,
            order_by="geoid",
        )


class EncounterUtilizationView(APIView):
    """
    Encounter volume, costs, and SDoH reason flags by facility / payer / month.

    Supports ?format=csv for Tableau Public flat-file import.
    Supports ?page=N&page_size=N for JSON pagination.
    """
    def get(self, request):
        return _view_response(
            "mv_encounter_utilization",
            EncounterUtilizationSerializer,
            "encounter_utilization.csv",
            request,
            order_by="encounter_month DESC, facility_name",
        )


class MedicationUtilizationView(APIView):
    """
    Medication utilization ranked by prescription count with cost & payer breakdown.

    Supports ?format=csv for Tableau Public flat-file import.
    """
    def get(self, request):
        return _view_response(
            "mv_medication_utilization",
            MedicationUtilizationSerializer,
            "medication_utilization.csv",
            request,
            order_by="prescription_count DESC",
        )


class RiskStratificationView(APIView):
    """
    Full per-patient risk profile including SDOH & opioid scores, payer, geography, and
    encounter financial totals.

    This is the PRIMARY flat table for Tableau Public ingestion.
    Download via ?format=csv to get all 1,184 patient rows in one file.

    Supports ?format=csv for Tableau Public flat-file import.
    Supports ?page=N&page_size=N for JSON pagination.
    """
    def get(self, request):
        return _view_response(
            "mv_risk_stratification",
            RiskStratificationSerializer,
            "risk_stratification.csv",
            request,
            order_by="opioid_score DESC NULLS LAST, sdoh_score DESC NULLS LAST",
        )


class PayerMixSummaryView(APIView):
    """
    Payer mix: coverage rates, financial totals, and quality-of-life scores by payer and
    encounter class.

    Supports ?format=csv for Tableau Public flat-file import.
    """
    def get(self, request):
        return _view_response(
            "mv_payer_mix_summary",
            PayerMixSummarySerializer,
            "payer_mix_summary.csv",
            request,
            order_by="total_billed DESC NULLS LAST",
        )


class ClaimFinancialsView(APIView):
    """
    Revenue cycle claim-level summary: charges, payments, adjustments, and outstanding
    balances broken down by payer and patient geography.

    Supports ?format=csv for Tableau Public flat-file import.
    Supports ?page=N&page_size=N for JSON pagination.
    """
    def get(self, request):
        return _view_response(
            "mv_claim_financials",
            ClaimFinancialsSerializer,
            "claim_financials.csv",
            request,
            order_by="service_month DESC NULLS LAST, claim_id",
        )


class CountyProfilesView(APIView):
    """
    Regional comparative health profile — one row per county (all 9).

    Columns include CDC PLACES measures, ACS SDOH indicators, ACS population,
    and synthetic cohort stats (non-zero for Grant County only).
    central_focus=true identifies Grant County (18053).

    Supports ?format=csv for Tableau Public flat-file import.
    Supports ?page=N&page_size=N for JSON pagination.
    """
    def get(self, request):
        return _view_response(
            "mv_county_health_profile",
            CountyHealthProfileSerializer,
            "county_health_profiles.csv",
            request,
            order_by="central_focus DESC, county_name",
        )


class CountyGeoJSONView(APIView):
    """
    County polygons as a GeoJSON FeatureCollection with health-stat properties.

    Intended for Mapbox GL choropleth maps.  Each feature carries the full set
    of CDC PLACES, ACS SDOH, population, and cohort stats as properties so a
    single fetch populates the entire map layer.

    Returns application/geo+json.  Does NOT support ?format=csv — the geometry
    column is not meaningful in flat-table form.
    """
    def get(self, request):
        try:
            with connection.cursor() as cur:
                cur.execute(
                    "SELECT * FROM mv_county_geojson ORDER BY central_focus DESC, county_name"
                )
                rows = _dictfetchall(cur)
        except Exception as exc:
            return Response(
                {"error": "mv_county_geojson is not available. "
                           "Run: python manage.py build_regional_views",
                 "detail": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        features = []
        for row in rows:
            import json as _json
            geom_str = row.pop("geom_geojson", None) or row.pop("geomgeojson", None)
            geometry = _json.loads(geom_str) if geom_str else None
            # centroid is a PostGIS point object — drop it (not JSON-serialisable here)
            row.pop("centroid", None)
            features.append({
                "type":       "Feature",
                "geometry":   geometry,
                "properties": row,
            })

        return Response(
            {"type": "FeatureCollection", "features": features},
            content_type="application/geo+json",
        )
