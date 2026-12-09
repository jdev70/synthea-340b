"""
import_nucc
==========
Load the NUCC Health Care Provider Taxonomy code set (v25.1) from the CSV
file at data/raw/nucc/nucc_taxonomy_251.csv.

Usage:
    python manage.py import_nucc
    python manage.py import_nucc --clear   # drop existing rows first
"""

import csv
import os

from django.core.management.base import BaseCommand
from django.conf import settings

from apps.terminology.models import NuccTaxonomy


RAW_DIR = os.path.join(settings.BASE_DIR, "..", "data", "raw")
NUCC_CSV = os.path.join(RAW_DIR, "nucc", "nucc_taxonomy_251.csv")


class Command(BaseCommand):
    help = "Import NUCC Health Care Provider Taxonomy (v25.1) from CSV"

    def add_arguments(self, parser):
        parser.add_argument(
            "--clear",
            action="store_true",
            default=False,
            help="Delete all existing NuccTaxonomy rows before importing",
        )

    def handle(self, *args, **options):
        if not os.path.exists(NUCC_CSV):
            self.stderr.write(self.style.ERROR(f"NUCC CSV not found: {NUCC_CSV}"))
            return

        if options["clear"]:
            deleted, _ = NuccTaxonomy.objects.all().delete()
            self.stdout.write(f"  Cleared {deleted} existing NUCC rows.")

        created = 0
        updated = 0

        with open(NUCC_CSV, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                code = row.get("Code", "").strip()
                if not code:
                    continue

                obj, was_created = NuccTaxonomy.objects.update_or_create(
                    code=code,
                    defaults={
                        "grouping": row.get("Grouping", "").strip(),
                        "classification": row.get("Classification", "").strip(),
                        "specialization": row.get("Specialization", "").strip(),
                        "definition": row.get("Definition", "").strip(),
                        "notes": row.get("Notes", "").strip(),
                        "display_name": row.get("Display Name", "").strip(),
                        "section": row.get("Section", "").strip(),
                    },
                )
                if was_created:
                    created += 1
                else:
                    updated += 1

        total = created + updated
        self.stdout.write(
            self.style.SUCCESS(
                f"NUCC import complete - {total} rows ({created} created, {updated} updated)."
            )
        )
