import json
import urllib.request
from django.core.management.base import BaseCommand
from django.db import transaction
from apps.healthstats.models import PlacesMeasure, PlacesDataValue
from apps.geography.models import County, Tract

# Dataset IDs for 2024 release
DATASETS = {
    'county': 'fu4u-a9bh',
    'tract': 'ai6z-tcin',
    'zcta': '4r2x-hcfq'
}

PRIORITY_MEASURES = {
    'DIABETES': ('Diabetes', 'Health Outcomes'),
    'BPHIGH': ('High Blood Pressure', 'Health Outcomes'),
    'OBESITY': ('Obesity', 'Health Outcomes'),
    'CSMOKING': ('Current Smoking', 'Unhealthy Behaviors'),
    'DEPRESSION': ('Depression', 'Health Outcomes'),
    'MHLTH': ('Poor Mental Health', 'Health Outcomes'),
    'PHLTH': ('Poor Physical Health', 'Health Outcomes'),
    'ACCESS2': ('Lack of Health Insurance', 'Prevention'),
    'CHECKUP': ('Routine Checkup', 'Prevention')
}

class Command(BaseCommand):
    help = "Import CDC PLACES data from Socrata API for Indiana target geographies."

    def handle(self, *args, **options):
        # 1. Initialize Measures
        self.stdout.write("Initializing PlacesMeasures...")
        measures = {}
        for measure_id, (desc, category) in PRIORITY_MEASURES.items():
            measure, _ = PlacesMeasure.objects.get_or_create(  # type: ignore[attr-defined]
                measure_id=measure_id,
                defaults={'description': desc, 'category': category}
            )
            measures[measure_id] = measure

        # Get Target Geographies
        target_counties = list(County.objects.all().values_list('geoid', flat=True))  # type: ignore[attr-defined]
        target_tracts = list(Tract.objects.all().values_list('geoid', flat=True))  # type: ignore[attr-defined]
        
        # We need ZCTA model if available, but if it's not imported we should import it here or at top.
        # Let's import ZCTA locally just in case it's not at the top
        from apps.geography.models import ZCTA
        target_zctas = list(ZCTA.objects.all().values_list('geoid', flat=True))  # type: ignore[attr-defined]
        
        self.stdout.write(f"Targeting {len(target_counties)} counties, {len(target_tracts)} tracts, and {len(target_zctas)} ZCTAs.")

        vintage_year = 2024 # Using 2024 release

        values_to_create = []

        # 2. Fetch County Data
        self.stdout.write("Fetching County level data...")
        county_url = f"https://data.cdc.gov/resource/{DATASETS['county']}.json?stateabbr=IN&datavaluetypeid=CrdPrv&$limit=50000"
        county_data = self._fetch_data(county_url)
        
        count = 0
        for row in county_data:
            measure_id = row.get('measureid')
            geoid = row.get('locationid') # FIPS code
                
            if measure_id in measures and geoid in target_counties:
                val = self._parse_val(row.get('data_value'))
                if val is not None:
                    values_to_create.append(PlacesDataValue(
                        geoid=geoid,
                        vintage_year=vintage_year,
                        measure=measures[measure_id],
                        data_value=val,
                        confidence_interval_low=self._parse_val(row.get('low_confidence_limit')),
                        confidence_interval_high=self._parse_val(row.get('high_confidence_limit'))
                    ))
                    count += 1
        self.stdout.write(f"Prepared {count} County level values.")

        # 3. Fetch Tract Data
        self.stdout.write("Fetching Tract level data...")
        tract_url = f"https://data.cdc.gov/resource/{DATASETS['tract']}.json?stateabbr=IN&datavaluetypeid=CrdPrv&$limit=50000"
        tract_data = self._fetch_data(tract_url)
        
        count = 0
        for row in tract_data:
            measure_id = row.get('measureid')
            geoid = row.get('locationid')
            if measure_id in measures and geoid in target_tracts:
                val = self._parse_val(row.get('data_value'))
                if val is not None:
                    values_to_create.append(PlacesDataValue(
                        geoid=geoid,
                        vintage_year=vintage_year,
                        measure=measures[measure_id],
                        data_value=val,
                        confidence_interval_low=self._parse_val(row.get('low_confidence_limit')),
                        confidence_interval_high=self._parse_val(row.get('high_confidence_limit'))
                    ))
                    count += 1
        self.stdout.write(f"Prepared {count} Tract level values.")

        # 4. Fetch ZCTA Data
        self.stdout.write("Fetching ZCTA level data...")
        if target_zctas:
            zcta_list = "','".join(target_zctas)
            import urllib.parse
            where_clause = urllib.parse.quote(f"locationid in ('{zcta_list}')")
            zcta_url = f"https://data.cdc.gov/resource/{DATASETS['zcta']}.json?datavaluetypeid=CrdPrv&$where={where_clause}&$limit=100000"
        else:
            zcta_url = f"https://data.cdc.gov/resource/{DATASETS['zcta']}.json?datavaluetypeid=CrdPrv&$where=locationid like '46%25' or locationid like '47%25'&$limit=100000"
            
        zcta_data = self._fetch_data(zcta_url)
        
        count = 0
        for row in zcta_data:
            measure_id = row.get('measureid')
            geoid = row.get('locationid')
            
            if measure_id in measures and (not target_zctas or geoid in target_zctas):
                is_indiana = geoid and geoid.startswith(('46', '47'))
                if target_zctas and geoid not in target_zctas:
                    continue
                elif not target_zctas and not is_indiana:
                    continue
                    
                val = self._parse_val(row.get('data_value'))
                if val is not None:
                    values_to_create.append(PlacesDataValue(
                        geoid=geoid,
                        vintage_year=vintage_year,
                        measure=measures[measure_id],
                        data_value=val,
                        confidence_interval_low=self._parse_val(row.get('low_confidence_limit')),
                        confidence_interval_high=self._parse_val(row.get('high_confidence_limit'))
                    ))
                    count += 1
        self.stdout.write(f"Prepared {count} ZCTA level values.")

        # 5. Save to Database
        self.stdout.write("Saving to database...")
        # Clear existing for vintage
        PlacesDataValue.objects.filter(  # type: ignore[attr-defined]
            vintage_year=vintage_year,
            geoid__in=target_counties + target_tracts + target_zctas
        ).delete()

        with transaction.atomic():
            PlacesDataValue.objects.bulk_create(values_to_create, batch_size=2000)  # type: ignore[attr-defined]

        self.stdout.write(self.style.SUCCESS(f"Successfully imported {len(values_to_create)} PLACES data values."))  # type: ignore[attr-defined]

    def _fetch_data(self, url):
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req) as response:
            return json.loads(response.read().decode())

    def _parse_val(self, val):
        if val is None or val == '':
            return None
        try:
            return float(val) / 100.0 # Convert percentage (e.g. 15.4) to float (0.154)
        except ValueError:
            return None
