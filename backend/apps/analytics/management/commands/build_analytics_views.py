"""
build_analytics_views  —  Analytics Layer management command
=============================================================
Creates (or replaces) all PostgreSQL MATERIALIZED VIEWs used by the analytics
API and Tableau Public exports.

Views created
-------------
  mv_population_health_summary      — cohort breakdown by county/city/demo/risk
  mv_clinical_prevalence_by_bg      — condition rates per block group (SDoH map)
  mv_encounter_utilization          — encounter volume by facility/class/month
  mv_medication_utilization         — top medications with cost & payer detail
  mv_risk_stratification            — full patient risk profile (care management)
  mv_payer_mix_summary              — payer mix, coverage & cost by encounter class
  mv_claim_financials               — claim-level revenue cycle summary

Usage
-----
  python manage.py build_analytics_views           # create / refresh all
  python manage.py build_analytics_views --refresh # REFRESH CONCURRENTLY (fast)
  python manage.py build_analytics_views --drop    # DROP + recreate from scratch
"""

from django.core.management.base import BaseCommand
from django.db import connection

# ---------------------------------------------------------------------------
# View definitions
# Each tuple: (view_name, create_sql)
# create_sql uses CREATE MATERIALIZED VIEW IF NOT EXISTS so it is safe on first run.
# ---------------------------------------------------------------------------

