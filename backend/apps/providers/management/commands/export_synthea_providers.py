import csv
import os
from django.core.management.base import BaseCommand
from django.conf import settings
from apps.providers.models import Facility, Provider

class Command(BaseCommand):
    help = "Export Marion Health locations and clinicians to Synthea CSVs."

    def handle(self, *args, **options):
        raw_dir = os.path.join(settings.BASE_DIR, '..', 'data', 'raw')
        os.makedirs(raw_dir, exist_ok=True)
        
        hospitals_path = os.path.join(raw_dir, 'hospitals.csv')
        providers_path = os.path.join(raw_dir, 'providers.csv')
        
        # 1. Export Hospitals (Facilities)
        facilities = Facility.objects.all()  # type: ignore[attr-defined]
        with open(hospitals_path, mode='w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(['Id', 'name', 'address', 'city', 'state', 'zip', 'phone', 'utilization', 'lat', 'lon'])
            
            for fac in facilities:
                lat = fac.geom.y if fac.geom else ''
                lon = fac.geom.x if fac.geom else ''
                
                writer.writerow([
                    fac.id,
                    fac.name,
                    fac.address,
                    fac.city,
                    fac.state,
                    fac.zip_code,
                    fac.phone,
                    '0', # utilization
                    lat,
                    lon
                ])
                
        # 2. Export Providers (Clinicians)
        providers = Provider.objects.all()  # type: ignore[attr-defined]
        with open(providers_path, mode='w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(['Id', 'Idp', 'name', 'gender', 'specialty', 'lat', 'lon', 'utilization'])
            
            for prov in providers:
                fac = prov.facility
                lat = fac.geom.y if fac and fac.geom else ''
                lon = fac.geom.x if fac and fac.geom else ''
                
                # Synthea expects standard specialties like "GENERAL PRACTICE", "INTERNAL MEDICINE", etc.
                # We'll just map their profession/license_type to GENERAL PRACTICE as a default for now.
                specialty = "GENERAL PRACTICE"
                if "osteopathic" in prov.profession.lower():
                    specialty = "OSTEOPATHIC MEDICINE"
                elif "physician assistant" in prov.profession.lower():
                    specialty = "PHYSICIAN ASSISTANT"
                    
                writer.writerow([
                    prov.id,
                    fac.id if fac else '', # Idp (Facility ID)
                    prov.name,
                    'M', # Default gender
                    specialty,
                    lat,
                    lon,
                    '0' # utilization
                ])
                
        self.stdout.write(self.style.SUCCESS(f"Successfully exported {facilities.count()} hospitals and {providers.count()} providers to {raw_dir}"))  # type: ignore[attr-defined]
