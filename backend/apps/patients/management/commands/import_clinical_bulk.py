"""
import_clinical_bulk  — high-throughput loader for ancillary Synthea CSVs
==========================================================================
Loads the following Synthea output files via PostgreSQL COPY + INSERT…SELECT:

    allergies.csv          → patients_allergy
    careplans.csv          → patients_careplan
    devices.csv            → patients_device
    immunizations.csv      → patients_immunization
    supplies.csv           → patients_supply
    imaging_studies.csv    → patients_imagingstudy
    observations.csv       → patients_observation  (largest: ~24 GB)

Prerequisites
-------------
  import_synthea_output must have already run so that patients_syntheticpatient
  and patients_encounter rows (and their synthea_id values) are present.

Usage
-----
    python manage.py import_clinical_bulk
    python manage.py import_clinical_bulk --skip observations
    python manage.py import_clinical_bulk --only allergies careplans
    python manage.py import_clinical_bulk --clear
    python manage.py import_clinical_bulk --csv-dir /custom/path
"""

import os

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection

# Maps short name → (csv_filename, db_table, clear_order)
# clear_order: lower number truncated first (respects no FKs between these tables)
DATASETS = {
    "allergies":      ("allergies.csv",       "patients_allergy"),
    "careplans":      ("careplans.csv",        "patients_careplan"),
    "devices":        ("devices.csv",          "patients_device"),
    "immunizations":  ("immunizations.csv",    "patients_immunization"),
    "supplies":       ("supplies.csv",         "patients_supply"),
    "imaging_studies":("imaging_studies.csv",  "patients_imagingstudy"),
    "observations":   ("observations.csv",     "patients_observation"),
}


