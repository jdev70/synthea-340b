import os
import csv
from django.core.management.base import BaseCommand
from django.conf import settings
from apps.geography.models import ZCTA, County, Place

class Command(BaseCommand):
    help = "Tailor Synthea geography files to exact target ZCTAs and Counties"

    def handle(self, *args, **options):
        synthea_dir = os.path.join(settings.BASE_DIR, '..', 'synthea')
        geo_dir = os.path.join(synthea_dir, 'src', 'main', 'resources', 'geography')
        
        zip_csv = os.path.join(geo_dir, 'zipcodes.csv')
        fips_csv = os.path.join(geo_dir, 'fipscodes.csv')
        demo_csv = os.path.join(geo_dir, 'demographics.csv')
        
        for file in [zip_csv, fips_csv, demo_csv]:
            if not os.path.exists(file):
                self.stdout.write(self.style.ERROR(f"File not found: {file}"))  # type: ignore[attr-defined]
                return
                
        # 1. Map ZCTA to County and to a representative Place (city/town) name.
        #    We use the Place whose centroid falls within the ZCTA, or — if none — the
        #    Place that has the largest intersection with the ZCTA polygon.
        #    If there is no Place at all for the ZCTA we fall back to "<County> County".
        self.stdout.write("Mapping ZCTAs to Counties and Places...")
        zctas = ZCTA.objects.all()  # type: ignore[attr-defined]
        counties = list(County.objects.all())  # type: ignore[attr-defined]
        places = list(Place.objects.all())  # type: ignore[attr-defined]
        
        zcta_to_county = {}
        zcta_to_city = {}

        for zcta in zctas:
            # --- County ---
            county_name = None
            for county in counties:
                if county.geom.contains(zcta.centroid):
                    county_name = f"{county.name} County"
                    break
            if not county_name:
                for county in counties:
                    if county.geom.intersects(zcta.geom):
                        county_name = f"{county.name} County"
                        break
            if county_name:
                zcta_to_county[zcta.zcta5ce] = county_name

            # --- Place (city) ---
            # Prefer a Place whose centroid is inside the ZCTA polygon.
            city_name = None
            for place in places:
                if zcta.geom.contains(place.centroid):
                    city_name = place.name
                    break
            # Fallback: largest intersection by area.
            if not city_name:
                best_area = 0.0
                for place in places:
                    if not place.geom.intersects(zcta.geom):
                        continue
                    intersection = place.geom.intersection(zcta.geom)
                    area = intersection.area
                    if area > best_area:
                        best_area = area
                        city_name = place.name
            # Last resort: use the county name (old behaviour).
            if not city_name:
                city_name = county_name or "Grant County"
            zcta_to_city[zcta.zcta5ce] = city_name

        self.stdout.write(
            f"Mapped {len(zcta_to_county)} ZCTAs to {len(counties)} Counties "
            f"and {len(set(zcta_to_city.values()))} distinct city names."
        )
        target_county_names = {f"{c.name} County" for c in counties}

        # 2. Update zipcodes.csv — NAME now holds the real city/town name.
        self.stdout.write("Updating zipcodes.csv...")
        with open(zip_csv, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            zip_fieldnames = reader.fieldnames or []
            zip_rows = list(reader)

        new_zip_rows = []
        for row in zip_rows:
            zcode = row.get("ZCTA5")
            if zcode in zcta_to_county:
                row["NAME"] = zcta_to_city.get(zcode, zcta_to_county[zcode])
                new_zip_rows.append(row)

        with open(zip_csv, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(zip_fieldnames))
            writer.writeheader()
            writer.writerows(new_zip_rows)
            
        self.stdout.write(self.style.SUCCESS(f"zipcodes.csv tailored to {len(new_zip_rows)} ZCTAs."))  # type: ignore[attr-defined]

        # 3. Update fipscodes.csv
        self.stdout.write("Updating fipscodes.csv...")
        with open(fips_csv, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fips_fieldnames = reader.fieldnames or []
            fips_rows = list(reader)

        new_fips_rows = []
        for row in fips_rows:
            if row.get("zip") in zcta_to_county:
                new_fips_rows.append(row)

        with open(fips_csv, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(fips_fieldnames))
            writer.writeheader()
            writer.writerows(new_fips_rows)
            
        self.stdout.write(self.style.SUCCESS(f"fipscodes.csv tailored to {len(new_fips_rows)} ZCTAs."))  # type: ignore[attr-defined]

        # 4. Update demographics.csv
        self.stdout.write("Updating demographics.csv...")
        with open(demo_csv, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            demo_fieldnames = reader.fieldnames or []
            demo_rows = list(reader)

        new_demo_rows = []
        for row in demo_rows:
            if row.get("STNAME") == "Indiana" and row.get("NAME") in target_county_names:
                new_demo_rows.append(row)

        with open(demo_csv, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(demo_fieldnames))
            writer.writeheader()
            writer.writerows(new_demo_rows)

        self.stdout.write(self.style.SUCCESS(f"demographics.csv tailored to {len(new_demo_rows)} Counties."))  # type: ignore[attr-defined]
