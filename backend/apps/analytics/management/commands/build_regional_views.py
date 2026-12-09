"""
build_regional_views  —  Regional comparative analytics views
=============================================================
Creates two PostgreSQL MATERIALIZED VIEWs that surface all 9 surrounding
counties as a comparative dataset — without requiring synthetic patient cohorts
for those counties.

Both views draw exclusively from already-populated tables:
  - geography_county         (polygons, centroids, central_focus flag)
  - demographics_syntheademographicdistribution  (ACS population totals)
  - healthstats_placesdatavalue  (CDC PLACES measures: county level)
  - patients_syntheticpatient    (cohort size — non-zero for Grant only)
  - patients_patientriskscore    (avg risk scores — Grant only)

Views created
-------------
  mv_county_health_profile
      One row per county.  All CDC PLACES measures pivoted into named columns,
      ACS population, SDOH indicators, cohort patient count, and avg risk scores.
      Drives the /api/analytics/county-profiles/ endpoint and Tableau comparisons.

  mv_county_geojson
      Same data with ST_AsGeoJSON(geom) embedded as a text column.
      Drives the /api/geography/counties/geojson/ endpoint for Mapbox GL.

Usage
-----
    python manage.py build_regional_views            # create / refresh all
    python manage.py build_regional_views --refresh  # REFRESH CONCURRENTLY
    python manage.py build_regional_views --drop     # DROP + recreate
"""

from django.core.management.base import BaseCommand
from django.db import connection

# ---------------------------------------------------------------------------
# Shared PLACES pivot sub-expression
# Each measure is stored as a separate row in healthstats_placesdatavalue;
# we pivot them into columns using conditional aggregation.
# data_value is stored as a 0–1 float; multiply by 100 to get a percentage.
# ---------------------------------------------------------------------------

_PLACES_PIVOT = """
    ROUND((MAX(CASE WHEN pm.measure_id = 'DIABETES'    THEN pdv.data_value END) * 100)::numeric, 1)
        AS diabetes_pct,
    ROUND((MAX(CASE WHEN pm.measure_id = 'BPHIGH'      THEN pdv.data_value END) * 100)::numeric, 1)
        AS hypertension_pct,
    ROUND((MAX(CASE WHEN pm.measure_id = 'OBESITY'     THEN pdv.data_value END) * 100)::numeric, 1)
        AS obesity_pct,
    ROUND((MAX(CASE WHEN pm.measure_id = 'CSMOKING'    THEN pdv.data_value END) * 100)::numeric, 1)
        AS smoking_pct,
    ROUND((MAX(CASE WHEN pm.measure_id = 'DEPRESSION'  THEN pdv.data_value END) * 100)::numeric, 1)
        AS depression_pct,
    ROUND((MAX(CASE WHEN pm.measure_id = 'MHLTH'       THEN pdv.data_value END) * 100)::numeric, 1)
        AS poor_mental_health_pct,
    ROUND((MAX(CASE WHEN pm.measure_id = 'PHLTH'       THEN pdv.data_value END) * 100)::numeric, 1)
        AS poor_physical_health_pct,
    ROUND((MAX(CASE WHEN pm.measure_id = 'ACCESS2'     THEN pdv.data_value END) * 100)::numeric, 1)
        AS lack_insurance_pct,
    ROUND((MAX(CASE WHEN pm.measure_id = 'CHECKUP'     THEN pdv.data_value END) * 100)::numeric, 1)
        AS routine_checkup_pct,
    ROUND((MAX(CASE WHEN pm.measure_id = 'OPIOID_DEATH' THEN pdv.data_value END) * 100000)::numeric, 1)
        AS opioid_death_rate_per_100k
"""

