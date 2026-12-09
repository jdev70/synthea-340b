import os
import requests
from django.core.management.base import BaseCommand
from apps.geography.models import County
from apps.demographics.models import ACSTable, ACSVariable, ACSRawValue

# Selected core tables as specified in roadmap
TABLES_TO_FETCH = {
    "B01001": "Age by sex",
    "B02001": "Race",
    "B03002": "Hispanic or Latino origin by race",
    "B19001": "Household income",
    "B17001": "Poverty",
    "B15003": "Educational attainment",
    "B27010": "Health insurance by age/sex",
    "B23025": "Employment status",
    "B08301": "Commute mode",
    "B08201": "Vehicles available",
    "B18101": "Disability",
}

class Command(BaseCommand):
    help = "Imports 2024 ACS 5-year block-group, tract, and county detail tables from US Census API"

    def handle(self, *args, **options):
        api_key = os.getenv("US_CENSUS_API_KEY")
        if not api_key:
            self.stderr.write("Missing US_CENSUS_API_KEY in environment variables.")
            return

        vintage_year = 2024
        
        counties = County.objects.filter(statefp="18")  # type: ignore[attr-defined]
        if not counties.exists():
            self.stderr.write("No counties found in the geography app. Run import_tiger_geographies first.")
            return
            
        county_fips_list = list(counties.values_list('countyfp', flat=True))
        self.stdout.write(f"Targeting {len(county_fips_list)} counties in Indiana.")
        
        # 1. Fetch Variables Metadata
        self.stdout.write("Fetching ACS variables metadata...")
        vars_url = f"https://api.census.gov/data/{vintage_year}/acs/acs5/variables.json"
        resp = requests.get(vars_url)
        if resp.status_code != 200:
            self.stderr.write(f"Failed to fetch variables metadata: {resp.status_code}")
            return
        
        vars_data = resp.json().get('variables', {})
        
        # 2. Sync ACSTable and ACSVariable models
        for table_code, table_desc in TABLES_TO_FETCH.items():
            ACSTable.objects.get_or_create(name=table_code, defaults={"description": table_desc})  # type: ignore[attr-defined]
            
        self.stdout.write("Syncing ACSVariable models...")
        vars_to_create = []
        for var_code, var_info in vars_data.items():
            if "_" in var_code and var_code.endswith("E"):
                table_code = var_code.split("_")[0]
                if table_code in TABLES_TO_FETCH:
                    table_obj = ACSTable.objects.get(name=table_code)  # type: ignore[attr-defined]
                    label = var_info.get('label', '')
                    if not ACSVariable.objects.filter(variable_code=var_code).exists():  # type: ignore[attr-defined]
                        vars_to_create.append(
                            ACSVariable(
                                table=table_obj,
                                variable_code=var_code,
                                description=label[:512]
                            )
                        )
        
        if vars_to_create:
            ACSVariable.objects.bulk_create(vars_to_create, batch_size=1000)  # type: ignore[attr-defined]
            self.stdout.write(f"Created {len(vars_to_create)} new ACS variables.")
        else:
            self.stdout.write("ACS variables already up to date.")

        variable_map = {v.variable_code: v for v in ACSVariable.objects.all()}  # type: ignore[attr-defined]

        # 3. Fetch Data for each table and each level
        geographies = [
            ("county", "county:{county_fips}&in=state:18"),
            ("tract", "tract:*&in=state:18 county:{county_fips}"),
            ("block group", "block group:*&in=state:18 county:{county_fips} tract:*"),
        ]

        for table_code in TABLES_TO_FETCH.keys():
            self.stdout.write(f"Fetching data for table {table_code}...")
            
            for geo_name, geo_query_template in geographies:
                for county_fips in county_fips_list:
                    geo_query = geo_query_template.format(county_fips=county_fips)
                    url = f"https://api.census.gov/data/{vintage_year}/acs/acs5?get=group({table_code})&for={geo_query}&key={api_key}"
                    
                    resp = requests.get(url)
                    if resp.status_code != 200:
                        self.stderr.write(f"Error fetching {table_code} for {geo_name} {county_fips}: {resp.status_code}")
                        continue
                        
                    try:
                        data = resp.json()
                    except Exception as e:
                        self.stderr.write(f"Failed to parse JSON for {table_code} {geo_name} {county_fips}. Response text: {resp.text[:200]}")
                        continue
                        
                    headers = data[0]
                    rows = data[1:]
                    
                    raw_values_to_create = []
                    
                    for row in rows:
                        row_dict = dict(zip(headers, row))
                        
                        state = row_dict.get('state', '18')
                        county = row_dict.get('county', '')
                        tract = row_dict.get('tract', '')
                        bg = row_dict.get('block group', '')
                        
                        if geo_name == "county":
                            geoid = f"{state}{county}"
                        elif geo_name == "tract":
                            geoid = f"{state}{county}{tract}"
                        else:  # "block group"
                            geoid = f"{state}{county}{tract}{bg}"
                            
                        for var_code in headers:
                            if var_code.endswith("E") and var_code.startswith(table_code):
                                estimate = row_dict.get(var_code)
                                if estimate is not None and estimate != 'null' and str(estimate).lstrip('-').isnumeric():
                                    estimate_val = float(estimate)
                                    
                                    moe_code = var_code[:-1] + "M"
                                    moe = row_dict.get(moe_code)
                                    moe_val = float(moe) if moe and moe != 'null' and str(moe).lstrip('-').isnumeric() else None
                                    
                                    var_obj = variable_map.get(var_code)
                                    if var_obj:
                                        raw_values_to_create.append(
                                            ACSRawValue(
                                                geoid=geoid,
                                                vintage_year=vintage_year,
                                                variable=var_obj,
                                                estimate=estimate_val,
                                                moe=moe_val
                                            )
                                        )
                    
                    if raw_values_to_create:
                        ACSRawValue.objects.bulk_create(  # type: ignore[attr-defined]
                            raw_values_to_create,
                            batch_size=2000,
                            ignore_conflicts=True
                        )

            self.stdout.write(self.style.SUCCESS(f"Finished {table_code}."))  # type: ignore[attr-defined]
            
        self.stdout.write(self.style.SUCCESS("ACS data import complete!"))  # type: ignore[attr-defined]