class Command(BaseCommand):
    help = (
        "Bulk-load ancillary Synthea CSVs (allergies, careplans, devices, "
        "immunizations, supplies, imaging_studies, observations) via PostgreSQL "
        "COPY + INSERT…SELECT.  Requires patients and encounters to be imported first."
    )

    def add_arguments(self, parser):
        default_csv_dir = os.path.join(
            settings.BASE_DIR, "..", "synthea", "output", "grant_county", "csv"
        )
        parser.add_argument(
            "--csv-dir",
            default=default_csv_dir,
            help="Directory containing Synthea CSV output files.",
        )
        parser.add_argument(
            "--clear",
            action="store_true",
            default=False,
            help="Truncate target tables before loading.",
        )
        parser.add_argument(
            "--skip",
            nargs="+",
            metavar="NAME",
            default=[],
            help="Dataset name(s) to skip. Choices: " + ", ".join(DATASETS),
        )
        parser.add_argument(
            "--only",
            nargs="+",
            metavar="NAME",
            default=[],
            help="Load only these dataset(s). Choices: " + ", ".join(DATASETS),
        )

    def handle(self, *args, **options):
        csv_dir  = os.path.abspath(options["csv_dir"])
        do_clear = options["clear"]
        skip     = set(options["skip"])
        only     = set(options["only"])

        # Determine which datasets to run
        names = list(DATASETS.keys())
        if only:
            names = [n for n in names if n in only]
        names = [n for n in names if n not in skip]

        if do_clear:
            tables = [DATASETS[n][1] for n in names]
            self.stdout.write(self.style.WARNING(f"Clearing: {', '.join(tables)}"))
            with connection.cursor() as cur:
                cur.execute(f"TRUNCATE TABLE {', '.join(tables)} RESTART IDENTITY;")
            self.stdout.write(self.style.SUCCESS("  Tables cleared."))

        for name in names:
            csv_file, _ = DATASETS[name]
            path = os.path.join(csv_dir, csv_file)
            if not os.path.exists(path):
                self.stdout.write(self.style.WARNING(f"  {csv_file} not found — skipping."))
                continue
            self.stdout.write(self.style.SUCCESS(f"Loading {csv_file}..."))
            loader = getattr(self, f"_load_{name}")
            n = loader(path)
            self.stdout.write(self.style.SUCCESS(f"  {n:,} rows inserted."))

        self.stdout.write(self.style.SUCCESS("import_clinical_bulk finished."))

    # ── helpers ───────────────────────────────────────────────────────────────

    def _copy_insert(self, stage_ddl: str, stage_name: str, copy_sql: str,
                     csv_path: str, insert_sql: str) -> int:
        """Generic: create stage, COPY, INSERT…SELECT, drop stage, return rowcount."""
        with connection.cursor() as cur:
            cur.execute(f"DROP TABLE IF EXISTS {stage_name};")
            cur.execute(stage_ddl)
            with open(csv_path, "r", encoding="utf-8") as f:
                cur.copy_expert(copy_sql, f)
            cur.execute(insert_sql)
            n = cur.rowcount
            cur.execute(f"DROP TABLE IF EXISTS {stage_name};")
            return n

    # ── allergies ─────────────────────────────────────────────────────────────

    def _load_allergies(self, csv_path: str) -> int:
        stage_ddl = """
            CREATE TEMP TABLE _allergy_stage (
                start       TEXT, stop        TEXT,
                patient     TEXT, encounter   TEXT,
                code        TEXT, system      TEXT, description  TEXT,
                type        TEXT, category    TEXT,
                reaction1   TEXT, description1 TEXT, severity1   TEXT,
                reaction2   TEXT, description2 TEXT, severity2   TEXT
            );
        """
        insert_sql = """
            INSERT INTO patients_allergy (
                patient_id, encounter_id,
                start_date, stop_date,
                code, system, description,
                allergy_type, category,
                reaction1, description1, severity1,
                reaction2, description2, severity2
            )
            SELECT
                p.id, e.id,
                s.start::date,
                NULLIF(s.stop, '')::date,
                s.code,
                COALESCE(s.system, ''),
                COALESCE(s.description, ''),
                COALESCE(s.type, ''),
                COALESCE(s.category, ''),
                COALESCE(s.reaction1, ''),   COALESCE(s.description1, ''), COALESCE(s.severity1, ''),
                COALESCE(s.reaction2, ''),   COALESCE(s.description2, ''), COALESCE(s.severity2, '')
            FROM _allergy_stage s
            JOIN patients_syntheticpatient p ON p.synthea_id = s.patient
            LEFT JOIN patients_encounter   e ON e.synthea_id = s.encounter;
        """
        return self._copy_insert(
            stage_ddl, "_allergy_stage",
            "COPY _allergy_stage FROM STDIN CSV HEADER;",
            csv_path, insert_sql,
        )

    # ── careplans ─────────────────────────────────────────────────────────────

    def _load_careplans(self, csv_path: str) -> int:
        stage_ddl = """
            CREATE TEMP TABLE _careplan_stage (
                id TEXT, start TEXT, stop TEXT,
                patient TEXT, encounter TEXT,
                code TEXT, description TEXT,
                reasoncode TEXT, reasondescription TEXT
            );
        """
        insert_sql = """
            INSERT INTO patients_careplan (
                synthea_id, patient_id, encounter_id,
                start_date, stop_date,
                code, description, reason_code, reason_description
            )
            SELECT
                s.id, p.id, e.id,
                s.start::date,
                NULLIF(s.stop, '')::date,
                s.code,
                COALESCE(s.description, ''),
                COALESCE(s.reasoncode, ''),
                COALESCE(s.reasondescription, '')
            FROM _careplan_stage s
            JOIN patients_syntheticpatient p ON p.synthea_id = s.patient
            LEFT JOIN patients_encounter   e ON e.synthea_id = s.encounter
            ON CONFLICT (synthea_id) DO NOTHING;
        """
        return self._copy_insert(
            stage_ddl, "_careplan_stage",
            "COPY _careplan_stage FROM STDIN CSV HEADER;",
            csv_path, insert_sql,
        )

    # ── devices ───────────────────────────────────────────────────────────────

    def _load_devices(self, csv_path: str) -> int:
        stage_ddl = """
            CREATE TEMP TABLE _device_stage (
                start TEXT, stop TEXT,
                patient TEXT, encounter TEXT,
                code TEXT, description TEXT, udi TEXT
            );
        """
        insert_sql = """
            INSERT INTO patients_device (
                patient_id, encounter_id,
                start_time, stop_time,
                code, description, udi
            )
            SELECT
                p.id, e.id,
                s.start::timestamptz,
                NULLIF(s.stop, '')::timestamptz,
                s.code,
                COALESCE(s.description, ''),
                COALESCE(s.udi, '')
            FROM _device_stage s
            JOIN patients_syntheticpatient p ON p.synthea_id = s.patient
            LEFT JOIN patients_encounter   e ON e.synthea_id = s.encounter;
        """
        return self._copy_insert(
            stage_ddl, "_device_stage",
            "COPY _device_stage FROM STDIN CSV HEADER;",
            csv_path, insert_sql,
        )

    # ── immunizations ─────────────────────────────────────────────────────────

    def _load_immunizations(self, csv_path: str) -> int:
        stage_ddl = """
            CREATE TEMP TABLE _immunization_stage (
                date TEXT, patient TEXT, encounter TEXT,
                code TEXT, description TEXT, base_cost TEXT
            );
        """
        insert_sql = """
            INSERT INTO patients_immunization (
                patient_id, encounter_id,
                date, code, description, base_cost
            )
            SELECT
                p.id, e.id,
                s.date::timestamptz,
                s.code,
                COALESCE(s.description, ''),
                NULLIF(s.base_cost, '')::numeric
            FROM _immunization_stage s
            JOIN patients_syntheticpatient p ON p.synthea_id = s.patient
            LEFT JOIN patients_encounter   e ON e.synthea_id = s.encounter;
        """
        return self._copy_insert(
            stage_ddl, "_immunization_stage",
            "COPY _immunization_stage FROM STDIN CSV HEADER;",
            csv_path, insert_sql,
        )

    # ── supplies ──────────────────────────────────────────────────────────────

    def _load_supplies(self, csv_path: str) -> int:
        stage_ddl = """
            CREATE TEMP TABLE _supply_stage (
                date TEXT, patient TEXT, encounter TEXT,
                code TEXT, description TEXT, quantity TEXT
            );
        """
        insert_sql = """
            INSERT INTO patients_supply (
                patient_id, encounter_id,
                date, code, description, quantity
            )
            SELECT
                p.id, e.id,
                s.date::date,
                s.code,
                COALESCE(s.description, ''),
                NULLIF(s.quantity, '')::int
            FROM _supply_stage s
            JOIN patients_syntheticpatient p ON p.synthea_id = s.patient
            LEFT JOIN patients_encounter   e ON e.synthea_id = s.encounter;
        """
        return self._copy_insert(
            stage_ddl, "_supply_stage",
            "COPY _supply_stage FROM STDIN CSV HEADER;",
            csv_path, insert_sql,
        )

    # ── imaging_studies ───────────────────────────────────────────────────────

    def _load_imaging_studies(self, csv_path: str) -> int:
        stage_ddl = """
            CREATE TEMP TABLE _imaging_stage (
                id TEXT, date TEXT, patient TEXT, encounter TEXT,
                series_uid TEXT, bodysite_code TEXT, bodysite_description TEXT,
                modality_code TEXT, modality_description TEXT,
                instance_uid TEXT, sop_code TEXT, sop_description TEXT,
                procedure_code TEXT
            );
        """
        insert_sql = """
            INSERT INTO patients_imagingstudy (
                synthea_id, patient_id, encounter_id,
                date,
                series_uid, bodysite_code, bodysite_description,
                modality_code, modality_description,
                instance_uid, sop_code, sop_description, procedure_code
            )
            SELECT
                s.id, p.id, e.id,
                s.date::timestamptz,
                COALESCE(s.series_uid, ''),
                COALESCE(s.bodysite_code, ''),       COALESCE(s.bodysite_description, ''),
                COALESCE(s.modality_code, ''),       COALESCE(s.modality_description, ''),
                COALESCE(s.instance_uid, ''),
                COALESCE(s.sop_code, ''),            COALESCE(s.sop_description, ''),
                COALESCE(s.procedure_code, '')
            FROM _imaging_stage s
            JOIN patients_syntheticpatient p ON p.synthea_id = s.patient
            LEFT JOIN patients_encounter   e ON e.synthea_id = s.encounter
            ON CONFLICT (synthea_id) DO NOTHING;
        """
        return self._copy_insert(
            stage_ddl, "_imaging_stage",
            "COPY _imaging_stage FROM STDIN CSV HEADER;",
            csv_path, insert_sql,
        )

    # ── observations ──────────────────────────────────────────────────────────

    def _load_observations(self, csv_path: str) -> int:
        stage_ddl = """
            CREATE TEMP TABLE _observation_stage (
                date TEXT, patient TEXT, encounter TEXT,
                category TEXT, code TEXT, description TEXT,
                value TEXT, units TEXT, type TEXT
            );
        """
        insert_sql = """
            INSERT INTO patients_observation (
                patient_id, encounter_id,
                date, category, code, description,
                value, units, obs_type
            )
            SELECT
                p.id, e.id,
                s.date::timestamptz,
                COALESCE(s.category, ''),
                s.code,
                COALESCE(s.description, ''),
                COALESCE(s.value, ''),
                COALESCE(s.units, ''),
                COALESCE(s.type, '')
            FROM _observation_stage s
            JOIN patients_syntheticpatient p ON p.synthea_id = s.patient
            LEFT JOIN patients_encounter   e ON e.synthea_id = s.encounter;
        """
        return self._copy_insert(
            stage_ddl, "_observation_stage",
            "COPY _observation_stage FROM STDIN CSV HEADER;",
            csv_path, insert_sql,
        )
