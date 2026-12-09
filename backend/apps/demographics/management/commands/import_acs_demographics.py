import os
import json
from django.core.management.base import BaseCommand
from django.conf import settings
from apps.demographics.utils.acs_client import ACSClient
from apps.demographics.models import SyntheaDemographicDistribution

class Command(BaseCommand):
    help = "Import ACS Demographics for target counties"

    def handle(self, *args, **options):
        api_key = getattr(settings, 'CENSUS_API_KEY', None)
        if not api_key:
            self.stderr.write("Error: CENSUS_API_KEY is not set in settings.py.")
            self.stderr.write("Please obtain a key from https://api.census.gov/data/key_signup.html and add it to your environment variables or settings.py.")
            return

        client = ACSClient(api_key=api_key)
        
        # Indiana FIPS is 18
        # Target Counties
        target_counties = ['009', '035', '053', '067', '069', '103', '159', '169', '179']
        
        # Variables: B01001_001E (Total Pop), B19013_001E (Median Household Income)
        variables = ['B01001_001E', 'B19013_001E']
        
        for county_fips in target_counties:
            self.stdout.write(f"Fetching Block Group data for County {county_fips}...")
            try:
                data = client.get_block_group_data('18', county_fips, variables)
                count = 0
                for row in data:
                    tract = row.get('tract')
                    bg = row.get('block group')
                    if not tract or not bg:
                        continue
                    
                    geoid = f"18{county_fips}{tract}{bg}"
                    
                    total_pop = row.get('B01001_001E')
                    if total_pop is not None and str(total_pop).lstrip('-').isdigit():
                        total_pop = int(total_pop)
                    else:
                        total_pop = 0
                        
                    income = row.get('B19013_001E')
                    income_dist = {'median_household_income': income} if income else {}
                    
                    SyntheaDemographicDistribution.objects.update_or_create(  # type: ignore[attr-defined]
                        geoid=geoid,
                        vintage_year=2022,
                        defaults={
                            'total_population': total_pop,
                            'income_distribution': income_dist
                        }
                    )
                    count += 1
                self.stdout.write(self.style.SUCCESS(f"Saved {count} block groups for County {county_fips}."))  # type: ignore[attr-defined]
            except Exception as e:
                self.stderr.write(f"Error fetching data for county {county_fips}: {e}")
                
        self.stdout.write(self.style.SUCCESS("ACS Import complete!"))  # type: ignore[attr-defined]
