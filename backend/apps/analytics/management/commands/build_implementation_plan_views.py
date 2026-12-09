"""
build_implementation_plan_views  —  Marion Health Implementation Plan 2026-2029
================================================================================
Creates (or replaces) all PostgreSQL MATERIALIZED VIEWs that provide the
statistical baseline and ongoing measurement support for each service line in
the Marion Health Implementation Plan 2026–2029.

Views created
-------------
  mv_ip_behavioral_health_diabetes  — Behavioral Health / Diabetes service line
      Baseline population of diabetic patients with elevated A1c proxy, smoking
      co-morbidity, depression co-morbidity, and behavioral-health referral
      encounters.  Supports Years 1–3 tracking of BH referrals, IOP program
      need, and weight-management BH consultations.

  mv_ip_cardiovascular_hypertension — Healthy Hearts / Cardiovascular service line
      Hypertension patient cohort flagged for severely-elevated BP proxy
      conditions, facility-level intervention encounter counts, and payer/SDoH
      overlay for community outreach stratification.  Supports the 20% annual
      increase goal in BP-intervention documentation.

  mv_ip_pharmacy_access             — Outpatient Pharmacy / 340B service line
      Uninsured and underinsured patient prescription summary, naloxone and
      MAT medication counts, 340B-eligible-encounter proxy, and readmission
      signals for bedside medication delivery impact tracking.

  mv_ip_tobacco_cessation           — Tobacco / Nicotine Prevention service line
      Smoking, COPD, and nicotine-dependence patient cohort by county (Grant,
      Blackford, Jay) with cessation medication presence, SDoH transport and
      poverty overlays, and facility engagement for school/community outreach
      targeting.

  mv_ip_diabetes_management         — Diabetes Chronic Disease service line
      Full outpatient diabetes management view: diabetic patient cohort, proxy
      A1c-severity tiers, insulin prescription status, educator-encounter
      linkage, referral-completion proxy, and telehealth-eligibility flag
      (transportation SDoH barrier).

  mv_ip_maternal_child              — Maternal Child / Great Beginnings service line
      Obstetric-encounter cohort with hypertensive-pregnancy flag, prenatal
      encounter counts, SDoH barriers (transport, poverty, uninsured), remote-
      patient-monitoring eligibility, payer coverage, and pediatric-encounter
      linkage.

Usage
-----
  python manage.py build_implementation_plan_views           # create / refresh all
  python manage.py build_implementation_plan_views --refresh # REFRESH CONCURRENTLY
  python manage.py build_implementation_plan_views --drop    # DROP + recreate

SNOMED CT code sets used
------------------------
  Diabetes (type 1/2/pre):  44054006, 73211009, 359642000, 8801005, 9859006, 15777000
  Hypertension:             38341003, 59621000, 1201005
  Obesity / high BMI:       414916001, 238136002, 408512008
  Smoking / COPD:           449868002, 428041000124106, 77176002, 56294008, 13645005
  Nicotine dependence:      56294008, 191919003, 449868002
  Depression / anxiety:     370143000, 35489007, 310496002, 191616006, 197480006
  Opioid-related:           5602001, 75544000, 145121000, 231477003, 703848009
  Hypertensive pregnancy:   10752641000119102, 398254007, 48194001
  Prenatal / pregnancy:     72892002, 169563005, 47200007, 34842007
  Behavioral health visit:  ENCOUNTER reason_description keywords (behavioral, therapy,
                            counseling, mental health, depression, anxiety, substance)
  MAT medications (RxNorm): buprenorphine, methadone, naltrexone, naloxone
  Cessation medications:    varenicline, bupropion, nicotine replacement
  Insulin (keyword):        insulin
"""

from django.core.management.base import BaseCommand
from django.db import connection

# ---------------------------------------------------------------------------
# View definitions — (view_name, create_sql)
# ---------------------------------------------------------------------------

