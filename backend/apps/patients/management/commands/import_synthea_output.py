"""
import_synthea_output  — Layer 6 importer
=========================================
Reads Synthea CSV output and populates the Django/PostGIS database.

Import order (respects FK dependencies):
  1. Payers            (payers.csv)
  2. Patients          (patients.csv)   — spatial join + address assignment
  3. PayerTransitions  (payer_transitions.csv)
  4. Encounters        (encounters.csv) — includes cost & payer FK
  5. Conditions        (conditions.csv)
  6. Medications       (medications.csv) — includes cost & payer FK
  7. Claims            (claims.csv)
  8. ClaimTransactions (claims_transactions.csv)

Date filtering (--since YYYY-MM-DD)
------------------------------------
Synthea generates full lifetime histories. For operational analytics only
recent data is relevant. When --since is supplied:

  Encounters  — skipped if START < since date.
                The encounter_map will only contain encounters within the
                window, so conditions/medications linked to older encounters
                will have encounter_id = NULL (acceptable — the FK is nullable).

  Conditions  — skipped if START < since date AND STOP is not blank
                (i.e. the condition has resolved). Active conditions (STOP
                blank) are always imported regardless of onset date, because
                a patient's current diabetes diagnosis is clinically relevant
                even if it started in 2005.

  Medications — same logic as conditions: skipped if START < since date AND
                STOP is not blank. Active prescriptions always imported.

  Patients / Payers / PayerTransitions / Claims — not filtered; these are
  either reference data (payers) or patient-level records where the full
  history is needed (transitions, claims).
"""

import csv
import os
import random
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.geos import Point
from django.core.management.base import BaseCommand
from django.db.models import Count

from apps.geography.models import AddressPoint, BlockGroup, County, Place, Tract, ZCTA
from apps.patients.models import (
    Claim,
    ClaimTransaction,
    Condition,
    Encounter,
    Medication,
    Payer,
    PayerTransition,
    SyntheticPatient,
)
from apps.providers.models import Facility, Provider

# ── helpers ───────────────────────────────────────────────────────────────────


def _dec(value: str):
    """Parse a CSV string to Decimal, returning None for blank/invalid."""
    if not value or not value.strip():
        return None
    try:
        return Decimal(value.strip())
    except InvalidOperation:
        return None


def _dt(value: str):
    """Parse an ISO-8601 datetime string, returning None for blank/invalid."""
    if not value or not value.strip():
        return None
    v = value.strip().rstrip("Z")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            continue
    return None


def _date(value: str):
    """Parse a date string (YYYY-MM-DD or ISO prefix), returning None for blank."""
    if not value or not value.strip():
        return None
    v = value.strip()[:10]
    try:
        return datetime.strptime(v, "%Y-%m-%d").date()
    except ValueError:
        return None


def _csv_path(output_dir: str, filename: str) -> str:
    return os.path.join(output_dir, filename)


# ── main command ──────────────────────────────────────────────────────────────


