"""
import_ndc
==========
Load the FDA NDC Directory from the pipe-delimited flat files:

    data/raw/ndc_directory/product.txt   — NdcProduct rows
    data/raw/ndc_directory/package.txt   — NdcPackage rows

Both files use TAB as the delimiter and have a header row on line 1.
Packages reference products via PRODUCTID; products that are absent in the
product table are skipped with a warning.

Usage:
    python manage.py import_ndc
    python manage.py import_ndc --clear   # truncate tables first
"""

import csv
import os

from django.core.management.base import BaseCommand
from django.conf import settings

from apps.terminology.models import NdcProduct, NdcPackage


RAW_DIR = os.path.join(settings.BASE_DIR, "..", "data", "raw", "ndc_directory")
PRODUCT_TXT = os.path.join(RAW_DIR, "product.txt")
PACKAGE_TXT = os.path.join(RAW_DIR, "package.txt")


class Command(BaseCommand):
    help = "Import FDA NDC Directory product and package records"

    def add_arguments(self, parser):
        parser.add_argument(
            "--clear",
            action="store_true",
            default=False,
            help="Delete all existing NDC rows before importing",
        )

    def handle(self, *args, **options):
        for path in (PRODUCT_TXT, PACKAGE_TXT):
            if not os.path.exists(path):
                self.stderr.write(self.style.ERROR(f"File not found: {path}"))
                return

        if options["clear"]:
            pkg_del, _ = NdcPackage.objects.all().delete()
            prod_del, _ = NdcProduct.objects.all().delete()
            self.stdout.write(f"  Cleared {prod_del} products and {pkg_del} packages.")

        prod_created, prod_updated = self._import_products()
        pkg_created, pkg_updated, pkg_skipped = self._import_packages()

        self.stdout.write(
            self.style.SUCCESS(
                f"NDC import complete - "
                f"products: {prod_created} created, {prod_updated} updated | "
                f"packages: {pkg_created} created, {pkg_updated} updated"
                + (f", {pkg_skipped} skipped (missing product)" if pkg_skipped else "")
            )
        )

    # ------------------------------------------------------------------
    def _import_products(self):
        created = updated = 0
        self.stdout.write("  Importing products...")
        with open(PRODUCT_TXT, newline="", encoding="latin-1") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            for row in reader:
                product_id = row.get("PRODUCTID", "").strip()
                if not product_id:
                    continue

                _, was_created = NdcProduct.objects.update_or_create(
                    product_id=product_id,
                    defaults={
                        "product_ndc": row.get("PRODUCTNDC", "").strip(),
                        "product_type": row.get("PRODUCTTYPENAME", "").strip(),
                        "proprietary_name": row.get("PROPRIETARYNAME", "").strip(),
                        "proprietary_name_suffix": row.get("PROPRIETARYNAMESUFFIX", "").strip(),
                        "nonproprietary_name": row.get("NONPROPRIETARYNAME", "").strip(),
                        "dosage_form": row.get("DOSAGEFORMNAME", "").strip(),
                        "route": row.get("ROUTENAME", "").strip(),
                        "start_marketing_date": row.get("STARTMARKETINGDATE", "").strip(),
                        "end_marketing_date": row.get("ENDMARKETINGDATE", "").strip(),
                        "marketing_category": row.get("MARKETINGCATEGORYNAME", "").strip(),
                        "application_number": row.get("APPLICATIONNUMBER", "").strip(),
                        "labeler_name": row.get("LABELERNAME", "").strip(),
                        "substance_name": row.get("SUBSTANCENAME", "").strip(),
                        "active_numerator_strength": row.get("ACTIVE_NUMERATOR_STRENGTH", "").strip(),
                        "active_ingred_unit": row.get("ACTIVE_INGRED_UNIT", "").strip(),
                        "pharm_classes": row.get("PHARM_CLASSES", "").strip(),
                        "dea_schedule": row.get("DEASCHEDULE", "").strip(),
                        "ndc_exclude_flag": row.get("NDC_EXCLUDE_FLAG", "").strip(),
                    },
                )
                if was_created:
                    created += 1
                else:
                    updated += 1

        self.stdout.write(f"    -> {created} created, {updated} updated")
        return created, updated

    def _import_packages(self):
        created = updated = skipped = 0

        # Build a lookup dict of product_id -> NdcProduct pk to avoid
        # per-row DB queries on the FK.
        product_map = dict(NdcProduct.objects.values_list("product_id", "pk"))

        self.stdout.write("  Importing packages...")
        with open(PACKAGE_TXT, newline="", encoding="latin-1") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            for row in reader:
                pkg_code = row.get("NDCPACKAGECODE", "").strip()
                product_id = row.get("PRODUCTID", "").strip()
                if not pkg_code or not product_id:
                    continue

                product_pk = product_map.get(product_id)
                if product_pk is None:
                    skipped += 1
                    continue

                _, was_created = NdcPackage.objects.update_or_create(
                    ndc_package_code=pkg_code,
                    defaults={
                        "product_id": product_pk,
                        "package_description": row.get("PACKAGEDESCRIPTION", "").strip(),
                        "start_marketing_date": row.get("STARTMARKETINGDATE", "").strip(),
                        "end_marketing_date": row.get("ENDMARKETINGDATE", "").strip(),
                        "ndc_exclude_flag": row.get("NDC_EXCLUDE_FLAG", "").strip(),
                        "sample_package": row.get("SAMPLE_PACKAGE", "").strip(),
                    },
                )
                if was_created:
                    created += 1
                else:
                    updated += 1

        self.stdout.write(f"    -> {created} created, {updated} updated, {skipped} skipped")
        return created, updated, skipped
