import os
import csv
from django.core.management.base import BaseCommand
from django.conf import settings
from apps.demographics.models import SyntheaDemographicDistribution
from apps.geography.models import County

class Command(BaseCommand):
    help = "Export updated demographics to Synthea demographics.csv"

    def handle(self, *args, **options):
        # Path to Synthea's default demographics.csv
        synthea_dir = os.path.join(settings.BASE_DIR, '..', 'synthea')
        demographics_csv = os.path.join(synthea_dir, 'src', 'main', 'resources', 'geography', 'demographics.csv')
        
        # We will read the whole file into memory, modify the Indiana rows for our target counties, and rewrite it.
        # Synthea uses town/city names as well as counties. If we only modify counties, Synthea might still spawn correctly, 
        # but to be safe we'll update the County rows. Wait, Synthea demographics.csv contains rows for both Counties and Cities (Places).
        # We can update County rows. For our simulation, we'll tell Synthea to spawn in Grant County.
        
        if not os.path.exists(demographics_csv):
            self.stdout.write(self.style.ERROR(f"demographics.csv not found at {demographics_csv}"))  # type: ignore[attr-defined]
            return
            
        rows = []
        with open(demographics_csv, mode='r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames
            for row in reader:
                rows.append(row)
                
        updated_count = 0
        
        # Get all our distributions
        for dist in SyntheaDemographicDistribution.objects.all():  # type: ignore[attr-defined]
            # Only map County distributions for now
            county = County.objects.filter(geoid=dist.geoid).first()  # type: ignore[attr-defined]
            if not county:
                continue
                
            # Create a brand new row where NAME == county.name + " County"
            # This allows us to run Synthea for 'Indiana "Grant County"' natively
            # without having to iterate through cities.
            
            new_row = {col: '0' for col in (fieldnames or [])}
            new_row['ID'] = dist.geoid
            new_row['COUNTY'] = dist.geoid[-3:]
            new_row['NAME'] = f"{county.name} County"
            new_row['STNAME'] = 'Indiana'
            new_row['CTYNAME'] = f"{county.name} County"
            
            new_row['TOT_POP'] = str(dist.total_population)
            new_row['POPESTIMATE2015'] = str(dist.total_population)
            new_row['TOT_MALE'] = str(dist.age_sex_distribution.get('male', 0.5))
            new_row['TOT_FEMALE'] = str(dist.age_sex_distribution.get('female', 0.5))
            
            race = dist.race_ethnicity_distribution.get('race', {})
            eth = dist.race_ethnicity_distribution.get('ethnicity', {})
            new_row['WHITE'] = str(race.get('white', 0))
            new_row['HISPANIC'] = str(eth.get('hispanic', 0))
            new_row['BLACK'] = str(race.get('black', 0))
            new_row['ASIAN'] = str(race.get('asian', 0))
            new_row['NATIVE'] = str(race.get('native', 0))
            new_row['OTHER'] = str(race.get('other', 0) + race.get('hawaiian', 0) + race.get('two_or_more', 0))
            
            ages = dist.age_sex_distribution.get('age_brackets', {})
            new_row['1'] = str(ages.get('0_to_4', 0))
            new_row['2'] = str(ages.get('5_to_9', 0))
            new_row['3'] = str(ages.get('10_to_14', 0))
            new_row['4'] = str(ages.get('15_to_17', 0) + (ages.get('18_to_24', 0) * (2/7)))
            new_row['5'] = str(ages.get('18_to_24', 0) * (5/7))
            new_row['6'] = str(ages.get('25_to_34', 0) / 2)
            new_row['7'] = str(ages.get('25_to_34', 0) / 2)
            new_row['8'] = str(ages.get('35_to_44', 0) / 2)
            new_row['9'] = str(ages.get('35_to_44', 0) / 2)
            new_row['10'] = str(ages.get('45_to_54', 0) / 2)
            new_row['11'] = str(ages.get('45_to_54', 0) / 2)
            new_row['12'] = str(ages.get('55_to_64', 0) / 2)
            new_row['13'] = str(ages.get('55_to_64', 0) / 2)
            new_row['14'] = str(ages.get('65_to_74', 0) / 2)
            new_row['15'] = str(ages.get('65_to_74', 0) / 2)
            new_row['16'] = str(ages.get('75_to_84', 0) / 2)
            new_row['17'] = str(ages.get('75_to_84', 0) / 2)
            new_row['18'] = str(ages.get('85_plus', 0))
            
            inc = dist.income_distribution
            new_row['00..10'] = str(inc.get('less_than_10k', 0))
            new_row['10..15'] = str(inc.get('10k_to_14k', 0))
            new_row['15..25'] = str(inc.get('15k_to_24k', 0))
            new_row['25..35'] = str(inc.get('25k_to_34k', 0))
            new_row['35..50'] = str(inc.get('35k_to_49k', 0))
            new_row['50..75'] = str(inc.get('50k_to_74k', 0))
            new_row['75..100'] = str(inc.get('75k_to_99k', 0))
            new_row['100..150'] = str(inc.get('100k_to_149k', 0))
            new_row['150..200'] = str(inc.get('150k_to_199k', 0))
            new_row['200..999'] = str(inc.get('200k_plus', 0))
            
            edu = dist.education_distribution
            new_row['LESS_THAN_HS'] = str(edu.get('less_than_highschool', 0))
            new_row['HS_DEGREE'] = str(edu.get('highschool_or_ged', 0))
            new_row['SOME_COLLEGE'] = str(edu.get('some_college', 0))
            new_row['BS_DEGREE'] = str(edu.get('bachelors', 0) + edu.get('advanced_degree', 0))
            
            # Remove any existing row for this exact NAME and STNAME so we don't duplicate
            rows = [r for r in rows if not (r['STNAME'] == 'Indiana' and r['NAME'] == new_row['NAME'])]
            rows.append(new_row)
            updated_count += 1
                    
        # Write back to CSV
        with open(demographics_csv, mode='w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames or [])
            writer.writeheader()
            writer.writerows(rows)
            
        self.stdout.write(self.style.SUCCESS(f"Successfully updated {updated_count} location rows in Synthea's demographics.csv"))  # type: ignore[attr-defined]