_COUNTY_PROFILE_SELECT = f"""
    SELECT
        c.geoid,
        c.name                          AS county_name,
        c.central_focus,
        c.centroid,

        -- ACS population (county-level SyntheaDemographicDistribution row)
        dem.total_population,

        -- CDC PLACES measures (county-level, most recent vintage = 2024)
        {_PLACES_PIVOT},

        -- ACS SDOH indicators aggregated from block-group level
        ROUND(AVG(bg_acs.poverty_rate  )::numeric, 4)  AS avg_poverty_rate,
        ROUND(AVG(bg_acs.uninsured_rate)::numeric, 4)  AS avg_uninsured_rate,
        ROUND(AVG(bg_acs.unemp_rate    )::numeric, 4)  AS avg_unemployment_rate,
        ROUND(AVG(bg_acs.no_vehicle_rate)::numeric, 4) AS avg_no_vehicle_rate,
        ROUND(AVG(bg_acs.low_edu_rate  )::numeric, 4)  AS avg_low_edu_rate,

        -- Synthetic cohort (non-zero for Grant County only)
        COUNT(DISTINCT p.id)            AS cohort_patient_count,
        ROUND(AVG(rs.sdoh_score  )::numeric, 2) AS avg_sdoh_score,
        ROUND(AVG(rs.opioid_score)::numeric, 2) AS avg_opioid_score

    FROM geography_county c

    -- ACS county-level population
    LEFT JOIN demographics_syntheademographicdistribution dem
        ON  dem.geoid       = c.geoid
        AND dem.vintage_year = 2024

    -- CDC PLACES county-level measures
    LEFT JOIN healthstats_placesdatavalue pdv
        ON  pdv.geoid       = c.geoid
        AND pdv.vintage_year = 2024
    LEFT JOIN healthstats_placesmeasure pm
        ON  pm.id = pdv.measure_id

    -- Block-group ACS SDOH rates (derived inline from ACSRawValue)
    LEFT JOIN (
        SELECT
            bg.county_id,
            -- Poverty rate: B17001_002E (below poverty) / B17001_001E (denominator)
            CASE WHEN MAX(CASE WHEN av.variable_code = 'B17001_001E' THEN arv.estimate END) > 0
                 THEN MAX(CASE WHEN av.variable_code = 'B17001_002E' THEN arv.estimate END)
                    / MAX(CASE WHEN av.variable_code = 'B17001_001E' THEN arv.estimate END)
                 ELSE NULL END AS poverty_rate,
            -- Uninsured rate: B27010_017E / B27010_001E
            CASE WHEN MAX(CASE WHEN av.variable_code = 'B27010_001E' THEN arv.estimate END) > 0
                 THEN MAX(CASE WHEN av.variable_code = 'B27010_017E' THEN arv.estimate END)
                    / MAX(CASE WHEN av.variable_code = 'B27010_001E' THEN arv.estimate END)
                 ELSE NULL END AS uninsured_rate,
            -- Unemployment rate: B23025_005E / B23025_002E
            CASE WHEN MAX(CASE WHEN av.variable_code = 'B23025_002E' THEN arv.estimate END) > 0
                 THEN MAX(CASE WHEN av.variable_code = 'B23025_005E' THEN arv.estimate END)
                    / MAX(CASE WHEN av.variable_code = 'B23025_002E' THEN arv.estimate END)
                 ELSE NULL END AS unemp_rate,
            -- No-vehicle rate: B08201_002E / B08201_001E
            CASE WHEN MAX(CASE WHEN av.variable_code = 'B08201_001E' THEN arv.estimate END) > 0
                 THEN MAX(CASE WHEN av.variable_code = 'B08201_002E' THEN arv.estimate END)
                    / MAX(CASE WHEN av.variable_code = 'B08201_001E' THEN arv.estimate END)
                 ELSE NULL END AS no_vehicle_rate,
            -- Low education rate: B15003_002..016 sum / B15003_001E
            CASE WHEN MAX(CASE WHEN av.variable_code = 'B15003_001E' THEN arv.estimate END) > 0
                 THEN SUM(CASE WHEN av.variable_code IN (
                              'B15003_002E','B15003_003E','B15003_004E','B15003_005E',
                              'B15003_006E','B15003_007E','B15003_008E','B15003_009E',
                              'B15003_010E','B15003_011E','B15003_012E','B15003_013E',
                              'B15003_014E','B15003_015E','B15003_016E'
                          ) THEN arv.estimate ELSE 0 END)
                    / MAX(CASE WHEN av.variable_code = 'B15003_001E' THEN arv.estimate END)
                 ELSE NULL END AS low_edu_rate
        FROM geography_blockgroup bg
        JOIN demographics_acsrawvalue  arv ON arv.geoid = bg.geoid
                                           AND arv.vintage_year = 2024
        JOIN demographics_acsvariable  av  ON av.id = arv.variable_id
        GROUP BY bg.county_id, bg.geoid
    ) bg_acs ON bg_acs.county_id = c.id

    -- Synthetic patients (Grant County only)
    LEFT JOIN patients_syntheticpatient  p  ON p.county_id = c.id
    LEFT JOIN patients_patientriskscore  rs ON rs.patient_id = p.id

    GROUP BY
        c.geoid, c.name, c.central_focus, c.centroid,
        dem.total_population
"""