VIEWS: list[tuple[str, str]] = [

    # ── 1. Population Health Summary ─────────────────────────────────────────
    (
        "mv_population_health_summary",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_population_health_summary AS
        SELECT
            gc.name                                          AS county,
            p.city,
            p.gender,
            p.race,
            p.ethnicity,
            (DATE_PART('year', NOW()) - DATE_PART('year', p.birth_date))::int / 10 * 10
                                                             AS age_decade,
            COUNT(*)                                         AS patient_count,
            SUM(CASE WHEN p.death_date IS NULL THEN 0 ELSE 1 END) AS deceased_count,
            ROUND(AVG(rs.sdoh_score)::numeric,   2)          AS avg_sdoh_score,
            ROUND(AVG(rs.opioid_score)::numeric, 2)          AS avg_opioid_score,
            SUM(CASE WHEN rs.sdoh_score   >= 50 THEN 1 ELSE 0 END) AS high_sdoh_count,
            SUM(CASE WHEN rs.opioid_score >= 50 THEN 1 ELSE 0 END) AS high_opioid_count,
            ROUND(AVG(rs.sdoh_poverty)::numeric,    4)       AS avg_poverty_rate,
            ROUND(AVG(rs.sdoh_uninsured)::numeric,  4)       AS avg_uninsured_rate,
            ROUND(AVG(rs.sdoh_unemployed)::numeric, 4)       AS avg_unemployment_rate
        FROM patients_syntheticpatient p
        LEFT JOIN patients_patientriskscore rs ON rs.patient_id = p.id
        LEFT JOIN geography_county gc          ON gc.id         = p.county_id
        GROUP BY gc.name, p.city, p.gender, p.race, p.ethnicity, age_decade
        WITH DATA
        """,
    ),

    # ── 2. Clinical Prevalence by Block Group ─────────────────────────────────
    (
        "mv_clinical_prevalence_by_bg",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_clinical_prevalence_by_bg AS
        SELECT
            bg.geoid,
            bg.name                                          AS block_group_name,
            gc.name                                          AS county,
            COUNT(DISTINCT p.id)                             AS total_patients,

            -- Chronic condition counts (active only: stop_date IS NULL)
            COUNT(DISTINCT CASE WHEN cond.code IN (
                '44054006','73211009','359642000','8801005','9859006','15777000'
            ) AND cond.stop_date IS NULL THEN p.id END)      AS diabetes_n,

            COUNT(DISTINCT CASE WHEN cond.code IN (
                '38341003','59621000','1201005'
            ) AND cond.stop_date IS NULL THEN p.id END)      AS hypertension_n,

            COUNT(DISTINCT CASE WHEN cond.code IN (
                '414916001','238136002','408512008'
            ) AND cond.stop_date IS NULL THEN p.id END)      AS obesity_n,

            COUNT(DISTINCT CASE WHEN cond.code IN (
                '449868002','428041000124106','77176002','56294008','13645005'
            ) AND cond.stop_date IS NULL THEN p.id END)      AS smoking_copd_n,

            COUNT(DISTINCT CASE WHEN cond.code IN (
                '370143000','35489007','310496002','191616006'
            ) AND cond.stop_date IS NULL THEN p.id END)      AS depression_n,

            COUNT(DISTINCT CASE WHEN cond.code IN (
                '5602001','75544000','145121000','231477003','703848009',
                '1086471000','1086491000','1086501000','414730003','55680006'
            ) THEN p.id END)                                 AS opioid_n,

            ROUND(AVG(rs.sdoh_score)::numeric,    2)         AS avg_sdoh_score,
            ROUND(AVG(rs.sdoh_poverty)::numeric,   4)        AS avg_poverty_rate,
            ROUND(AVG(rs.sdoh_uninsured)::numeric,  4)       AS avg_uninsured_rate,
            ROUND(AVG(rs.sdoh_unemployed)::numeric, 4)       AS avg_unemployment_rate,
            ROUND(AVG(rs.sdoh_no_vehicle)::numeric, 4)       AS avg_no_vehicle_rate,
            ROUND(AVG(rs.sdoh_low_edu)::numeric,    4)       AS avg_low_edu_rate
        FROM geography_blockgroup bg
        JOIN patients_syntheticpatient p   ON p.block_group_id = bg.id
        LEFT JOIN patients_patientriskscore rs ON rs.patient_id = p.id
        LEFT JOIN geography_county gc      ON gc.id = bg.county_id
        LEFT JOIN patients_condition cond  ON cond.patient_id = p.id
        GROUP BY bg.geoid, bg.name, gc.name
        WITH DATA
        """,
    ),

    # ── 3. Encounter Utilization ──────────────────────────────────────────────
    (
        "mv_encounter_utilization",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_encounter_utilization AS
        SELECT
            COALESCE(f.name, 'No Facility')                  AS facility_name,
            COALESCE(f.facility_type, 'UNKNOWN')             AS facility_type,
            COALESCE(py.name, 'No Payer')                    AS payer_name,
            COALESCE(py.ownership, 'UNKNOWN')                AS payer_ownership,
            DATE_TRUNC('month', e.start_time)                AS encounter_month,
            e.encounter_class,
            COUNT(*)                                         AS encounter_count,
            COUNT(DISTINCT e.patient_id)                     AS unique_patients,
            ROUND(SUM(e.base_encounter_cost)::numeric,  2)   AS total_base_cost,
            ROUND(SUM(e.total_claim_cost)::numeric,     2)   AS total_claim_cost,
            ROUND(SUM(e.payer_coverage)::numeric,       2)   AS total_payer_coverage,
            ROUND(SUM(e.total_claim_cost - COALESCE(e.payer_coverage,0))::numeric, 2)
                                                             AS total_patient_responsibility,
            ROUND(AVG(e.total_claim_cost)::numeric, 2)       AS avg_claim_cost,
            SUM(CASE WHEN e.reason_description ILIKE '%diabetes%'
                       OR e.reason_description ILIKE '%hypertens%' THEN 1 ELSE 0 END)
                                                             AS chronic_disease_encounters,
            SUM(CASE WHEN e.reason_description ILIKE '%opioid%'
                       OR e.reason_description ILIKE '%overdose%' THEN 1 ELSE 0 END)
                                                             AS opioid_encounters
        FROM patients_encounter e
        LEFT JOIN providers_facility f  ON f.id  = e.facility_id
        LEFT JOIN patients_payer    py  ON py.id = e.payer_id
        GROUP BY f.name, f.facility_type, py.name, py.ownership,
                 encounter_month, e.encounter_class
        WITH DATA
        """,
    ),

    # ── 4. Medication Utilization ─────────────────────────────────────────────
    (
        "mv_medication_utilization",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_medication_utilization AS
        SELECT
            m.code                                           AS rxnorm_code,
            COALESCE(py.name, 'No Payer')                    AS payer_name,
            COALESCE(py.ownership, 'UNKNOWN')                AS payer_ownership,
            COUNT(*)                                         AS prescription_count,
            COUNT(DISTINCT m.patient_id)                     AS unique_patients,
            ROUND(SUM(m.total_cost)::numeric,     2)         AS total_cost,
            ROUND(SUM(m.payer_coverage)::numeric, 2)         AS total_payer_coverage,
            ROUND(AVG(m.total_cost)::numeric,     2)         AS avg_cost_per_prescription,
            ROUND(AVG(m.payer_coverage)::numeric, 2)         AS avg_payer_coverage,
            -- Distinct medication names for this code (brand + generic variants)
            STRING_AGG(DISTINCT m.description, '; '
                       ORDER BY m.description)               AS medication_names,
            -- Distinct reason descriptions for this code
            STRING_AGG(DISTINCT NULLIF(TRIM(m.reason_description), ''), '; '
                       ORDER BY NULLIF(TRIM(m.reason_description), ''))
                                                             AS reason_descriptions
        FROM patients_medication m
        LEFT JOIN patients_payer py ON py.id = m.payer_id
        GROUP BY m.code, py.name, py.ownership
        WITH DATA
        """,
    ),

    # ── 5. Risk Stratification ────────────────────────────────────────────────
    (
        "mv_risk_stratification",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_risk_stratification AS
        SELECT
            p.id                                             AS patient_id,
            p.synthea_id,
            p.first_name,
            p.last_name,
            p.birth_date,
            DATE_PART('year', NOW()) - DATE_PART('year', p.birth_date)
                                                             AS age,
            p.gender,
            p.race,
            p.ethnicity,
            p.city,
            p.zip_code,
            p.state,
            p.death_date,
            gc.name                                          AS county,
            bg.geoid                                         AS block_group_geoid,
            zt.zcta5ce                                       AS zip_code_tabulation_area,

            -- Payer (most recent active transition)
            py_cur.name                                      AS current_payer,
            py_cur.ownership                                 AS payer_ownership,

            -- Risk scores
            rs.sdoh_score,
            rs.opioid_score,
            rs.sdoh_poverty,
            rs.sdoh_uninsured,
            rs.sdoh_unemployed,
            rs.sdoh_no_vehicle,
            rs.sdoh_low_edu,
            rs.opioid_condition_flag,
            rs.opioid_rx_flag,

            -- Tier labels
            CASE
                WHEN rs.sdoh_score >= 50 THEN 'High'
                WHEN rs.sdoh_score >= 25 THEN 'Medium'
                ELSE 'Low'
            END                                              AS sdoh_tier,
            CASE
                WHEN rs.opioid_score >= 50 THEN 'High'
                WHEN rs.opioid_score >= 25 THEN 'Medium'
                ELSE 'Low'
            END                                              AS opioid_tier,

            -- Encounter summary
            enc_agg.encounter_count,
            enc_agg.total_claim_cost,
            enc_agg.total_payer_coverage,
            enc_agg.total_patient_responsibility
        FROM patients_syntheticpatient p
        LEFT JOIN patients_patientriskscore rs  ON rs.patient_id  = p.id
        LEFT JOIN geography_county gc           ON gc.id          = p.county_id
        LEFT JOIN geography_blockgroup bg       ON bg.id          = p.block_group_id
        LEFT JOIN geography_zcta zt             ON zt.id          = p.zcta_id

        -- Latest payer via subquery on most-recent transition
        LEFT JOIN LATERAL (
            SELECT py2.name, py2.ownership
            FROM patients_payertransition pt2
            JOIN patients_payer py2 ON py2.id = pt2.payer_id
            WHERE pt2.patient_id = p.id
            ORDER BY pt2.start_date DESC
            LIMIT 1
        ) py_cur ON TRUE

        -- Per-patient encounter financial aggregates
        LEFT JOIN LATERAL (
            SELECT
                COUNT(*)                                     AS encounter_count,
                ROUND(SUM(e2.total_claim_cost)::numeric, 2)  AS total_claim_cost,
                ROUND(SUM(e2.payer_coverage)::numeric,   2)  AS total_payer_coverage,
                ROUND(SUM(e2.total_claim_cost - COALESCE(e2.payer_coverage,0))::numeric, 2)
                                                             AS total_patient_responsibility
            FROM patients_encounter e2
            WHERE e2.patient_id = p.id
        ) enc_agg ON TRUE
        WITH DATA
        """,
    ),

    # ── 6. Payer Mix Summary ──────────────────────────────────────────────────
    (
        "mv_payer_mix_summary",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_payer_mix_summary AS
        SELECT
            py.name                                          AS payer_name,
            py.ownership                                     AS payer_type,
            e.encounter_class,
            COUNT(*)                                         AS encounter_count,
            COUNT(DISTINCT e.patient_id)                     AS unique_patients,
            ROUND(SUM(e.base_encounter_cost)::numeric,  2)   AS total_base_cost,
            ROUND(SUM(e.total_claim_cost)::numeric,     2)   AS total_billed,
            ROUND(SUM(e.payer_coverage)::numeric,       2)   AS total_covered,
            ROUND(SUM(e.total_claim_cost - COALESCE(e.payer_coverage,0))::numeric, 2)
                                                             AS total_uncovered,
            ROUND(
                100.0 * SUM(e.payer_coverage) / NULLIF(SUM(e.total_claim_cost), 0),
            2)                                               AS coverage_pct,
            ROUND(AVG(e.total_claim_cost)::numeric,     2)   AS avg_claim_cost,
            py.amount_covered                                AS payer_total_covered_all,
            py.amount_uncovered                              AS payer_total_uncovered_all,
            py.revenue                                       AS payer_revenue,
            py.unique_customers,
            py.member_months,
            py.qols_avg
        FROM patients_encounter e
        JOIN patients_payer py ON py.id = e.payer_id
        GROUP BY py.name, py.ownership, e.encounter_class,
                 py.amount_covered, py.amount_uncovered, py.revenue,
                 py.unique_customers, py.member_months, py.qols_avg
        WITH DATA
        """,
    ),

    # ── 7. Claim Financials (Revenue Cycle) ───────────────────────────────────
    (
        "mv_claim_financials",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_claim_financials AS
        SELECT
            cl.synthea_id                                    AS claim_id,
            DATE_TRUNC('month', cl.service_date)             AS service_month,
            cl.status_primary,
            cl.status_secondary,
            py_pri.name                                      AS primary_payer,
            py_pri.ownership                                 AS primary_payer_type,
            py_sec.name                                      AS secondary_payer,
            gc.name                                          AS patient_county,
            p.city                                           AS patient_city,
            p.gender,
            p.race,

            -- Aggregate transaction financials
            ROUND(SUM(CASE WHEN txn.transaction_type = 'CHARGE'
                      THEN txn.amount ELSE 0 END)::numeric, 2) AS total_charged,
            ROUND(SUM(CASE WHEN txn.transaction_type = 'PAYMENT'
                      THEN ABS(txn.amount) ELSE 0 END)::numeric, 2) AS total_payments,
            ROUND(SUM(CASE WHEN txn.transaction_type = 'ADJUSTMENT'
                      THEN ABS(txn.amount) ELSE 0 END)::numeric, 2) AS total_adjustments,
            ROUND(SUM(txn.outstanding)::numeric, 2)          AS total_outstanding,
            COUNT(txn.id)                                    AS line_item_count,

            -- Claim-level outstanding (summary columns)
            cl.outstanding_primary,
            cl.outstanding_secondary,
            cl.outstanding_p
        FROM patients_claim cl
        JOIN patients_syntheticpatient p ON p.id = cl.patient_id
        LEFT JOIN patients_payer py_pri ON py_pri.id = cl.primary_insurance_id
        LEFT JOIN patients_payer py_sec ON py_sec.id = cl.secondary_insurance_id
        LEFT JOIN geography_county gc   ON gc.id     = p.county_id
        LEFT JOIN patients_claimtransaction txn ON txn.claim_id = cl.id
        GROUP BY cl.synthea_id, cl.service_date, cl.status_primary, cl.status_secondary,
                 py_pri.name, py_pri.ownership, py_sec.name,
                 gc.name, p.city, p.gender, p.race,
                 cl.outstanding_primary, cl.outstanding_secondary, cl.outstanding_p
        WITH DATA
        """,
    ),
]

# Unique indexes to support REFRESH CONCURRENTLY — one per view
UNIQUE_INDEXES: list[tuple[str, str, str]] = [
    # (index_name, view_name, columns)
    ("mv_phs_idx",  "mv_population_health_summary",   "county, city, gender, race, ethnicity, age_decade"),
    ("mv_cpbg_idx", "mv_clinical_prevalence_by_bg",   "geoid"),
    ("mv_eu_idx",   "mv_encounter_utilization",       "facility_name, payer_name, encounter_month, encounter_class"),
    ("mv_mu_idx",   "mv_medication_utilization",      "rxnorm_code, payer_name"),
    ("mv_rs_idx",   "mv_risk_stratification",         "patient_id"),
    ("mv_pm_idx",   "mv_payer_mix_summary",           "payer_name, encounter_class"),
    ("mv_cf_idx",   "mv_claim_financials",            "claim_id"),
]


class Command(BaseCommand):
    help = "Create or refresh analytics MATERIALIZED VIEWs in PostGIS."

    def add_arguments(self, parser):
        parser.add_argument(
            "--refresh",
            action="store_true",
            help="REFRESH CONCURRENTLY all views (fast, requires existing data)",
        )
        parser.add_argument(
            "--drop",
            action="store_true",
            help="DROP all views then recreate from scratch",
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

        self.stdout.write(self.style.SUCCESS("Analytics materialized views ready."))

    # ── helpers ───────────────────────────────────────────────────────────────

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