VIEWS: list[tuple[str, str]] = [

    # ── 1. Behavioral Health / Diabetes ──────────────────────────────────────
    #
    #  Supports:
    #   • Year 1 baseline: diabetic patients w/ high A1c proxy at Northwood
    #   • Referral tracking: encounters coded as behavioral/counseling
    #   • IOP exploration: opioid + substance-use patients needing MAT support
    #   • Weight management: obesity co-morbidity with BH referral flag
    #   • Years 1–3: smoking cessation referral pipeline
    (
        "mv_ip_behavioral_health_diabetes",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_ip_behavioral_health_diabetes AS
        WITH diabetic_patients AS (
            SELECT DISTINCT p.id AS patient_id
            FROM patients_syntheticpatient p
            JOIN patients_condition cond ON cond.patient_id = p.id
            WHERE cond.code IN (
                '44054006','73211009','359642000','8801005','9859006','15777000'
            )
            AND cond.stop_date IS NULL
        ),
        bh_encounters AS (
            -- Proxy for behavioral health referral visits
            SELECT
                e.patient_id,
                COUNT(*)                                         AS bh_encounter_count,
                MIN(e.start_time)                                AS first_bh_encounter,
                MAX(e.start_time)                                AS last_bh_encounter
            FROM patients_encounter e
            WHERE (
                e.reason_description ILIKE '%behavioral%'
                OR e.reason_description ILIKE '%counseling%'
                OR e.reason_description ILIKE '%mental health%'
                OR e.reason_description ILIKE '%therapy%'
                OR e.reason_description ILIKE '%depression%'
                OR e.reason_description ILIKE '%anxiety%'
                OR e.description     ILIKE '%behavioral%'
                OR e.description     ILIKE '%counseling%'
                OR e.description     ILIKE '%mental health%'
                OR e.description     ILIKE '%therapy%'
            )
            GROUP BY e.patient_id
        ),
        facility_encounters AS (
            SELECT
                e.patient_id,
                f.name                                           AS facility_name,
                COUNT(*)                                         AS total_encounters
            FROM patients_encounter e
            JOIN providers_facility f ON f.id = e.facility_id
            WHERE f.name ILIKE '%northwood%'
               OR f.name ILIKE '%south%'
               OR f.name ILIKE '%family medicine%'
            GROUP BY e.patient_id, f.name
        )
        SELECT
            p.id                                                 AS patient_id,
            p.city,
            gc.name                                              AS county,
            bg.geoid                                             AS block_group_geoid,
            p.gender,
            p.race,
            p.ethnicity,
            DATE_PART('year', NOW()) - DATE_PART('year', p.birth_date)
                                                                 AS age,
            COALESCE(py_cur.name, 'No Payer')                   AS current_payer,
            COALESCE(py_cur.ownership, 'UNKNOWN')                AS payer_ownership,

            -- Diabetes flags
            (dp.patient_id IS NOT NULL)                          AS has_diabetes,

            -- High A1c proxy: diabetes + obesity (metabolic syndrome signal)
            (dp.patient_id IS NOT NULL
             AND EXISTS (
                SELECT 1 FROM patients_condition c2
                WHERE c2.patient_id = p.id
                AND c2.code IN ('414916001','238136002','408512008')
                AND c2.stop_date IS NULL
            ))                                                   AS high_a1c_proxy,

            -- Behavioral health referral proxy
            COALESCE(bhe.bh_encounter_count, 0)                  AS bh_encounter_count,
            (bhe.bh_encounter_count > 0)                         AS has_bh_referral,
            bhe.first_bh_encounter,
            bhe.last_bh_encounter,

            -- Depression / anxiety co-morbidity
            EXISTS (
                SELECT 1 FROM patients_condition c3
                WHERE c3.patient_id = p.id
                AND c3.code IN ('370143000','35489007','310496002','191616006','197480006')
                AND c3.stop_date IS NULL
            )                                                    AS has_depression_anxiety,

            -- Smoking / COPD co-morbidity (cessation referral eligibility)
            EXISTS (
                SELECT 1 FROM patients_condition c4
                WHERE c4.patient_id = p.id
                AND c4.code IN ('449868002','428041000124106','77176002','56294008','13645005')
                AND c4.stop_date IS NULL
            )                                                    AS has_smoking_copd,

            -- Obesity / weight management co-morbidity
            EXISTS (
                SELECT 1 FROM patients_condition c5
                WHERE c5.patient_id = p.id
                AND c5.code IN ('414916001','238136002','408512008')
                AND c5.stop_date IS NULL
            )                                                    AS has_obesity,

            -- Substance use / opioid (IOP candidate)
            EXISTS (
                SELECT 1 FROM patients_condition c6
                WHERE c6.patient_id = p.id
                AND c6.code IN ('5602001','75544000','145121000','231477003','703848009',
                                '1086471000','1086491000','1086501000','414730003','55680006')
            )                                                    AS has_opioid_condition,
            rs.opioid_rx_flag,

            -- MAT medication present (IOP support indicator)
            EXISTS (
                SELECT 1 FROM patients_medication m
                WHERE m.patient_id = p.id
                AND (
                    m.description ILIKE '%buprenorphine%'
                    OR m.description ILIKE '%methadone%'
                    OR m.description ILIKE '%naltrexone%'
                )
            )                                                    AS has_mat_medication,

            -- SDoH risk
            rs.sdoh_score,
            rs.sdoh_poverty,
            rs.sdoh_unemployed,
            rs.sdoh_no_vehicle,

            -- Facility engagement proxy
            fe.facility_name                                     AS primary_facility,
            COALESCE(fe.total_encounters, 0)                     AS facility_encounter_count

        FROM patients_syntheticpatient p
        LEFT JOIN diabetic_patients       dp  ON dp.patient_id  = p.id
        LEFT JOIN bh_encounters           bhe ON bhe.patient_id = p.id
        LEFT JOIN patients_patientriskscore rs ON rs.patient_id = p.id
        LEFT JOIN geography_county        gc  ON gc.id          = p.county_id
        LEFT JOIN geography_blockgroup    bg  ON bg.id          = p.block_group_id
        LEFT JOIN LATERAL (
            SELECT py2.name, py2.ownership
            FROM patients_payertransition pt2
            JOIN patients_payer py2 ON py2.id = pt2.payer_id
            WHERE pt2.patient_id = p.id
            ORDER BY pt2.start_date DESC
            LIMIT 1
        ) py_cur ON TRUE
        LEFT JOIN LATERAL (
            SELECT fe2.facility_name, fe2.total_encounters
            FROM (
                SELECT f.name AS facility_name, COUNT(*) AS total_encounters
                FROM patients_encounter e
                JOIN providers_facility f ON f.id = e.facility_id
                WHERE e.patient_id = p.id
                GROUP BY f.name
                ORDER BY COUNT(*) DESC
                LIMIT 1
            ) fe2
        ) fe ON TRUE
        WITH DATA
        """,
    ),

    # ── 2. Cardiovascular / Hypertension ─────────────────────────────────────
    #
    #  Supports:
    #   • Baseline: hypertensive patients by facility / county / payer
    #   • Severely elevated BP proxy (crisis hypertension SNOMED codes)
    #   • 20% annual intervention-documentation increase target
    #   • Inpatient vs outpatient vs community stratification
    #   • SDoH overlay for community outreach targeting (Second Harvest, Bridges)
    (
        "mv_ip_cardiovascular_hypertension",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_ip_cardiovascular_hypertension AS
        SELECT
            COALESCE(f.name, 'No Facility')                      AS facility_name,
            COALESCE(f.facility_type, 'UNKNOWN')                 AS facility_type,
            COALESCE(py.name, 'No Payer')                        AS payer_name,
            COALESCE(py.ownership, 'UNKNOWN')                    AS payer_type,
            gc.name                                              AS county,
            p.city,
            p.gender,
            p.race,
            (DATE_PART('year', NOW()) - DATE_PART('year', p.birth_date))::int / 10 * 10
                                                                 AS age_decade,
            e.encounter_class,

            COUNT(DISTINCT p.id)                                 AS patient_count,
            COUNT(DISTINCT e.id)                                 AS encounter_count,

            -- Hypertension active condition count
            COUNT(DISTINCT CASE WHEN cond.code IN (
                '38341003','59621000','1201005'
            ) AND cond.stop_date IS NULL THEN p.id END)          AS hypertension_n,

            -- Severely elevated BP proxy: hypertensive crisis / urgency codes
            COUNT(DISTINCT CASE WHEN cond.code IN (
                '38341003','59621000'
            ) AND cond.stop_date IS NULL
              AND (
                    e.reason_description ILIKE '%hypertensive crisis%'
                 OR e.reason_description ILIKE '%severe hypertension%'
                 OR e.reason_description ILIKE '%elevated blood pressure%'
                 OR e.description        ILIKE '%hypertensive%'
              ) THEN p.id END)                                   AS severe_htn_proxy_n,

            -- Intervention documentation proxy: anti-hypertensive medication prescribed
            COUNT(DISTINCT CASE WHEN EXISTS (
                SELECT 1 FROM patients_medication m
                WHERE m.patient_id = p.id
                AND (
                    m.description ILIKE '%lisinopril%'
                 OR m.description ILIKE '%amlodipine%'
                 OR m.description ILIKE '%metoprolol%'
                 OR m.description ILIKE '%losartan%'
                 OR m.description ILIKE '%hydrochlorothiazide%'
                 OR m.description ILIKE '%atenolol%'
                 OR m.description ILIKE '%valsartan%'
                 OR m.description ILIKE '%carvedilol%'
                )
            ) THEN p.id END)                                     AS antihtn_rx_n,

            -- Cardiovascular co-morbidity (diabetes overlay)
            COUNT(DISTINCT CASE WHEN EXISTS (
                SELECT 1 FROM patients_condition c2
                WHERE c2.patient_id = p.id
                AND c2.code IN ('44054006','73211009','359642000')
                AND c2.stop_date IS NULL
            ) THEN p.id END)                                     AS diabetes_comorbidity_n,

            -- SDoH overlays for community outreach prioritization
            ROUND(AVG(rs.sdoh_score)::numeric,      2)           AS avg_sdoh_score,
            ROUND(AVG(rs.sdoh_poverty)::numeric,    4)           AS avg_poverty_rate,
            ROUND(AVG(rs.sdoh_uninsured)::numeric,  4)           AS avg_uninsured_rate,
            ROUND(AVG(rs.sdoh_no_vehicle)::numeric, 4)           AS avg_no_vehicle_rate,

            -- Financial
            ROUND(SUM(e.total_claim_cost)::numeric, 2)           AS total_claim_cost,
            ROUND(AVG(e.total_claim_cost)::numeric, 2)           AS avg_claim_cost

        FROM patients_syntheticpatient p
        JOIN patients_encounter e       ON e.patient_id   = p.id
        LEFT JOIN patients_condition cond ON cond.patient_id = p.id
          AND cond.code IN ('38341003','59621000','1201005')
        LEFT JOIN providers_facility f  ON f.id  = e.facility_id
        LEFT JOIN patients_payer    py  ON py.id = e.payer_id
        LEFT JOIN geography_county  gc  ON gc.id = p.county_id
        LEFT JOIN patients_patientriskscore rs ON rs.patient_id = p.id
        GROUP BY f.name, f.facility_type, py.name, py.ownership,
                 gc.name, p.city, p.gender, p.race, age_decade, e.encounter_class
        WITH DATA
        """,
    ),

    # ── 3. Outpatient Pharmacy / 340B Access ─────────────────────────────────
    #
    #  Supports:
    #   • Uninsured / underinsured patient Rx volume baseline
    #   • Naloxone dispensing proxy (low-cost OTC program target)
    #   • MAT medication access (buprenorphine, methadone, naltrexone)
    #   • 340B eligibility proxy (government payer + encounter class)
    #   • Readmission signal for bedside delivery impact measurement
    #   • Patient assistance program enrollment target (income proxy = poverty rate)
    (
        "mv_ip_pharmacy_access",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_ip_pharmacy_access AS
        SELECT
            COALESCE(py.name, 'No Payer')                        AS payer_name,
            COALESCE(py.ownership, 'UNKNOWN')                    AS payer_ownership,
            gc.name                                              AS county,
            p.city,
            p.gender,
            p.race,
            (DATE_PART('year', NOW()) - DATE_PART('year', p.birth_date))::int / 10 * 10
                                                                 AS age_decade,

            COUNT(DISTINCT p.id)                                 AS patient_count,

            -- Uninsured / underinsured flags (340B patient assistance eligibility)
            COUNT(DISTINCT CASE WHEN py.name ILIKE '%no insurance%'
                                  OR py.name ILIKE '%uninsured%'
                                  OR py.name IS NULL
                           THEN p.id END)                        AS uninsured_patient_n,

            COUNT(DISTINCT CASE WHEN py.ownership = 'GOVERNMENT'
                           THEN p.id END)                        AS government_insured_n,

            -- Total prescription counts
            COUNT(m.id)                                          AS total_prescriptions,
            COUNT(DISTINCT CASE WHEN py.name ILIKE '%no insurance%'
                                  OR py.name IS NULL
                           THEN m.id END)                        AS uninsured_rx_count,

            -- Naloxone dispensing proxy
            COUNT(DISTINCT CASE WHEN m.description ILIKE '%naloxone%'
                           THEN m.id END)                        AS naloxone_rx_count,
            COUNT(DISTINCT CASE WHEN m.description ILIKE '%naloxone%'
                           THEN p.id END)                        AS naloxone_patient_n,

            -- MAT medications (opioid use disorder treatment)
            COUNT(DISTINCT CASE WHEN (
                m.description ILIKE '%buprenorphine%'
                OR m.description ILIKE '%methadone%'
                OR m.description ILIKE '%naltrexone%'
            ) THEN m.id END)                                     AS mat_rx_count,
            COUNT(DISTINCT CASE WHEN (
                m.description ILIKE '%buprenorphine%'
                OR m.description ILIKE '%methadone%'
                OR m.description ILIKE '%naltrexone%'
            ) THEN p.id END)                                     AS mat_patient_n,

            -- Opioid condition patients WITHOUT MAT (unmet need)
            COUNT(DISTINCT CASE WHEN rs.opioid_condition_flag = TRUE
              AND NOT EXISTS (
                SELECT 1 FROM patients_medication m2
                WHERE m2.patient_id = p.id
                AND (
                    m2.description ILIKE '%buprenorphine%'
                 OR m2.description ILIKE '%methadone%'
                 OR m2.description ILIKE '%naltrexone%'
                )
              ) THEN p.id END)                                   AS opioid_no_mat_n,

            -- Smoking cessation medications
            COUNT(DISTINCT CASE WHEN (
                m.description ILIKE '%varenicline%'
                OR m.description ILIKE '%bupropion%'
                OR m.description ILIKE '%nicotine%'
            ) THEN m.id END)                                     AS cessation_rx_count,

            -- Insulin prescriptions (diabetes management)
            COUNT(DISTINCT CASE WHEN m.description ILIKE '%insulin%'
                           THEN m.id END)                        AS insulin_rx_count,

            -- 340B-eligible encounter proxy:
            -- government payer + outpatient + high-SDoH (poverty or uninsured)
            COUNT(DISTINCT CASE WHEN py.ownership = 'GOVERNMENT'
              AND e.encounter_class IN ('outpatient','ambulatory','wellness')
              AND rs.sdoh_poverty >= 0.10
                           THEN e.id END)                        AS eligible_340b_encounter_n,

            -- Readmission signal: same condition within 30 days
            COUNT(DISTINCT CASE WHEN EXISTS (
                SELECT 1 FROM patients_encounter e2
                WHERE e2.patient_id = p.id
                  AND e2.id <> e.id
                  AND e2.start_time BETWEEN e.stop_time
                                        AND e.stop_time + INTERVAL '30 days'
                  AND e2.reason_code = e.reason_code
            ) THEN e.id END)                                     AS readmission_proxy_n,

            -- Financial
            ROUND(SUM(m.total_cost)::numeric,     2)             AS total_rx_cost,
            ROUND(SUM(m.payer_coverage)::numeric, 2)             AS total_rx_payer_coverage,
            ROUND(AVG(rs.sdoh_poverty)::numeric,  4)             AS avg_poverty_rate,
            ROUND(AVG(rs.sdoh_uninsured)::numeric,4)             AS avg_uninsured_rate

        FROM patients_syntheticpatient p
        LEFT JOIN patients_medication      m   ON m.patient_id   = p.id
        LEFT JOIN patients_payer           py  ON py.id          = m.payer_id
        LEFT JOIN patients_encounter       e   ON e.patient_id   = p.id
        LEFT JOIN geography_county         gc  ON gc.id          = p.county_id
        LEFT JOIN patients_patientriskscore rs ON rs.patient_id  = p.id
        GROUP BY py.name, py.ownership, gc.name, p.city, p.gender, p.race, age_decade
        WITH DATA
        """,
    ),

    # ── 4. Tobacco / Nicotine Prevention ─────────────────────────────────────
    #
    #  Supports:
    #   • Baseline smoking cohort by county (Grant, Blackford, Jay)
    #   • School / community outreach targeting (city + SDoH)
    #   • Cessation medication uptake year-over-year
    #   • Transport barrier flag for telehealth eligibility
    #   • Co-morbid COPD, depression signals for clinical cross-referral
    (
        "mv_ip_tobacco_cessation",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_ip_tobacco_cessation AS
        SELECT
            gc.name                                              AS county,
            p.city,
            p.gender,
            p.race,
            p.ethnicity,
            (DATE_PART('year', NOW()) - DATE_PART('year', p.birth_date))::int / 10 * 10
                                                                 AS age_decade,
            COALESCE(py_cur.name, 'No Payer')                   AS current_payer,
            COALESCE(py_cur.ownership, 'UNKNOWN')                AS payer_ownership,

            COUNT(DISTINCT p.id)                                 AS patient_count,

            -- Active smoker / nicotine dependent
            COUNT(DISTINCT CASE WHEN EXISTS (
                SELECT 1 FROM patients_condition c
                WHERE c.patient_id = p.id
                AND c.code IN ('449868002','428041000124106','56294008','191919003')
                AND c.stop_date IS NULL
            ) THEN p.id END)                                     AS active_smoker_n,

            -- COPD (smoking damage, cessation priority)
            COUNT(DISTINCT CASE WHEN EXISTS (
                SELECT 1 FROM patients_condition c
                WHERE c.patient_id = p.id
                AND c.code IN ('13645005','77176002')
                AND c.stop_date IS NULL
            ) THEN p.id END)                                     AS copd_n,

            -- Depression co-morbidity (dual-referral need)
            COUNT(DISTINCT CASE WHEN EXISTS (
                SELECT 1 FROM patients_condition c
                WHERE c.patient_id = p.id
                AND c.code IN ('370143000','35489007','310496002','191616006','197480006')
                AND c.stop_date IS NULL
            ) THEN p.id END)                                     AS depression_comorbidity_n,

            -- On cessation pharmacotherapy
            COUNT(DISTINCT CASE WHEN EXISTS (
                SELECT 1 FROM patients_medication m
                WHERE m.patient_id = p.id
                AND (
                    m.description ILIKE '%varenicline%'
                    OR m.description ILIKE '%chantix%'
                    OR m.description ILIKE '%bupropion%'
                    OR m.description ILIKE '%zyban%'
                    OR m.description ILIKE '%nicotine%'
                )
            ) THEN p.id END)                                     AS on_cessation_rx_n,

            -- Transportation barrier (telehealth eligibility / mobile unit targeting)
            COUNT(DISTINCT CASE WHEN rs.sdoh_no_vehicle >= 0.15
                           THEN p.id END)                        AS transport_barrier_n,

            -- High poverty (patient assistance eligibility)
            COUNT(DISTINCT CASE WHEN rs.sdoh_poverty >= 0.20
                           THEN p.id END)                        AS high_poverty_n,

            -- Uninsured (free-vaccine / 340B eligibility)
            COUNT(DISTINCT CASE WHEN py_cur.name ILIKE '%no insurance%'
                                  OR py_cur.name IS NULL
                           THEN p.id END)                        AS uninsured_n,

            -- SDoH aggregates
            ROUND(AVG(rs.sdoh_score)::numeric,      2)           AS avg_sdoh_score,
            ROUND(AVG(rs.sdoh_poverty)::numeric,    4)           AS avg_poverty_rate,
            ROUND(AVG(rs.sdoh_no_vehicle)::numeric, 4)           AS avg_no_vehicle_rate,
            ROUND(AVG(rs.sdoh_low_edu)::numeric,    4)           AS avg_low_edu_rate

        FROM patients_syntheticpatient p
        LEFT JOIN patients_patientriskscore rs ON rs.patient_id = p.id
        LEFT JOIN geography_county gc          ON gc.id         = p.county_id
        LEFT JOIN LATERAL (
            SELECT py2.name, py2.ownership
            FROM patients_payertransition pt2
            JOIN patients_payer py2 ON py2.id = pt2.payer_id
            WHERE pt2.patient_id = p.id
            ORDER BY pt2.start_date DESC
            LIMIT 1
        ) py_cur ON TRUE
        GROUP BY gc.name, p.city, p.gender, p.race, p.ethnicity, age_decade,
                 py_cur.name, py_cur.ownership
        WITH DATA
        """,
    ),

    # ── 5. Diabetes Chronic Disease Management ────────────────────────────────
    #
    #  Supports:
    #   • 5% increase/year in diabetic patients seen by diabetes educator (proxy)
    #   • A1c severity tiers: controlled / uncontrolled / high (proxy)
    #   • Insulin teaching need flag
    #   • Referral-to-completion proxy: condition + no educator encounter
    #   • Telehealth eligibility: transport barrier
    #   • Outpatient educator encounter tracking
    (
        "mv_ip_diabetes_management",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_ip_diabetes_management AS
        SELECT
            p.id                                                 AS patient_id,
            p.city,
            gc.name                                              AS county,
            bg.geoid                                             AS block_group_geoid,
            p.gender,
            p.race,
            p.ethnicity,
            DATE_PART('year', NOW()) - DATE_PART('year', p.birth_date)
                                                                 AS age,
            COALESCE(py_cur.name, 'No Payer')                   AS current_payer,
            COALESCE(py_cur.ownership, 'UNKNOWN')                AS payer_ownership,

            -- Diabetes type classification proxy
            CASE
                WHEN EXISTS (SELECT 1 FROM patients_condition c
                             WHERE c.patient_id = p.id
                             AND c.code = '44054006'      -- Type 2
                             AND c.stop_date IS NULL)
                THEN 'Type 2'
                WHEN EXISTS (SELECT 1 FROM patients_condition c
                             WHERE c.patient_id = p.id
                             AND c.code IN ('8801005','9859006')  -- Type 1
                             AND c.stop_date IS NULL)
                THEN 'Type 1'
                WHEN EXISTS (SELECT 1 FROM patients_condition c
                             WHERE c.patient_id = p.id
                             AND c.code IN ('15777000','359642000')  -- Prediabetes
                             AND c.stop_date IS NULL)
                THEN 'Prediabetes'
                ELSE 'Other'
            END                                                  AS diabetes_type,

            -- A1c severity proxy tier:
            -- High (>10 equiv): diabetes + obesity + depression (multi-morbidity)
            -- Uncontrolled (8–10 equiv): diabetes + obesity OR diabetes + HTN
            -- Controlled: diabetes only
            CASE
                WHEN EXISTS (SELECT 1 FROM patients_condition c WHERE c.patient_id = p.id
                             AND c.code IN ('44054006','73211009') AND c.stop_date IS NULL)
                  AND EXISTS (SELECT 1 FROM patients_condition c WHERE c.patient_id = p.id
                             AND c.code IN ('414916001','238136002') AND c.stop_date IS NULL)
                  AND EXISTS (SELECT 1 FROM patients_condition c WHERE c.patient_id = p.id
                             AND c.code IN ('370143000','35489007') AND c.stop_date IS NULL)
                THEN 'High (>10 proxy)'
                WHEN EXISTS (SELECT 1 FROM patients_condition c WHERE c.patient_id = p.id
                             AND c.code IN ('44054006','73211009') AND c.stop_date IS NULL)
                  AND (
                    EXISTS (SELECT 1 FROM patients_condition c WHERE c.patient_id = p.id
                            AND c.code IN ('414916001','238136002') AND c.stop_date IS NULL)
                    OR EXISTS (SELECT 1 FROM patients_condition c WHERE c.patient_id = p.id
                               AND c.code IN ('38341003','59621000') AND c.stop_date IS NULL)
                  )
                THEN 'Uncontrolled (8–10 proxy)'
                WHEN EXISTS (SELECT 1 FROM patients_condition c WHERE c.patient_id = p.id
                             AND c.code IN ('44054006','73211009','359642000',
                                            '8801005','9859006','15777000')
                             AND c.stop_date IS NULL)
                THEN 'Controlled (<8 proxy)'
                ELSE 'No Active Diabetes'
            END                                                  AS a1c_severity_tier,

            -- Insulin requirement flag
            EXISTS (
                SELECT 1 FROM patients_medication m
                WHERE m.patient_id = p.id
                AND m.description ILIKE '%insulin%'
            )                                                    AS on_insulin,

            -- Diabetes educator encounter proxy
            -- (encounters with reason mentioning diabetes education / educator)
            (SELECT COUNT(*) FROM patients_encounter e
             WHERE e.patient_id = p.id
             AND (
                e.reason_description ILIKE '%diabetes education%'
                OR e.reason_description ILIKE '%diabetic educator%'
                OR e.description     ILIKE '%diabetes self%'
                OR e.description     ILIKE '%A1c%'
             ))                                                  AS educator_encounter_count,

            -- Referral gap: has diabetes but zero educator encounters
            NOT EXISTS (
                SELECT 1 FROM patients_encounter e
                WHERE e.patient_id = p.id
                AND (
                    e.reason_description ILIKE '%diabetes education%'
                    OR e.description     ILIKE '%diabetes self%'
                )
            )                                                    AS referral_gap_flag,

            -- Telehealth eligibility: transportation barrier
            (rs.sdoh_no_vehicle >= 0.15)                         AS telehealth_eligible,

            -- Total encounters & cost
            enc_agg.total_encounters,
            enc_agg.total_claim_cost,
            enc_agg.total_payer_coverage,

            -- SDoH
            rs.sdoh_score,
            rs.sdoh_poverty,
            rs.sdoh_uninsured,
            rs.sdoh_no_vehicle,
            rs.sdoh_unemployed

        FROM patients_syntheticpatient p
        -- Only include patients with any diabetes condition (active or historical)
        WHERE EXISTS (
            SELECT 1 FROM patients_condition c
            WHERE c.patient_id = p.id
            AND c.code IN ('44054006','73211009','359642000','8801005','9859006','15777000')
        )
        LEFT JOIN patients_patientriskscore rs  ON rs.patient_id = p.id
        LEFT JOIN geography_county          gc  ON gc.id         = p.county_id
        LEFT JOIN geography_blockgroup      bg  ON bg.id         = p.block_group_id
        LEFT JOIN LATERAL (
            SELECT py2.name, py2.ownership
            FROM patients_payertransition pt2
            JOIN patients_payer py2 ON py2.id = pt2.payer_id
            WHERE pt2.patient_id = p.id
            ORDER BY pt2.start_date DESC
            LIMIT 1
        ) py_cur ON TRUE
        LEFT JOIN LATERAL (
            SELECT
                COUNT(*)                                         AS total_encounters,
                ROUND(SUM(e2.total_claim_cost)::numeric, 2)      AS total_claim_cost,
                ROUND(SUM(e2.payer_coverage)::numeric,   2)      AS total_payer_coverage
            FROM patients_encounter e2
            WHERE e2.patient_id = p.id
        ) enc_agg ON TRUE
        WITH DATA
        """,
    ),

    # ── 6. Maternal Child / Great Beginnings ──────────────────────────────────
    #
    #  Supports:
    #   • Obstetric patient cohort with hypertensive-pregnancy flag
    #   • Remote patient monitoring eligibility (hypertensive + pregnant)
    #   • Prenatal care access: encounter counts by county / city
    #   • SDoH barriers: transport, poverty, uninsured (care desert proxy)
    #   • Prenatal vitamin / education compliance proxy
    #   • Pediatric encounter linkage (continuing pediatric support)
    #   • Maternal mortality / birth outcome: premature delivery proxy
    (
        "mv_ip_maternal_child",
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_ip_maternal_child AS
        SELECT
            p.id                                                 AS patient_id,
            p.city,
            gc.name                                              AS county,
            bg.geoid                                             AS block_group_geoid,
            p.gender,
            p.race,
            p.ethnicity,
            DATE_PART('year', NOW()) - DATE_PART('year', p.birth_date)
                                                                 AS age,
            COALESCE(py_cur.name, 'No Payer')                   AS current_payer,
            COALESCE(py_cur.ownership, 'UNKNOWN')                AS payer_ownership,

            -- Pregnancy / obstetric condition flag
            EXISTS (
                SELECT 1 FROM patients_condition c
                WHERE c.patient_id = p.id
                AND c.code IN ('72892002','169563005','47200007','34842007')
            )                                                    AS has_obstetric_condition,

            -- Hypertensive pregnancy flag (RPM eligibility)
            EXISTS (
                SELECT 1 FROM patients_condition c
                WHERE c.patient_id = p.id
                AND c.code IN ('10752641000119102','398254007','48194001')
            )                                                    AS hypertensive_pregnancy,

            -- Hypertension (general) — Year 1 RPM 20% target
            EXISTS (
                SELECT 1 FROM patients_condition c
                WHERE c.patient_id = p.id
                AND c.code IN ('38341003','59621000','1201005')
                AND c.stop_date IS NULL
            )                                                    AS has_hypertension,

            -- Prenatal encounter count
            (SELECT COUNT(*) FROM patients_encounter e
             WHERE e.patient_id = p.id
             AND (
                e.reason_description ILIKE '%prenatal%'
                OR e.reason_description ILIKE '%obstetric%'
                OR e.reason_description ILIKE '%pregnancy%'
                OR e.description ILIKE '%prenatal%'
                OR e.description ILIKE '%antenatal%'
             ))                                                  AS prenatal_encounter_count,

            -- Prenatal care adequacy proxy: >= 8 prenatal encounters
            (SELECT COUNT(*) FROM patients_encounter e
             WHERE e.patient_id = p.id
             AND (
                e.reason_description ILIKE '%prenatal%'
                OR e.description ILIKE '%prenatal%'
             )) >= 8                                             AS adequate_prenatal_care,

            -- Obstetric encounter total (all OB-related)
            (SELECT COUNT(*) FROM patients_encounter e
             WHERE e.patient_id = p.id
             AND (
                e.encounter_class IN ('maternity','wellness')
                OR e.reason_description ILIKE '%obstetric%'
                OR e.reason_description ILIKE '%prenatal%'
                OR e.reason_description ILIKE '%delivery%'
                OR e.description ILIKE '%prenatal%'
             ))                                                  AS ob_encounter_count,

            -- Antihypertensive medication during pregnancy (pre-discharge BP med)
            EXISTS (
                SELECT 1 FROM patients_medication m
                WHERE m.patient_id = p.id
                AND (
                    m.description ILIKE '%labetalol%'
                    OR m.description ILIKE '%nifedipine%'
                    OR m.description ILIKE '%methyldopa%'
                    OR m.description ILIKE '%hydralazine%'
                )
            )                                                    AS on_antihtn_med,

            -- Prenatal vitamin proxy (supplement/vitamin encounter or med)
            EXISTS (
                SELECT 1 FROM patients_medication m
                WHERE m.patient_id = p.id
                AND (
                    m.description ILIKE '%prenatal vitamin%'
                    OR m.description ILIKE '%folic acid%'
                    OR m.description ILIKE '%folate%'
                )
            )                                                    AS has_prenatal_vitamin,

            -- Pediatric linkage: patient has a dependent / pediatric encounter
            -- (proxy: patient age > 18 and has a same-address encounter for child age)
            (SELECT COUNT(*) FROM patients_encounter e
             WHERE e.patient_id = p.id
             AND e.encounter_class IN ('wellness','ambulatory')
             AND e.description ILIKE '%child%'
            )                                                    AS pediatric_encounter_count,

            -- Transport barrier (care desert / telehealth / RPM need)
            (rs.sdoh_no_vehicle >= 0.15)                         AS transport_barrier,

            -- Financial / insurance
            (py_cur.name ILIKE '%no insurance%'
             OR py_cur.name IS NULL)                             AS is_uninsured,

            -- Premature delivery proxy: delivery encounter before 37 weeks
            -- (encoded as reason mentioning preterm/premature)
            EXISTS (
                SELECT 1 FROM patients_encounter e
                WHERE e.patient_id = p.id
                AND (
                    e.reason_description ILIKE '%preterm%'
                    OR e.reason_description ILIKE '%premature%'
                    OR e.description ILIKE '%preterm%'
                )
            )                                                    AS preterm_delivery_proxy,

            -- SDoH
            rs.sdoh_score,
            rs.sdoh_poverty,
            rs.sdoh_uninsured,
            rs.sdoh_no_vehicle,
            rs.sdoh_unemployed,

            -- Total encounter financial summary
            enc_agg.total_encounters,
            enc_agg.total_claim_cost,
            enc_agg.total_payer_coverage

        FROM patients_syntheticpatient p
        -- Only female patients (obstetric cohort)
        WHERE p.gender = 'F'
        LEFT JOIN patients_patientriskscore rs  ON rs.patient_id = p.id
        LEFT JOIN geography_county          gc  ON gc.id         = p.county_id
        LEFT JOIN geography_blockgroup      bg  ON bg.id         = p.block_group_id
        LEFT JOIN LATERAL (
            SELECT py2.name, py2.ownership
            FROM patients_payertransition pt2
            JOIN patients_payer py2 ON py2.id = pt2.payer_id
            WHERE pt2.patient_id = p.id
            ORDER BY pt2.start_date DESC
            LIMIT 1
        ) py_cur ON TRUE
        LEFT JOIN LATERAL (
            SELECT
                COUNT(*)                                         AS total_encounters,
                ROUND(SUM(e2.total_claim_cost)::numeric, 2)      AS total_claim_cost,
                ROUND(SUM(e2.payer_coverage)::numeric,   2)      AS total_payer_coverage
            FROM patients_encounter e2
            WHERE e2.patient_id = p.id
        ) enc_agg ON TRUE
        WITH DATA
        """,
    ),
]

# ---------------------------------------------------------------------------
# Unique indexes — one per view for REFRESH CONCURRENTLY support
# ---------------------------------------------------------------------------

UNIQUE_INDEXES: list[tuple[str, str, str]] = [
    ("mv_ip_bhd_idx",  "mv_ip_behavioral_health_diabetes",  "patient_id"),
    ("mv_ip_cvhtn_idx","mv_ip_cardiovascular_hypertension",
     "facility_name, payer_name, county, city, gender, race, age_decade, encounter_class"),
    ("mv_ip_pharm_idx","mv_ip_pharmacy_access",
     "payer_name, county, city, gender, race, age_decade"),
    ("mv_ip_tob_idx",  "mv_ip_tobacco_cessation",
     "county, city, gender, race, ethnicity, age_decade, current_payer"),
    ("mv_ip_dm_idx",   "mv_ip_diabetes_management",         "patient_id"),
    ("mv_ip_mc_idx",   "mv_ip_maternal_child",              "patient_id"),
]


class Command(BaseCommand):
    help = (
        "Create or refresh Implementation Plan 2026-2029 MATERIALIZED VIEWs in PostGIS."
    )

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

        self.stdout.write(
            self.style.SUCCESS("Implementation Plan materialized views ready.")
        )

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