VIEWS: list[tuple[str, str]] = [

    # ── 1. County Health Profile ──────────────────────────────────────────────
    (
        "mv_county_health_profile",
        f"""
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_county_health_profile AS
        {_COUNTY_PROFILE_SELECT}
        WITH DATA
        """,
    ),

    # ── 2. County GeoJSON  (same data + geometry for Mapbox GL) ──────────────
    (
        "mv_county_geojson",
        f"""
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_county_geojson AS
        SELECT
            prof.*,
            ST_AsGeoJSON(c.geom)::text  AS geom_geojson
        FROM mv_county_health_profile prof
        JOIN geography_county c ON c.geoid = prof.geoid
        WITH DATA
        """,
    ),

    # ── 3. Regional Health Comparison  (Tableau roadmap datasource) ───────────
    # Flattens mv_county_health_profile into a long-format measure table so
    # Tableau can pivot all health statistics into a single bar/ranking chart
    # without calculated-field gymnastics.  One row per (county, measure).
    (
        "mv_regional_health_comparison",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_regional_health_comparison AS
        WITH base AS (SELECT * FROM mv_county_health_profile)
        SELECT
            geoid,
            county_name,
            central_focus,
            total_population,
            cohort_patient_count,
            avg_sdoh_score,
            avg_opioid_score,
            measure_id,
            measure_label,
            measure_category,
            county_value,
            -- National reference baselines (CDC PLACES 2024 national crude prevalence)
            national_ref,
            ROUND((county_value - national_ref)::numeric, 1)          AS delta_vs_national,
            ROUND(
                CASE WHEN national_ref > 0
                     THEN (county_value - national_ref) / national_ref * 100
                     ELSE NULL END::numeric, 1
            )                                                           AS pct_above_national,
            -- Grant County value for side-by-side reference on every row
            MAX(CASE WHEN central_focus THEN county_value END)
                OVER (PARTITION BY measure_id)                         AS grant_value,
            ROUND((
                county_value -
                MAX(CASE WHEN central_focus THEN county_value END)
                    OVER (PARTITION BY measure_id)
            )::numeric, 1)                                             AS delta_vs_grant,
            -- Rank within the 9-county region (1 = highest burden)
            RANK() OVER (
                PARTITION BY measure_id
                ORDER BY county_value DESC NULLS LAST
            )                                                           AS burden_rank
        FROM base
        CROSS JOIN LATERAL (VALUES
            ('DIABETES',          'Diabetes Prevalence',          'Health Outcomes',    base.diabetes_pct,             8.8),
            ('BPHIGH',            'Hypertension Prevalence',      'Health Outcomes',    base.hypertension_pct,         45.4),
            ('OBESITY',           'Obesity Prevalence',           'Health Outcomes',    base.obesity_pct,              31.5),
            ('CSMOKING',          'Current Smoking',              'Unhealthy Behaviors',base.smoking_pct,              14.0),
            ('DEPRESSION',        'Depression Prevalence',        'Health Outcomes',    base.depression_pct,            6.0),
            ('MHLTH',             'Poor Mental Health (≥14 days)', 'Health Outcomes',   base.poor_mental_health_pct,   12.0),
            ('PHLTH',             'Poor Physical Health (≥14 days)','Health Outcomes',  base.poor_physical_health_pct, 11.5),
            ('ACCESS2',           'Lack of Health Insurance',     'Prevention',         base.lack_insurance_pct,        9.6),
            ('CHECKUP',           'No Routine Checkup (past yr)', 'Prevention',         base.routine_checkup_pct,      22.1),
            ('OPIOID_DEATH',      'Opioid Death Rate (/100k)',    'Substance Use',      base.opioid_death_rate_per_100k,32.0),
            ('SDOH_POVERTY',      'Poverty Rate',                 'Social Determinants',ROUND((base.avg_poverty_rate*100)::numeric,1), 12.6),
            ('SDOH_UNINSURED',    'Uninsured Rate',               'Social Determinants',ROUND((base.avg_uninsured_rate*100)::numeric,1),8.6),
            ('SDOH_UNEMPLOYMENT', 'Unemployment Rate',            'Social Determinants',ROUND((base.avg_unemployment_rate*100)::numeric,1),3.6),
            ('SDOH_NO_VEHICLE',   'No-Vehicle Household Rate',    'Social Determinants',ROUND((base.avg_no_vehicle_rate*100)::numeric,1),8.7),
            ('SDOH_LOW_EDU',      'Low Educational Attainment',   'Social Determinants',ROUND((base.avg_low_edu_rate*100)::numeric,1),11.9)
        ) AS m(measure_id, measure_label, measure_category, county_value, national_ref)
        WHERE county_value IS NOT NULL
        WITH DATA
        """,
    ),
]

UNIQUE_INDEXES: list[tuple[str, str, str]] = [
    ("mv_chp_idx",  "mv_county_health_profile",     "geoid"),
    ("mv_cgj_idx",  "mv_county_geojson",             "geoid"),
    ("mv_rhc_idx",  "mv_regional_health_comparison", "geoid, measure_id"),
]


class Command(BaseCommand):
    help = (
        "Create or refresh regional comparative materialized views "
        "(mv_county_health_profile, mv_county_geojson, mv_regional_health_comparison). "
        "Surfaces all 9 counties with CDC PLACES, ACS SDOH, and cohort stats."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--refresh",
            action="store_true",
            help="REFRESH CONCURRENTLY all regional views (fast, requires existing data).",
        )
        parser.add_argument(
            "--drop",
            action="store_true",
            help="DROP all regional views then recreate from scratch.",
        )

    def handle(self, *args, **options):
        with connection.cursor() as cur:
            if options["drop"]:
                self._drop_views(cur)

            if options["refresh"] and not options["drop"]:
                self._refresh_views(cur)
            else:
                self._create_views(cur)
                self._create_indexes(cur)

        self.stdout.write(self.style.SUCCESS("Regional comparative views ready."))

    def _drop_views(self, cur):
        for name, _ in reversed(VIEWS):
            self.stdout.write(f"  DROP MATERIALIZED VIEW IF EXISTS {name}")
            cur.execute(f"DROP MATERIALIZED VIEW IF EXISTS {name} CASCADE")

    def _create_views(self, cur):
        for name, sql in VIEWS:
            self.stdout.write(f"  CREATE MATERIALIZED VIEW {name}")
            cur.execute(sql)

    def _refresh_views(self, cur):
        for name, _ in VIEWS:
            self.stdout.write(f"  REFRESH MATERIALIZED VIEW CONCURRENTLY {name}")
            cur.execute(f"REFRESH MATERIALIZED VIEW CONCURRENTLY {name}")

    def _create_indexes(self, cur):
        for idx_name, view_name, cols in UNIQUE_INDEXES:
            self.stdout.write(f"  CREATE UNIQUE INDEX {idx_name} ON {view_name}({cols})")
            cur.execute(
                f"CREATE UNIQUE INDEX IF NOT EXISTS {idx_name} "
                f"ON {view_name} ({cols})"
            )
