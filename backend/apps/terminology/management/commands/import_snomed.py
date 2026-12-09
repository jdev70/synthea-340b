"""
import_snomed
=============
Fetch SNOMED CT preferred terms for every distinct condition / encounter code
that appears in the local SyntheticPatient dataset, using the NIH NLM UMLS
Metathesaurus REST API.

Why only the codes used locally?
  SNOMED CT has ~400,000 active concepts.  Importing the full release requires
  a licensed UMLS-format download (~3 GB) and is out of scope here.  Instead,
  we pull exactly the subset referenced by the 1,184-patient Synthea dataset so
  that the terminology layer is immediately useful for validation and display.

API used:
  https://uts-ws.nlm.nih.gov/rest/content/current/source/SNOMEDCT_US/{cui}/atoms
  Authentication: API key passed as ?apiKey=<NIH_API_KEY>

The API key is read from the NIH_API_KEY environment variable (set in .env).

Usage:
    python manage.py import_snomed
    python manage.py import_snomed --codes 73211009,44054006
    python manage.py import_snomed --clear
"""

import os
import time

import requests
from django.conf import settings
from django.core.management.base import BaseCommand

from apps.patients.models import Condition, Encounter
from apps.terminology.models import SnomedConcept


# NLM UMLS REST base URL
UMLS_BASE = "https://uts-ws.nlm.nih.gov/rest"
# Pause between API calls to stay within NLM rate limits (≤20 req/s)
RATE_PAUSE = 0.1


def _get_api_key():
    key = os.environ.get("NIH_API_KEY", "")
    if not key:
        raise EnvironmentError(
            "NIH_API_KEY is not set. Add it to your .env file:\n"
            "  NIH_API_KEY=your-api-key-here"
        )
    return key


def _fetch_snomed_concept(code: str, api_key: str) -> dict | None:
    """
    Call the UMLS /content/current/source/SNOMEDCT_US/{code} endpoint and
    return a dict with concept_id, fully_specified_name, preferred_term,
    semantic_tag, and active — or None on any error.
    """
    url = f"{UMLS_BASE}/content/current/source/SNOMEDCT_US/{code}"
    try:
        resp = requests.get(url, params={"apiKey": api_key}, timeout=15)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        data = resp.json().get("result", {})
    except Exception:
        return None

    # The preferred term is nested under 'atoms' if not directly present;
    # fall back gracefully.
    name = data.get("name", "")
    # Strip semantic tag from FSN, e.g. "Hypertension (disorder)" → tag "disorder"
    semantic_tag = ""
    preferred_term = name
    if name.endswith(")") and "(" in name:
        tag_start = name.rfind("(")
        semantic_tag = name[tag_start + 1 : -1]
        preferred_term = name[:tag_start].strip()

    return {
        "concept_id": code,
        "fully_specified_name": name,
        "preferred_term": preferred_term,
        "semantic_tag": semantic_tag,
        "active": True,
    }


class Command(BaseCommand):
    help = "Import SNOMED CT concepts for locally referenced codes via UMLS API"

    def add_arguments(self, parser):
        parser.add_argument(
            "--codes",
            type=str,
            default="",
            help="Comma-separated SNOMED codes to import (default: all codes in Condition + Encounter tables)",
        )
        parser.add_argument(
            "--clear",
            action="store_true",
            default=False,
            help="Delete all existing SnomedConcept rows before importing",
        )

    def handle(self, *args, **options):
        api_key = _get_api_key()

        if options["clear"]:
            deleted, _ = SnomedConcept.objects.all().delete()
            self.stdout.write(f"  Cleared {deleted} existing SNOMED rows.")

        # Collect codes to fetch
        if options["codes"]:
            codes = [c.strip() for c in options["codes"].split(",") if c.strip()]
        else:
            codes = self._collect_local_codes()

        # Skip codes already in the DB
        existing = set(SnomedConcept.objects.values_list("concept_id", flat=True))
        new_codes = [c for c in codes if c not in existing]

        self.stdout.write(
            f"  {len(codes)} distinct codes found; "
            f"{len(existing)} already in DB; "
            f"{len(new_codes)} to fetch."
        )

        created = 0
        not_found = 0
        errors = 0

        for i, code in enumerate(new_codes, 1):
            if i % 50 == 0 or i == len(new_codes):
                self.stdout.write(f"    {i}/{len(new_codes)} ...")
            concept = _fetch_snomed_concept(code, api_key)
            time.sleep(RATE_PAUSE)

            if concept is None:
                not_found += 1
                self.stderr.write(f"    NOT FOUND: {code}")
                continue
            try:
                SnomedConcept.objects.update_or_create(
                    concept_id=concept["concept_id"],
                    defaults={k: v for k, v in concept.items() if k != "concept_id"},
                )
                created += 1
            except Exception as exc:
                errors += 1
                self.stderr.write(f"    ERROR saving {code}: {exc}")

        self.stdout.write(
            self.style.SUCCESS(
                f"SNOMED import complete - {created} saved, "
                f"{not_found} not found in UMLS, {errors} errors."
            )
        )

    def _collect_local_codes(self) -> list[str]:
        """Return all distinct SNOMED codes appearing in Condition and Encounter."""
        condition_codes = set(
            Condition.objects.values_list("code", flat=True).distinct()
        )
        encounter_codes = set(
            Encounter.objects.values_list("code", flat=True).distinct()
        )
        combined = condition_codes | encounter_codes
        # SNOMED codes are numeric strings; filter out obviously non-SNOMED values
        snomed_codes = sorted(c for c in combined if c and c.isdigit())
        self.stdout.write(
            f"  Collected {len(snomed_codes)} distinct SNOMED-like codes "
            f"from Condition ({len(condition_codes)}) and Encounter ({len(encounter_codes)}) tables."
        )
        return snomed_codes
