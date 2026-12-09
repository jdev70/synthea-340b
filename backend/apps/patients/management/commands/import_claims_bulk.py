"""
import_claims_bulk  — high-throughput claims loader
====================================================
Loads claims.csv and claims_transactions.csv into PostgreSQL using the
native COPY protocol instead of row-by-row Python iteration.

Strategy
--------
1. PostgreSQL COPY → temporary staging table  (no FK constraints, raw CSV types)
2. INSERT … SELECT  joining staging table against already-imported
   patients_syntheticpatient and patients_payer rows to resolve integer FKs
3. Drop the staging table

This approach is orders of magnitude faster than the Python bulk_create loop
for the large tables produced by a full-population (66k patient) cohort.

Prerequisites
-------------
- import_synthea_output (with or without --skip-claims) must have already run
  so that patients_syntheticpatient, patients_payer, and patients_encounter
  rows (and their synthea_id values) are present in the database.

Usage
-----
    python manage.py import_claims_bulk
    python manage.py import_claims_bulk --skip-transactions
    python manage.py import_claims_bulk --claims-csv /custom/path/claims.csv
"""

import os

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = (
        "Bulk-load claims.csv and claims_transactions.csv via PostgreSQL COPY + "
        "INSERT…SELECT.  Much faster than the Python importer for large cohorts. "
        "Requires patients, payers, and encounters to already be imported."
    )

    def add_arguments(self, parser):
        default_csv_dir = os.path.join(
            settings.BASE_DIR, "..", "synthea", "output", "grant_county", "csv"
        )
        parser.add_argument(
            "--csv-dir",
            default=default_csv_dir,
            help="Directory containing Synthea CSV output files (default: synthea/output/grant_county/csv)",
        )
        parser.add_argument(
            "--skip-transactions",
            action="store_true",
            default=False,
            help="Load claims.csv only; skip claims_transactions.csv.",
        )
        parser.add_argument(
            "--clear",
            action="store_true",
            default=False,
            help="Truncate existing claims and claim_transactions before loading.",
        )

    # ── entry point ───────────────────────────────────────────────────────────

    def handle(self, *args, **options):
        csv_dir          = os.path.abspath(options["csv_dir"])
        skip_transactions = options["skip_transactions"]
        do_clear         = options["clear"]

        claims_csv = os.path.join(csv_dir, "claims.csv")
        ctxn_csv   = os.path.join(csv_dir, "claims_transactions.csv")

        if not os.path.exists(claims_csv):
            self.stdout.write(self.style.ERROR(f"claims.csv not found at {claims_csv}"))
            return

        if do_clear:
            self.stdout.write(self.style.WARNING("Clearing existing claims and claim transactions..."))
            with connection.cursor() as cur:
                cur.execute("TRUNCATE TABLE patients_claimtransaction, patients_claim RESTART IDENTITY CASCADE;")
            self.stdout.write(self.style.SUCCESS("  Tables cleared."))

        # ── Step 1: Claims ────────────────────────────────────────────────────
        self.stdout.write(self.style.SUCCESS("Loading claims.csv via COPY..."))
        n_claims = self._load_claims(claims_csv)
        self.stdout.write(self.style.SUCCESS(f"  {n_claims} claims inserted."))

        # ── Step 2: Claim Transactions ────────────────────────────────────────
        if skip_transactions:
            self.stdout.write(self.style.WARNING("Skipping claims_transactions.csv (--skip-transactions)."))
        elif not os.path.exists(ctxn_csv):
            self.stdout.write(self.style.WARNING(f"claims_transactions.csv not found at {ctxn_csv} — skipping."))
        else:
            self.stdout.write(self.style.SUCCESS("Loading claims_transactions.csv via COPY..."))
            n_txn = self._load_claim_transactions(ctxn_csv)
            self.stdout.write(self.style.SUCCESS(f"  {n_txn} claim transactions inserted."))

        self.stdout.write(self.style.SUCCESS("import_claims_bulk finished."))

    # ── claims ────────────────────────────────────────────────────────────────

    def _load_claims(self, csv_path: str) -> int:
        """
        Stage claims.csv into a temp table, then INSERT…SELECT joining against
        patients_syntheticpatient and patients_payer to resolve integer FKs.
        Returns the number of rows inserted.
        """
        sql_create_stage = """
            CREATE TEMP TABLE _claims_stage (
                id                           TEXT,
                patientid                    TEXT,
                providerid                   TEXT,
                primarypatientinsuranceid    TEXT,
                secondarypatientinsuranceid  TEXT,
                departmentid                 TEXT,
                patientdepartmentid          TEXT,
                diagnosis1                   TEXT,
                diagnosis2                   TEXT,
                diagnosis3                   TEXT,
                diagnosis4                   TEXT,
                diagnosis5                   TEXT,
                diagnosis6                   TEXT,
                diagnosis7                   TEXT,
                diagnosis8                   TEXT,
                referringproviderid          TEXT,
                appointmentid                TEXT,
                currentillnessdate           TEXT,
                servicedate                  TEXT,
                supervisingproviderid        TEXT,
                status1                      TEXT,
                status2                      TEXT,
                statusp                      TEXT,
                outstanding1                 TEXT,
                outstanding2                 TEXT,
                outstandingp                 TEXT,
                lastbilleddate1              TEXT,
                lastbilleddate2              TEXT,
                lastbilleddatep              TEXT,
                healthcareclaimtypeid1       TEXT,
                healthcareclaimtypeid2       TEXT
            );
        """

        sql_copy = "COPY _claims_stage FROM STDIN CSV HEADER;"

        sql_insert = """
            INSERT INTO patients_claim (
                synthea_id,
                patient_id,
                primary_insurance_id,
                secondary_insurance_id,
                current_illness_date,
                service_date,
                status_primary,
                status_secondary,
                status_p,
                outstanding_primary,
                outstanding_secondary,
                outstanding_p,
                diagnosis1, diagnosis2, diagnosis3, diagnosis4,
                diagnosis5, diagnosis6, diagnosis7, diagnosis8
            )
            SELECT
                s.id,
                p.id,
                pp.id,
                sp.id,
                NULLIF(s.currentillnessdate, '')::timestamptz,
                NULLIF(s.servicedate,        '')::timestamptz,
                COALESCE(s.status1, ''),
                COALESCE(s.status2, ''),
                COALESCE(s.statusp, ''),
                NULLIF(s.outstanding1,  '')::numeric,
                NULLIF(s.outstanding2,  '')::numeric,
                NULLIF(s.outstandingp,  '')::numeric,
                COALESCE(s.diagnosis1, ''), COALESCE(s.diagnosis2, ''),
                COALESCE(s.diagnosis3, ''), COALESCE(s.diagnosis4, ''),
                COALESCE(s.diagnosis5, ''), COALESCE(s.diagnosis6, ''),
                COALESCE(s.diagnosis7, ''), COALESCE(s.diagnosis8, '')
            FROM _claims_stage s
            JOIN  patients_syntheticpatient p  ON p.synthea_id = s.patientid
            LEFT JOIN patients_payer         pp ON pp.synthea_id = s.primarypatientinsuranceid
            LEFT JOIN patients_payer         sp ON sp.synthea_id = s.secondarypatientinsuranceid
            ON CONFLICT (synthea_id) DO NOTHING;
        """

        with connection.cursor() as cur:
            cur.execute("DROP TABLE IF EXISTS _claims_stage;")
            cur.execute(sql_create_stage)
            with open(csv_path, "r", encoding="utf-8") as f:
                cur.copy_expert(sql_copy, f)
            cur.execute(sql_insert)
            n = cur.rowcount
            cur.execute("DROP TABLE IF EXISTS _claims_stage;")
            return n

    # ── claim transactions ────────────────────────────────────────────────────

    def _load_claim_transactions(self, csv_path: str) -> int:
        """
        Stage claims_transactions.csv into a temp table, then INSERT…SELECT
        joining against patients_claim and patients_syntheticpatient.
        Returns the number of rows inserted.
        """
        sql_create_stage = """
            CREATE TEMP TABLE _ctxn_stage (
                id                   TEXT,
                claimid              TEXT,
                chargeid             TEXT,
                patientid            TEXT,
                type                 TEXT,
                amount               TEXT,
                method               TEXT,
                fromdate             TEXT,
                todate               TEXT,
                placeofservice       TEXT,
                procedurecode        TEXT,
                modifier1            TEXT,
                modifier2            TEXT,
                diagnosisref1        TEXT,
                diagnosisref2        TEXT,
                diagnosisref3        TEXT,
                diagnosisref4        TEXT,
                units                TEXT,
                departmentid         TEXT,
                notes                TEXT,
                unitamount           TEXT,
                transferoutid        TEXT,
                transfertype         TEXT,
                payments             TEXT,
                adjustments          TEXT,
                transfers            TEXT,
                outstanding          TEXT,
                appointmentid        TEXT,
                linenote             TEXT,
                patientinsuranceid   TEXT,
                feescheduleid        TEXT,
                providerid           TEXT,
                supervisingproviderid TEXT
            );
        """

        sql_copy = "COPY _ctxn_stage FROM STDIN CSV HEADER;"

        sql_insert = """
            INSERT INTO patients_claimtransaction (
                synthea_id,
                claim_id,
                patient_id,
                charge_id,
                transaction_type,
                amount,
                method,
                from_date,
                to_date,
                procedure_code,
                units,
                unit_amount,
                notes,
                payments,
                adjustments,
                transfers,
                outstanding,
                patient_insurance_id
            )
            SELECT
                s.id,
                c.id,
                p.id,
                NULLIF(s.chargeid,   '')::int,
                COALESCE(NULLIF(s.type, ''), 'CHARGE'),
                NULLIF(s.amount,     '')::numeric,
                COALESCE(s.method,        ''),
                NULLIF(s.fromdate,        '')::timestamptz,
                NULLIF(s.todate,          '')::timestamptz,
                COALESCE(s.procedurecode, ''),
                NULLIF(s.units,           '')::int,
                NULLIF(s.unitamount,      '')::numeric,
                COALESCE(s.notes,         ''),
                NULLIF(s.payments,   '')::numeric,
                NULLIF(s.adjustments,'')::numeric,
                NULLIF(s.transfers,  '')::numeric,
                NULLIF(s.outstanding,'')::numeric,
                py.id
            FROM _ctxn_stage s
            JOIN  patients_claim            c  ON c.synthea_id = s.claimid
            JOIN  patients_syntheticpatient p  ON p.synthea_id = s.patientid
            LEFT JOIN patients_payer        py ON py.synthea_id = s.patientinsuranceid
            ON CONFLICT (synthea_id) DO NOTHING;
        """

        with connection.cursor() as cur:
            cur.execute("DROP TABLE IF EXISTS _ctxn_stage;")
            cur.execute(sql_create_stage)
            with open(csv_path, "r", encoding="utf-8") as f:
                cur.copy_expert(sql_copy, f)
            cur.execute(sql_insert)
            n = cur.rowcount
            cur.execute("DROP TABLE IF EXISTS _ctxn_stage;")
            return n
