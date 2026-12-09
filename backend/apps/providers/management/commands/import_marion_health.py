import os
import csv
from django.core.management.base import BaseCommand
from django.conf import settings
from django.contrib.gis.geos import Point
from apps.providers.models import Facility, Provider
from apps.geography.models import County, Tract, BlockGroup, ZCTA

class Command(BaseCommand):
    help = "Import Marion Health facilities and providers into the database"

    def handle(self, *args, **options):
        raw_dir = os.path.join(settings.BASE_DIR, '..', 'data', 'raw')
        hospitals_csv = os.path.join(raw_dir, 'hospitals.csv')
        providers_csv = os.path.join(raw_dir, 'marion_health_providers.csv')
        
        self.import_facilities(hospitals_csv)
        self.import_providers(providers_csv)
        
    def import_facilities(self, file_path):
        if not os.path.exists(file_path):
            self.stderr.write(f"File not found: {file_path}")
            return
            
        self.stdout.write(self.style.SUCCESS("Importing Facilities..."))  # type: ignore[attr-defined]
        count = 0
        with open(file_path, mode='r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                lat = float(row['lat']) if row.get('lat') else None
                lon = float(row['lon']) if row.get('lon') else None
                
                geom = None
                county = None
                tract = None
                zcta = None
                
                if lat and lon:
                    geom = Point(lon, lat, srid=4326)
                    # Spatial lookups
                    county = County.objects.filter(geom__contains=geom).first()  # type: ignore[attr-defined]
                    tract = Tract.objects.filter(geom__contains=geom).first()  # type: ignore[attr-defined]
                    zcta = ZCTA.objects.filter(geom__contains=geom).first()  # type: ignore[attr-defined]
                
                Facility.objects.update_or_create(  # type: ignore[attr-defined]
                    name=row['name'],
                    defaults={
                        'address': row.get('address', ''),
                        'city': row.get('city', ''),
                        'state': row.get('state', 'IN'),
                        'zip_code': row.get('zip', ''),
                        'phone': row.get('phone', ''),
                        'geom': geom,
                        'county': county,
                        'tract': tract,
                        'zcta': zcta,
                        'facility_type': 'HOSPITAL' if 'Campus' in row['name'] or 'Hospital' in row['name'] else 'OTHER'
                    }
                )
                count += 1
        self.stdout.write(self.style.SUCCESS(f"Imported {count} facilities."))  # type: ignore[attr-defined]

    def import_providers(self, file_path):
        if not os.path.exists(file_path):
            self.stderr.write(f"File not found: {file_path}")
            return
            
        self.stdout.write(self.style.SUCCESS("Importing Providers..."))  # type: ignore[attr-defined]
        count = 0
        with open(file_path, mode='r', encoding='utf-8') as f:
            # The file has no header on line 1, but has one on line 188.
            # We'll read manually to skip the weird header.
            reader = csv.reader(f)
            for row in reader:
                if not row or len(row) < 5:
                    continue
                if row[0] == 'Name' or row[0].startswith('Name'):
                    continue
                    
                name = row[0].strip()
                license_num = row[1].strip()
                profession = row[2].strip()
                license_type = row[3].strip()
                status = row[4].strip()
                
                Provider.objects.update_or_create(  # type: ignore[attr-defined]
                    name=name,
                    license_num=license_num,
                    defaults={
                        'profession': profession,
                        'license_type': license_type,
                        'status': status
                    }
                )
                count += 1
                
        self.stdout.write(self.style.SUCCESS(f"Imported {count} providers."))  # type: ignore[attr-defined]
