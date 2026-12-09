"""
import_rxnorm
=============
Fetch RxNorm concept names and term types for every distinct medication code
that appears in the local Medication table, using the NIH NLM RxNorm REST API.

Why only locally referenced codes?
  RxNorm contains ~800,000 concepts.  We fetch only the RxCUIs that are
  actually used in the 1,184-patient Synthea dataset so the table stays lean
  and immediately useful for cohort validation and display.

API used (no auth required for RxNorm REST):
  https://rxnav.nlm.nih.gov/REST/rxcui/{rxcui}/property?propName=RxNorm+Name
  Optionally augmented with:
  https://rxnav.nlm.nih.gov/REST/rxcui/{rxcui}/property?propName=TTY

The NIH_API_KEY environment variable is read but is *not* required for RxNorm
(the RxNorm REST API is freely accessible without a key).  It is accepted as
an argument for forward-compatibility should NLM tighten access in future.

Usage:
    python manage.py import_rxnorm
    python manage.py import_rxnorm --rxcuis 1049502,1049543
    python manage.py import_rxnorm --clear
"""

import os
import time

import requests
from django.core.management.base import BaseCommand

from apps.patients.models import Medication
from apps.terminology.models import RxNormConcept


RXNAV_BASE = "https://rxnav.nlm.nih.gov/REST"
# RxNorm REST is public but be polite — 10 req/s is well within limits
RATE_PAUSE = 0.1

# Map full TTY strings to our short choices
TTY_MAP = {
    "Ingredient": "IN",
    "IN": "IN",
    "Precise Ingredient": "PIN",
    "PIN": "PIN",
    "Multiple Ingredients": "MIN",
    "MIN": "MIN",
    "Brand Name": "BN",
    "BN": "BN",
    "Semantic Branded Drug": "SBD",
    "SBD": "SBD",
    "Semantic Clinical Drug": "SCD",
    "SCD": "SCD",
    "Generic Pack": "GPCK",
    "GPCK": "GPCK",
    "Brand Pack": "BPCK",
    "BPCK": "BPCK",
}


def _fetch_rxnorm_concept(rxcui: str) -> dict | None:
    """
    Fetch name and TTY for an RxCUI via the RxNorm REST API.
    Uses the /rxcui/{rxcui}/properties.json endpoint which returns
    name and tty in a single call.
    Returns a dict or None if the RxCUI is unknown / inactive.
    """
    url = f"{RXNAV_BASE}/rxcui/{rxcui}/properties.json"
    try:
        resp = requests.get(url, timeout=15)
        if resp.status_code in (404, 400):
            return None
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return None

    props = data.get("properties")
    if not props:
        return None

    name = props.get("name", "").strip()
    tty_raw = props.get("tty", "OTHER").strip()

    if not name:
        return None

    tty = TTY_MAP.get(tty_raw, "OTHER")
    return {
        "rxcui": rxcui,
        "name": name,
        "tty": tty,
        "active": True,
    }


class Command(BaseCommand):
    help = "Import RxNorm concepts for locally referenced medication codes via RxNorm REST API"

    def add_arguments(self, parser):
        parser.add_argument(
            "--rxcuis",
            type=str,
            default="",
            help="Comma-separated RxCUIs to import (default: all codes in Medication table)",
        )
        parser.add_argument(
            "--clear",
            action="store_true",
            default=False,
            help="Delete all existing RxNormConcept rows before importing",
        )

    def handle(self, *args, **options):
        if options["clear"]:
            deleted, _ = RxNormConcept.objects.all().delete()
            self.stdout.write(f"  Cleared {deleted} existing RxNorm rows.")

        # Collect codes to fetch
        if options["rxcuis"]:
            rxcuis = [c.strip() for c in options["rxcuis"].split(",") if c.strip()]
        else:
            rxcuis = self._collect_local_rxcuis()

        # Skip codes already in the DB
        existing = set(RxNormConcept.objects.values_list("rxcui", flat=True))
        new_rxcuis = [c for c in rxcuis if c not in existing]

        self.stdout.write(
            f"  {len(rxcuis)} distinct RxCUIs found; "
            f"{len(existing)} already in DB; "
            f"{len(new_rxcuis)} to fetch."
        )

        saved = 0
        not_found = 0
        errors = 0

        for i, rxcui in enumerate(new_rxcuis, 1):
            if i % 50 == 0 or i == len(new_rxcuis):
                self.stdout.write(f"    {i}/{len(new_rxcuis)} ...")
            concept = _fetch_rxnorm_concept(rxcui)
            time.sleep(RATE_PAUSE)

            if concept is None:
                not_found += 1
                self.stderr.write(f"    NOT FOUND: {rxcui}")
                continue
            try:
                RxNormConcept.objects.update_or_create(
                    rxcui=concept["rxcui"],
                    defaults={k: v for k, v in concept.items() if k != "rxcui"},
                )
                saved += 1
            except Exception as exc:
                errors += 1
                self.stderr.write(f"    ERROR saving {rxcui}: {exc}")

        self.stdout.write(
            self.style.SUCCESS(
                f"RxNorm import complete - {saved} saved, "
                f"{not_found} not found in RxNav, {errors} errors."
            )
        )

    def _collect_local_rxcuis(self) -> list[str]:
        """Return all distinct medication codes from the Medication table."""
        codes = sorted(
            set(Medication.objects.values_list("code", flat=True).distinct())
        )
        # RxCUIs are numeric strings; filter out clearly non-RxCUI values
        rxcuis = [c for c in codes if c and c.isdigit()]
        self.stdout.write(
            f"  Collected {len(rxcuis)} distinct numeric medication codes from Medication table."
        )
        return rxcuis
