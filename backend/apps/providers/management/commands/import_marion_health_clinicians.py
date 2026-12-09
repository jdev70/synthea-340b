import os
import csv
from django.core.management.base import BaseCommand
from django.conf import settings
from apps.providers.models import Provider, Facility

class Command(BaseCommand):
    help = "Import clinicians from data/raw/marion_health_providers.csv"

    def handle(self, *args, **options):
        csv_path = os.path.join(settings.BASE_DIR, '..', 'data', 'raw', 'marion_health_providers.csv')
        
        if not os.path.exists(csv_path):
            self.stdout.write(self.style.ERROR(f"File not found: {csv_path}"))  # type: ignore[attr-defined]
            return
            
        count = 0
        with open(csv_path, mode='r', encoding='utf-8') as f:
            reader = csv.reader(f)
            for row in reader:
                if len(row) < 6:
                    continue
                name, license_num, profession, license_type, status, address = row[:6]
                
                if name.strip().lower() == 'name' or not name.strip():
                    continue
                
                # Attempt to map to a facility if address roughly matches the city/zip
                # Since address is just "Marion IN 46952", we'll just link to the main MGH hospital if it's in Marion
                # For a more robust mapping, we could do fuzzy matching, but Synthea will handle spatial routing.
                
                fac = None
                if '46952' in address:
                    fac = Facility.objects.filter(name="Marion Health - MGH Campus").first()  # type: ignore[attr-defined]
                elif '46933' in address: # Gas City
                    fac = Facility.objects.filter(name="Marion Health - East Campus").first()  # type: ignore[attr-defined]
                elif '46989' in address: # Upland
                    fac = Facility.objects.filter(name="Family Medicine Center - Upland").first()  # type: ignore[attr-defined]
                elif '46986' in address: # Swayzee
                    fac = Facility.objects.filter(name="Family Medicine Center - Swayzee").first()  # type: ignore[attr-defined]
                elif '46928' in address: # Fairmount
                    fac = Facility.objects.filter(name="Fairmount Medical Associates").first()  # type: ignore[attr-defined]
                elif '46919' in address: # Converse
                    fac = Facility.objects.filter(name="Family Medicine Center - Converse").first()  # type: ignore[attr-defined]
                elif '46938' in address: # Jonesboro
                    pass
                elif '46991' in address: # Van Buren
                    pass
                elif '46953' in address: # Marion South
                    fac = Facility.objects.filter(name="Family Medicine Center - South").first()  # type: ignore[attr-defined]
                    
                prov, created = Provider.objects.get_or_create(  # type: ignore[attr-defined]
                    name=name,
                    license_num=license_num,
                    defaults={
                        'profession': profession,
                        'license_type': license_type,
                        'status': status,
                        'facility': fac
                    }
                )
                count += 1
                
        self.stdout.write(self.style.SUCCESS(f"Successfully imported {count} clinicians."))  # type: ignore[attr-defined]
