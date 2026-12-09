import json
import urllib.request
from django.core.management.base import BaseCommand
from django.db import transaction
from apps.healthstats.models import PlacesMeasure, PlacesDataValue
from apps.geography.models import County, Tract, ZCTA
from apps.demographics.models import SyntheaDemographicDistribution

DATASET_OVERDOSE = 'gb4e-yj24' # VSRR Provisional County-Level Drug Overdose Death Counts

class Command(BaseCommand):
    help = "Import CDC Overdose Death Rates for Indiana target geographies."

    def handle(self, *args, **options):
        self.stdout.write("Initializing Measures...")
        
        # We will create OPIOID_DEATH measure
        measure, _ = PlacesMeasure.objects.get_or_create(  # type: ignore[attr-defined]
            measure_id='OPIOID_DEATH',
            defaults={
                'description': 'Provisional Drug Overdose Deaths (Annual Rate)',
                'category': 'Health Outcomes'
            }
        )

        vintage_year = 2024 # We'll store it as 2024 vintage

        # Get Target Counties
        counties = County.objects.all()  # type: ignore[attr-defined]
        target_fips = list(counties.values_list('geoid', flat=True))
        
        self.stdout.write(f"Targeting {len(target_fips)} counties.")

        # Fetch Overdose Data for IN
        self.stdout.write("Fetching Overdose level data...")
        url = f"https://data.cdc.gov/resource/{DATASET_OVERDOSE}.json?statefips=18&$limit=50000"
        
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read().decode())
        
        # Keep most recent 12-month period for each county
        latest_data = {}
        for row in data:
            if "provisional_drug_overdose" in row:
                fips = row.get("statefips", "").zfill(2) + row.get("countyfips", "").zfill(3)
                ym = f"{row['year']}-{int(row['month']):02d}"
                if fips not in latest_data or ym > latest_data[fips]['ym']:
                    latest_data[fips] = {
                        'ym': ym,
                        'count': row['provisional_drug_overdose'],
                        'footnote': row.get('footnote', '')
                    }

        values_to_create = []

        # Process each target county
        for county in counties:
            fips = county.geoid
            if fips in latest_data:
                record = latest_data[fips]
                count_str = record['count']
                
                # If footnote says suppressed (1-9), use 5 as a midpoint
                if "1-9" in record['footnote'] and not count_str.isdigit():
                    count_val = 5
                elif count_str.isdigit():
                    count_val = int(count_str)
                else:
                    count_val = 5 # fallback for suppressed data
                    
                # Get population to calculate rate
                demo = SyntheaDemographicDistribution.objects.filter(geoid=fips).order_by('-vintage_year').first()  # type: ignore[attr-defined]
                if demo and demo.total_population is not None and demo.total_population > 0:
                    rate = count_val / demo.total_population
                else:
                    self.stdout.write(self.style.WARNING(f"Missing population for {fips}, setting rate to 0"))  # type: ignore[attr-defined]
                    rate = 0.0
                
                # Create for County
                values_to_create.append(PlacesDataValue(
                    geoid=fips,
                    vintage_year=vintage_year,
                    measure=measure,
                    data_value=rate,
                ))

                # Propagate to County's Tracts
                for tract in county.tracts.all():
                    values_to_create.append(PlacesDataValue(
                        geoid=tract.geoid,
                        vintage_year=vintage_year,
                        measure=measure,
                        data_value=rate,
                    ))
                    
        # Propagate to ZCTAs (just apply state average or we can skip for now, but we'll try to find a county)
        # For simplicity, if ZCTA isn't mapped to a county strictly, we can just grab an average of target counties 
        # and apply it to target ZCTAs so the simulation has data.
        if values_to_create:
            target_zctas = list(ZCTA.objects.all().values_list('geoid', flat=True))  # type: ignore[attr-defined]
            # compute average rate of the counties we processed
            county_rates = [v.data_value for v in values_to_create if len(v.geoid) == 5]
            if county_rates:
                avg_rate = sum(county_rates) / len(county_rates)
                for zcta in target_zctas:
                    values_to_create.append(PlacesDataValue(
                        geoid=zcta,
                        vintage_year=vintage_year,
                        measure=measure,
                        data_value=avg_rate,
                    ))

        # Save to Database
        self.stdout.write("Saving to database...")
        # Clear existing
        PlacesDataValue.objects.filter(vintage_year=vintage_year, measure=measure).delete()  # type: ignore[attr-defined]

        with transaction.atomic():
            PlacesDataValue.objects.bulk_create(values_to_create, batch_size=2000)  # type: ignore[attr-defined]

        self.stdout.write(self.style.SUCCESS(f"Successfully imported {len(values_to_create)} OPIOID_DEATH data values."))  # type: ignore[attr-defined]