class Command(BaseCommand):
    help = (
        "Import Synthea CSV outputs into Django/PostGIS "
        "(patients, encounters, conditions, medications, payers, claims, claim transactions). "
        "Use --skip-claims to omit claims/claim_transactions and load them later "
        "via import_claims_bulk for large cohorts."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--skip-claims",
            action="store_true",
            default=False,
            help=(
                "Skip claims.csv and claims_transactions.csv. "
                "Use import_claims_bulk afterwards for bulk PostgreSQL loading."
            ),
        )
        parser.add_argument(
            "--since",
            default=None,
            metavar="YYYY-MM-DD",
            help=(
                "Only import encounters, conditions, and medications on or after "
                "this date. Active conditions/medications (no STOP date) are "
                "always imported regardless of onset date. "
                "Example: --since 2021-01-01"
            ),
        )

    def handle(self, *args, **options):
        skip_claims = options["skip_claims"]

        # Parse --since into a date object once; None means no filter.
        since_date = None
        if options["since"]:
            try:
                since_date = datetime.strptime(options["since"].strip(), "%Y-%m-%d").date()
            except ValueError:
                self.stdout.write(self.style.ERROR(
                    f"Invalid --since value '{options['since']}'. "
                    "Expected format: YYYY-MM-DD"
                ))
                return
            self.stdout.write(self.style.WARNING(
                f"Date filter active — importing encounters/conditions/medications "
                f"on or after {since_date}. Active records always included."
            ))
        output_dir = os.path.join(
            settings.BASE_DIR, "..", "synthea", "output", "grant_county", "csv"
        )

        patients_csv     = _csv_path(output_dir, "patients.csv")
        encounters_csv   = _csv_path(output_dir, "encounters.csv")
        conditions_csv   = _csv_path(output_dir, "conditions.csv")
        medications_csv  = _csv_path(output_dir, "medications.csv")
        payers_csv       = _csv_path(output_dir, "payers.csv")
        pt_csv           = _csv_path(output_dir, "payer_transitions.csv")
        claims_csv       = _csv_path(output_dir, "claims.csv")
        ctxn_csv         = _csv_path(output_dir, "claims_transactions.csv")

        if not os.path.exists(patients_csv):
            self.stdout.write(self.style.ERROR(f"Synthea output not found at {patients_csv}"))
            return

        # ── 1. Payers ─────────────────────────────────────────────────────────
        payer_id_map: dict[str, int] = {}   # synthea_id -> Django PK
        if os.path.exists(payers_csv):
            self.stdout.write(self.style.SUCCESS("Importing Payers..."))
            payer_id_map = self._import_payers(payers_csv)
            self.stdout.write(self.style.SUCCESS(f"  {len(payer_id_map)} payers ready."))
        else:
            self.stdout.write(self.style.WARNING("payers.csv not found — skipping payer import."))

        # ── 2. Patients ───────────────────────────────────────────────────────
        assigner = AddressAssigner(self.stdout)
        self.stdout.write(self.style.SUCCESS("Importing Patients..."))
        patients_imported = self._import_patients(patients_csv, assigner)
        self.stdout.write(self.style.SUCCESS(f"  {patients_imported} patients imported/updated."))

        # Shared lookup maps (used by everything below)
        patient_map: dict[str, int] = dict(
            SyntheticPatient.objects.values_list("synthea_id", "id")
        )

        # ── 3. Payer Transitions ──────────────────────────────────────────────
        if os.path.exists(pt_csv):
            self.stdout.write(self.style.SUCCESS("Importing Payer Transitions..."))
            n = self._import_payer_transitions(pt_csv, patient_map, payer_id_map)
            self.stdout.write(self.style.SUCCESS(f"  {n} payer transitions imported."))

        # ── 4. Encounters ─────────────────────────────────────────────────────
        encounter_map: dict[str, int] = {}
        if os.path.exists(encounters_csv):
            self.stdout.write(self.style.SUCCESS("Importing Encounters..."))
            encounter_map = self._import_encounters(encounters_csv, patient_map, payer_id_map, since_date)
            self.stdout.write(self.style.SUCCESS(f"  {len(encounter_map)} encounters imported/updated."))

        # ── 5. Conditions ─────────────────────────────────────────────────────
        if os.path.exists(conditions_csv):
            self.stdout.write(self.style.SUCCESS("Importing Conditions..."))
            n = self._import_conditions(conditions_csv, patient_map, encounter_map, since_date)
            self.stdout.write(self.style.SUCCESS(f"  {n} conditions imported."))

        # ── 6. Medications ────────────────────────────────────────────────────
        if os.path.exists(medications_csv):
            self.stdout.write(self.style.SUCCESS("Importing Medications..."))
            n = self._import_medications(medications_csv, patient_map, encounter_map, payer_id_map, since_date)
            self.stdout.write(self.style.SUCCESS(f"  {n} medications imported."))

        # ── 7. Claims ─────────────────────────────────────────────────────────
        claim_map: dict[str, int] = {}
        if skip_claims:
            self.stdout.write(self.style.WARNING(
                "Skipping claims and claim transactions (--skip-claims). "
                "Run import_claims_bulk when ready."
            ))
        else:
            if os.path.exists(claims_csv):
                self.stdout.write(self.style.SUCCESS("Importing Claims..."))
                claim_map = self._import_claims(claims_csv, patient_map, payer_id_map)
                self.stdout.write(self.style.SUCCESS(f"  {len(claim_map)} claims imported."))

            # ── 8. Claim Transactions ─────────────────────────────────────────
            if os.path.exists(ctxn_csv):
                self.stdout.write(self.style.SUCCESS("Importing Claim Transactions..."))
                n = self._import_claim_transactions(ctxn_csv, patient_map, claim_map, payer_id_map)
                self.stdout.write(self.style.SUCCESS(f"  {n} claim transactions imported."))

        self.stdout.write(self.style.SUCCESS("Finished importing Synthea simulation data!"))

    # ── per-entity import methods ─────────────────────────────────────────────

    def _import_payers(self, path: str) -> dict[str, int]:
        """Import payers.csv → Payer model.  Returns {synthea_id: django_pk}."""
        id_map: dict[str, int] = {}
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                payer, _ = Payer.objects.update_or_create(
                    synthea_id=row["Id"],
                    defaults={
                        "name":                row.get("NAME", ""),
                        "ownership":           row.get("OWNERSHIP", ""),
                        "address":             row.get("ADDRESS", ""),
                        "city":                row.get("CITY", ""),
                        "state":               row.get("STATE_HEADQUARTERED", ""),
                        "zip_code":            row.get("ZIP", ""),
                        "phone":               row.get("PHONE", ""),
                        "amount_covered":      _dec(row.get("AMOUNT_COVERED", "")),
                        "amount_uncovered":    _dec(row.get("AMOUNT_UNCOVERED", "")),
                        "revenue":             _dec(row.get("REVENUE", "")),
                        "covered_encounters":  int(row["COVERED_ENCOUNTERS"]) if row.get("COVERED_ENCOUNTERS") else None,
                        "uncovered_encounters":int(row["UNCOVERED_ENCOUNTERS"]) if row.get("UNCOVERED_ENCOUNTERS") else None,
                        "covered_medications": int(row["COVERED_MEDICATIONS"]) if row.get("COVERED_MEDICATIONS") else None,
                        "uncovered_medications":int(row["UNCOVERED_MEDICATIONS"]) if row.get("UNCOVERED_MEDICATIONS") else None,
                        "covered_procedures":  int(row["COVERED_PROCEDURES"]) if row.get("COVERED_PROCEDURES") else None,
                        "uncovered_procedures":int(row["UNCOVERED_PROCEDURES"]) if row.get("UNCOVERED_PROCEDURES") else None,
                        "covered_immunizations":int(row["COVERED_IMMUNIZATIONS"]) if row.get("COVERED_IMMUNIZATIONS") else None,
                        "unique_customers":    int(row["UNIQUE_CUSTOMERS"]) if row.get("UNIQUE_CUSTOMERS") else None,
                        "qols_avg":            float(row["QOLS_AVG"]) if row.get("QOLS_AVG") else None,
                        "member_months":       int(row["MEMBER_MONTHS"]) if row.get("MEMBER_MONTHS") else None,
                    },
                )
                id_map[row["Id"]] = payer.pk
        return id_map

    def _import_patients(self, path: str, assigner) -> int:
        """Import patients.csv → SyntheticPatient.  Returns count of new rows."""
        imported = 0
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                lat = float(row["LAT"]) if row.get("LAT") else 0.0
                lon = float(row["LON"]) if row.get("LON") else 0.0
                geom = Point(lon, lat, srid=4326)

                bg = BlockGroup.objects.filter(geom__contains=geom).first()
                if not bg:
                    bg = (
                        BlockGroup.objects
                        .annotate(distance=Distance("geom", geom))
                        .order_by("distance")
                        .first()
                    )

                county = bg.county if bg else None
                tract  = bg.tract  if bg else None
                zcta   = ZCTA.objects.filter(geom__contains=geom).first()

                addr = assigner.pick(geom)
                if addr:
                    address_str = f"{addr.number} {addr.street}"
                    city_str    = addr.city
                    zip_str     = addr.postcode
                    geom        = addr.geom
                else:
                    address_str = row.get("ADDRESS", "")
                    city_str    = row.get("CITY", "")
                    zip_str     = row.get("ZIP", "")

                _, created = SyntheticPatient.objects.update_or_create(
                    synthea_id=row["Id"],
                    defaults={
                        "first_name": row["FIRST"].rstrip("0123456789"),
                        "last_name":  row["LAST"].rstrip("0123456789"),
                        "birth_date": row["BIRTHDATE"],
                        "death_date": row["DEATHDATE"] if row.get("DEATHDATE") else None,
                        "gender":     row["GENDER"],
                        "race":       row["RACE"],
                        "ethnicity":  row["ETHNICITY"],
                        "address":    address_str,
                        "city":       city_str,
                        "state":      row.get("STATE", ""),
                        "zip_code":   zip_str,
                        "geom":       geom,
                        "county":     county,
                        "tract":      tract,
                        "block_group": bg,
                        "zcta":       zcta,
                    },
                )
                if created:
                    imported += 1
        return imported

    def _import_payer_transitions(
        self,
        path: str,
        patient_map: dict[str, int],
        payer_id_map: dict[str, int],
    ) -> int:
        """Import payer_transitions.csv → PayerTransition.  Returns row count."""
        # Delete existing rows; re-import is the simplest idempotency strategy
        # since payer_transitions have no unique CSV key.
        PayerTransition.objects.filter(patient_id__in=patient_map.values()).delete()

        batch: list[PayerTransition] = []
        count = 0
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                patient_id = patient_map.get(row["PATIENT"])
                if patient_id is None:
                    continue
                payer_pk   = payer_id_map.get(row.get("PAYER", ""))
                sec_pk     = payer_id_map.get(row.get("SECONDARY_PAYER", "")) or None

                batch.append(
                    PayerTransition(
                        patient_id=patient_id,
                        payer_id=payer_pk,
                        secondary_payer_id=sec_pk,
                        member_id=row.get("MEMBERID", ""),
                        start_date=_date(row.get("START_DATE", "")),
                        end_date=_date(row.get("END_DATE", "")),
                        plan_ownership=row.get("PLAN_OWNERSHIP", ""),
                        owner_name=row.get("OWNER_NAME", ""),
                    )
                )
                if len(batch) >= 2000:
                    PayerTransition.objects.bulk_create(batch)
                    count += len(batch)
                    batch = []

        if batch:
            PayerTransition.objects.bulk_create(batch)
            count += len(batch)
        return count

    def _import_encounters(
        self,
        path: str,
        patient_map: dict[str, int],
        payer_id_map: dict[str, int],
        since_date=None,
    ) -> dict[str, int]:
        """Import encounters.csv → Encounter.  Returns {synthea_id: django_pk}.

        If since_date is set, rows whose START is before that date are skipped.
        Skipped encounters will not appear in the returned map, so conditions and
        medications that reference them will be imported with encounter_id = NULL.
        """
        # Build facility / provider name maps
        org_csv = os.path.join(
            settings.BASE_DIR, "..", "synthea", "output", "grant_county", "csv", "organizations.csv"
        )
        org_map:  dict[str, int] = {}
        prov_map: dict[str, int] = {}

        if os.path.exists(org_csv):
            with open(org_csv, encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    fac = Facility.objects.filter(name=row["NAME"]).first()
                    if fac:
                        org_map[row["Id"]] = fac.pk

        prov_csv = os.path.join(
            settings.BASE_DIR, "..", "synthea", "output", "grant_county", "csv", "providers.csv"
        )
        if os.path.exists(prov_csv):
            with open(prov_csv, encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    prov = Provider.objects.filter(name=row["NAME"]).first()
                    if prov:
                        prov_map[row["Id"]] = prov.pk

        enc_map: dict[str, int] = {}
        skipped = 0
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                patient_id = patient_map.get(row["PATIENT"])
                if patient_id is None:
                    continue

                if since_date is not None:
                    start = _date(row.get("START", ""))
                    if start is not None and start < since_date:
                        skipped += 1
                        continue

                enc, _ = Encounter.objects.update_or_create(
                    synthea_id=row["Id"],
                    defaults={
                        "patient_id":        patient_id,
                        "start_time":        row["START"],
                        "stop_time":         row["STOP"] if row.get("STOP") else None,
                        "facility_id":       org_map.get(row.get("ORGANIZATION", "")),
                        "provider_id":       prov_map.get(row.get("PROVIDER", "")),
                        "payer_id":          payer_id_map.get(row.get("PAYER", "")),
                        "encounter_class":   row.get("ENCOUNTERCLASS", ""),
                        "code":              row.get("CODE", ""),
                        "description":       row.get("DESCRIPTION", ""),
                        "reason_code":       row.get("REASONCODE", ""),
                        "reason_description":row.get("REASONDESCRIPTION", ""),
                        "base_encounter_cost":_dec(row.get("BASE_ENCOUNTER_COST", "")),
                        "total_claim_cost":   _dec(row.get("TOTAL_CLAIM_COST", "")),
                        "payer_coverage":     _dec(row.get("PAYER_COVERAGE", "")),
                    },
                )
                enc_map[row["Id"]] = enc.pk
        if skipped:
            self.stdout.write(f"  ({skipped} encounters skipped — before {since_date})")
        return enc_map

    def _import_conditions(
        self,
        path: str,
        patient_map: dict[str, int],
        encounter_map: dict[str, int],
        since_date=None,
    ) -> int:
        """Import conditions.csv → Condition.  Returns row count.

        Filtering rules when since_date is set:
          - Active conditions (STOP blank) are ALWAYS imported — current health
            status is needed regardless of onset date.
          - Resolved conditions (STOP not blank) are skipped if START < since_date.
        """
        Condition.objects.filter(patient_id__in=patient_map.values()).delete()

        batch: list[Condition] = []
        count = 0
        skipped = 0
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                patient_id = patient_map.get(row["PATIENT"])
                if patient_id is None:
                    skipped += 1
                    continue

                if since_date is not None:
                    is_active = not row.get("STOP", "").strip()
                    if not is_active:
                        start = _date(row.get("START", ""))
                        if start is not None and start < since_date:
                            skipped += 1
                            continue

                batch.append(
                    Condition(
                        patient_id=patient_id,
                        encounter_id=encounter_map.get(row.get("ENCOUNTER", "")),
                        start_date=row["START"],
                        stop_date=row["STOP"] if row.get("STOP") else None,
                        code=row["CODE"],
                        description=row["DESCRIPTION"],
                    )
                )
                if len(batch) >= 2000:
                    Condition.objects.bulk_create(batch)
                    count += len(batch)
                    batch = []
        if batch:
            Condition.objects.bulk_create(batch)
            count += len(batch)
        if skipped:
            self.stdout.write(f"  ({skipped} conditions skipped — patient not found or before {since_date})")
        return count

    def _import_medications(
        self,
        path: str,
        patient_map: dict[str, int],
        encounter_map: dict[str, int],
        payer_id_map: dict[str, int],
        since_date=None,
    ) -> int:
        """Import medications.csv → Medication.  Returns row count.

        Filtering rules when since_date is set:
          - Active prescriptions (STOP blank) are ALWAYS imported.
          - Discontinued medications (STOP not blank) are skipped if START < since_date.
        """
        Medication.objects.filter(patient_id__in=patient_map.values()).delete()

        batch: list[Medication] = []
        count = 0
        skipped = 0
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                patient_id = patient_map.get(row["PATIENT"])
                if patient_id is None:
                    skipped += 1
                    continue

                if since_date is not None:
                    is_active = not row.get("STOP", "").strip()
                    if not is_active:
                        start = _date(row.get("START", ""))
                        if start is not None and start < since_date:
                            skipped += 1
                            continue

                batch.append(
                    Medication(
                        patient_id=patient_id,
                        encounter_id=encounter_map.get(row.get("ENCOUNTER", "")),
                        payer_id=payer_id_map.get(row.get("PAYER", "")),
                        start_time=row["START"],
                        stop_time=row["STOP"] if row.get("STOP") else None,
                        code=row["CODE"],
                        description=row["DESCRIPTION"],
                        reason_code=row.get("REASONCODE", ""),
                        reason_description=row.get("REASONDESCRIPTION", ""),
                        total_cost=_dec(row.get("TOTALCOST", "")),
                        payer_coverage=_dec(row.get("PAYER_COVERAGE", "")),
                    )
                )
                if len(batch) >= 2000:
                    Medication.objects.bulk_create(batch)
                    count += len(batch)
                    batch = []
        if batch:
            Medication.objects.bulk_create(batch)
            count += len(batch)
        if skipped:
            self.stdout.write(f"  ({skipped} medications skipped — patient not found or before {since_date})")
        return count

    def _import_claims(
        self,
        path: str,
        patient_map: dict[str, int],
        payer_id_map: dict[str, int],
    ) -> dict[str, int]:
        """Import claims.csv → Claim.  Returns {synthea_id: django_pk}."""
        # Full replace on re-import
        Claim.objects.filter(patient_id__in=patient_map.values()).delete()

        claim_map: dict[str, int] = {}
        batch: list[Claim] = []

        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                patient_id = patient_map.get(row.get("PATIENTID", ""))
                if patient_id is None:
                    continue

                obj = Claim(
                    synthea_id=row["Id"],
                    patient_id=patient_id,
                    primary_insurance_id=payer_id_map.get(row.get("PRIMARYPATIENTINSURANCEID", "")),
                    secondary_insurance_id=payer_id_map.get(row.get("SECONDARYPATIENTINSURANCEID", "")) or None,
                    current_illness_date=_dt(row.get("CURRENTILLNESSDATE", "")),
                    service_date=_dt(row.get("SERVICEDATE", "")),
                    status_primary=row.get("STATUS1", ""),
                    status_secondary=row.get("STATUS2", ""),
                    status_p=row.get("STATUSP", ""),
                    outstanding_primary=_dec(row.get("OUTSTANDING1", "")),
                    outstanding_secondary=_dec(row.get("OUTSTANDING2", "")),
                    outstanding_p=_dec(row.get("OUTSTANDINGP", "")),
                    diagnosis1=row.get("DIAGNOSIS1", ""),
                    diagnosis2=row.get("DIAGNOSIS2", ""),
                    diagnosis3=row.get("DIAGNOSIS3", ""),
                    diagnosis4=row.get("DIAGNOSIS4", ""),
                    diagnosis5=row.get("DIAGNOSIS5", ""),
                    diagnosis6=row.get("DIAGNOSIS6", ""),
                    diagnosis7=row.get("DIAGNOSIS7", ""),
                    diagnosis8=row.get("DIAGNOSIS8", ""),
                )
                batch.append(obj)
                if len(batch) >= 2000:
                    created = Claim.objects.bulk_create(batch)
                    for c in created:
                        claim_map[c.synthea_id] = c.pk
                    batch = []

        if batch:
            created = Claim.objects.bulk_create(batch)
            for c in created:
                claim_map[c.synthea_id] = c.pk

        return claim_map

    def _import_claim_transactions(
        self,
        path: str,
        patient_map: dict[str, int],
        claim_map: dict[str, int],
        payer_id_map: dict[str, int],
    ) -> int:
        """
        Import claims_transactions.csv → ClaimTransaction.
        Skips rows whose parent claim or patient is not found.
        Returns row count.
        """
        ClaimTransaction.objects.filter(patient_id__in=patient_map.values()).delete()

        batch: list[ClaimTransaction] = []
        count = 0
        skipped = 0

        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                patient_id = patient_map.get(row.get("PATIENTID", ""))
                claim_pk   = claim_map.get(row.get("CLAIMID", ""))
                if patient_id is None or claim_pk is None:
                    skipped += 1
                    continue

                batch.append(
                    ClaimTransaction(
                        synthea_id=row["ID"],
                        claim_id=claim_pk,
                        patient_id=patient_id,
                        charge_id=int(row["CHARGEID"]) if row.get("CHARGEID") else None,
                        transaction_type=row.get("TYPE", "CHARGE"),
                        amount=_dec(row.get("AMOUNT", "")),
                        method=row.get("METHOD", ""),
                        from_date=_dt(row.get("FROMDATE", "")),
                        to_date=_dt(row.get("TODATE", "")),
                        procedure_code=row.get("PROCEDURECODE", ""),
                        units=int(row["UNITS"]) if row.get("UNITS") else None,
                        unit_amount=_dec(row.get("UNITAMOUNT", "")),
                        notes=row.get("NOTES", ""),
                        payments=_dec(row.get("PAYMENTS", "")),
                        adjustments=_dec(row.get("ADJUSTMENTS", "")),
                        transfers=_dec(row.get("TRANSFERS", "")),
                        outstanding=_dec(row.get("OUTSTANDING", "")),
                        patient_insurance_id=payer_id_map.get(row.get("PATIENTINSURANCEID", "")) or None,
                    )
                )
                if len(batch) >= 2000:
                    ClaimTransaction.objects.bulk_create(batch)
                    count += len(batch)
                    batch = []

        if batch:
            ClaimTransaction.objects.bulk_create(batch)
            count += len(batch)
        if skipped:
            self.stdout.write(f"  ({skipped} claim transactions skipped — claim/patient not found)")
        return count


# ── AddressAssigner (unchanged from Phase 8) ─────────────────────────────────


class AddressAssigner:
    """
    Assigns a real AddressPoint to each patient using population-weighted random
    selection across the Place (city/town) polygons that intersect Grant County.

    Algorithm
    ---------
    1. On construction, load all Place polygons that intersect any target county.
    2. For each Place, count the AddressPoints it contains — this is the weight.
    3. Build a cumulative-weight list for O(log n) random selection.
    4. For each patient point:
       a. Try exact containment: find the Place polygon that contains the
          Synthea-generated coordinate.  Pick a random AddressPoint inside it.
       b. If the point is outside every Place boundary (rural / unincorporated),
          fall back to the population-weighted random place selection.
       c. If AddressPoint table is empty, return None (caller uses Synthea values).
    """

    def __init__(self, stdout=None):
        self._stdout  = stdout
        self._places:  list[Place] = []
        self._weights: list[float] = []
        self._city_ids: dict[str, list[int]] = {}
        self._ready = False
        self._load()

    def _log(self, msg):
        if self._stdout:
            self._stdout.write(msg)

    def _load(self):
        if AddressPoint.objects.count() == 0:
            self._log(
                "WARNING: AddressPoint table is empty. "
                "Patients will keep Synthea-generated addresses. "
                "Run: python manage.py load_address_points"
            )
            return

        places = list(Place.objects.all().order_by("name"))
        if not places:
            self._log("WARNING: No Place records found.")
            return

        city_counts = {
            row["city"]: row["n"]
            for row in (
                AddressPoint.objects
                .exclude(city="")
                .values("city")
                .annotate(n=Count("id"))
            )
        }

        cumulative = 0.0
        for place in places:
            count = city_counts.get(place.name, 0)
            if count == 0:
                continue
            cumulative += count
            self._places.append(place)
            self._weights.append(cumulative)

        if not self._places:
            self._log("WARNING: No Place polygons contain any AddressPoints.")
            return

        self._ready = True
        self._log(
            f"AddressAssigner ready: {len(self._places)} places, "
            f"{int(self._weights[-1]):,} address points total."
        )

    def pick(self, synthea_point: Point):
        if not self._ready:
            return None
        place = self._place_containing(synthea_point)
        if place is None:
            place = self._weighted_random_place()
        if place is None:
            return None
        return self._random_address_for_place(place)

    def _place_containing(self, point: Point):
        for place in self._places:
            if place.geom.contains(point):
                return place
        return None

    def _weighted_random_place(self):
        if not self._weights:
            return None
        r = random.uniform(0, self._weights[-1])
        lo, hi = 0, len(self._weights) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if self._weights[mid] < r:
                lo = mid + 1
            else:
                hi = mid
        return self._places[lo]

    def _random_address_for_place(self, place: Place):
        city_key = place.name
        if city_key not in self._city_ids:
            self._city_ids[city_key] = list(
                AddressPoint.objects.filter(city=city_key).values_list("id", flat=True)
            )
        ids = self._city_ids[city_key]
        if not ids:
            return None
        addr = AddressPoint.objects.get(pk=random.choice(ids))
        if not addr.city:
            addr.city = place.name
        return addr
