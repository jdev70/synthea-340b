import sys
from django.core.management.base import BaseCommand
from django.db.models import Sum
from apps.demographics.models import ACSRawValue, SyntheaDemographicDistribution

class Command(BaseCommand):
    help = "Derives normalized Synthea demographic distributions from raw ACS counts"

    def handle(self, *args, **options):
        vintage_year = 2024
        
        # Get all distinct geoids
        geoids = ACSRawValue.objects.filter(vintage_year=vintage_year).values_list('geoid', flat=True).distinct()  # type: ignore[attr-defined]
        
        self.stdout.write(f"Found {geoids.count()} distinct geoids for vintage {vintage_year}.")
        
        distributions_to_create = []
        
        self.stdout.write("Loading raw values into memory...")
        # Fetch all variables since we only imported what we need
        raw_values = ACSRawValue.objects.filter(  # type: ignore[attr-defined]
            vintage_year=vintage_year
        ).select_related('variable')
        
        data_by_geoid = {}
        for rv in raw_values:
            if rv.geoid not in data_by_geoid:
                data_by_geoid[rv.geoid] = {}
            data_by_geoid[rv.geoid][rv.variable.variable_code] = rv.estimate or 0.0
            
        self.stdout.write("Calculating distributions...")
        for geoid, var_dict in data_by_geoid.items():
            # 1. Gender Distribution
            gender_total = var_dict.get("B01001_001E", 0)
            age_sex_distribution = {}
            if gender_total > 0:
                age_sex_distribution = {
                    "male": var_dict.get("B01001_002E", 0) / gender_total,
                    "female": var_dict.get("B01001_026E", 0) / gender_total
                }
                
            # 2. Race Distribution
            race_total = var_dict.get("B02001_001E", 0)
            race_distribution = {}
            if race_total > 0:
                race_distribution = {
                    "white": var_dict.get("B02001_002E", 0) / race_total,
                    "black": var_dict.get("B02001_003E", 0) / race_total,
                    "native": var_dict.get("B02001_004E", 0) / race_total,
                    "asian": var_dict.get("B02001_005E", 0) / race_total,
                    "hawaiian": var_dict.get("B02001_006E", 0) / race_total,
                    "other": var_dict.get("B02001_007E", 0) / race_total,
                    "two_or_more": var_dict.get("B02001_008E", 0) / race_total
                }
                
            # 3. Ethnicity Distribution
            ethnicity_total = var_dict.get("B03002_001E", 0)
            ethnicity_distribution = {}
            if ethnicity_total > 0:
                ethnicity_distribution = {
                    "non_hispanic": var_dict.get("B03002_002E", 0) / ethnicity_total,
                    "hispanic": var_dict.get("B03002_012E", 0) / ethnicity_total
                }
                
            # 4. Age Distribution
            age_distribution = {}
            if gender_total > 0:
                age_distribution = {
                    "0_to_4": (var_dict.get("B01001_003E", 0) + var_dict.get("B01001_027E", 0)) / gender_total,
                    "5_to_9": (var_dict.get("B01001_004E", 0) + var_dict.get("B01001_028E", 0)) / gender_total,
                    "10_to_14": (var_dict.get("B01001_005E", 0) + var_dict.get("B01001_029E", 0)) / gender_total,
                    "15_to_17": (var_dict.get("B01001_006E", 0) + var_dict.get("B01001_030E", 0)) / gender_total,
                    "18_to_24": sum(var_dict.get(f"B01001_{i:03d}E", 0) for i in [7,8,9,10,31,32,33,34]) / gender_total,
                    "25_to_34": sum(var_dict.get(f"B01001_{i:03d}E", 0) for i in [11,12,35,36]) / gender_total,
                    "35_to_44": sum(var_dict.get(f"B01001_{i:03d}E", 0) for i in [13,14,37,38]) / gender_total,
                    "45_to_54": sum(var_dict.get(f"B01001_{i:03d}E", 0) for i in [15,16,39,40]) / gender_total,
                    "55_to_64": sum(var_dict.get(f"B01001_{i:03d}E", 0) for i in [17,18,19,41,42,43]) / gender_total,
                    "65_to_74": sum(var_dict.get(f"B01001_{i:03d}E", 0) for i in [20,21,22,44,45,46]) / gender_total,
                    "75_to_84": sum(var_dict.get(f"B01001_{i:03d}E", 0) for i in [23,24,47,48]) / gender_total,
                    "85_plus": (var_dict.get("B01001_025E", 0) + var_dict.get("B01001_049E", 0)) / gender_total,
                }
                # also inject it into age_sex_distribution for easy access
                age_sex_distribution["age_brackets"] = age_distribution
                
            # 5. Income Distribution (B19001)
            income_total = var_dict.get("B19001_001E", 0)
            income_distribution = {}
            if income_total > 0:
                income_distribution = {
                    "less_than_10k": var_dict.get("B19001_002E", 0) / income_total,
                    "10k_to_14k": var_dict.get("B19001_003E", 0) / income_total,
                    "15k_to_24k": (var_dict.get("B19001_004E", 0) + var_dict.get("B19001_005E", 0)) / income_total,
                    "25k_to_34k": (var_dict.get("B19001_006E", 0) + var_dict.get("B19001_007E", 0)) / income_total,
                    "35k_to_49k": sum(var_dict.get(f"B19001_{i:03d}E", 0) for i in [8,9,10]) / income_total,
                    "50k_to_74k": sum(var_dict.get(f"B19001_{i:03d}E", 0) for i in [11,12]) / income_total,
                    "75k_to_99k": var_dict.get("B19001_013E", 0) / income_total,
                    "100k_to_149k": sum(var_dict.get(f"B19001_{i:03d}E", 0) for i in [14,15]) / income_total,
                    "150k_to_199k": var_dict.get("B19001_016E", 0) / income_total,
                    "200k_plus": var_dict.get("B19001_017E", 0) / income_total,
                }

            # 6. Education Distribution (B15003)
            education_total = var_dict.get("B15003_001E", 0)
            education_distribution = {}
            if education_total > 0:
                education_distribution = {
                    "less_than_highschool": sum(var_dict.get(f"B15003_{i:03d}E", 0) for i in range(2, 17)) / education_total,
                    "highschool_or_ged": (var_dict.get("B15003_017E", 0) + var_dict.get("B15003_018E", 0)) / education_total,
                    "some_college": (var_dict.get("B15003_019E", 0) + var_dict.get("B15003_020E", 0) + var_dict.get("B15003_021E", 0)) / education_total,
                    "bachelors": var_dict.get("B15003_022E", 0) / education_total,
                    "advanced_degree": (var_dict.get("B15003_023E", 0) + var_dict.get("B15003_024E", 0) + var_dict.get("B15003_025E", 0)) / education_total,
                }
                
            # 7. Employment Distribution (B23025)
            employment_total = var_dict.get("B23025_001E", 0)
            employment_distribution = {}
            if employment_total > 0:
                employment_distribution = {
                    "employed": (var_dict.get("B23025_004E", 0) + var_dict.get("B23025_006E", 0)) / employment_total,
                    "unemployed": var_dict.get("B23025_005E", 0) / employment_total,
                    "not_in_labor_force": var_dict.get("B23025_007E", 0) / employment_total,
                }
                
            # 8. Vehicles Distribution (B08201)
            vehicles_total = var_dict.get("B08201_001E", 0)
            vehicles_distribution = {}
            if vehicles_total > 0:
                no_vehicle = var_dict.get("B08201_002E", 0)
                vehicles_distribution = {
                    "no_vehicle": no_vehicle / vehicles_total,
                    "has_vehicle": (vehicles_total - no_vehicle) / vehicles_total,
                }
            
            distributions_to_create.append(
                SyntheaDemographicDistribution(
                    geoid=geoid,
                    vintage_year=vintage_year,
                    total_population=int(var_dict.get("B01001_001E", 0)),
                    age_sex_distribution=age_sex_distribution,
                    race_ethnicity_distribution={"race": race_distribution, "ethnicity": ethnicity_distribution},
                    income_distribution=income_distribution,
                    education_distribution=education_distribution,
                    employment_distribution=employment_distribution,
                    vehicles_distribution=vehicles_distribution,
                )
            )
            
        self.stdout.write("Saving distributions to database...")
        # Clear existing for this vintage to avoid conflicts if re-running
        SyntheaDemographicDistribution.objects.filter(vintage_year=vintage_year).delete()  # type: ignore[attr-defined]
        
        SyntheaDemographicDistribution.objects.bulk_create(  # type: ignore[attr-defined]
            distributions_to_create,
            batch_size=2000
        )
        
        self.stdout.write(self.style.SUCCESS(f"Successfully derived and saved {len(distributions_to_create)} distributions."))  # type: ignore[attr-defined]