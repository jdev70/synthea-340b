# Project Management Commands

Definitive reference for all Django management commands in the Synthea Enhanced / Marion Health Grant County simulation project.

> **All commands are run from the `backend/` directory with the `.venv` activated:**
> ```powershell
> cd backend
> ..\.venv\Scripts\Activate.ps1
> python manage.py <command> [options]
> ```

---

## Table of Contents

1. [Standard Django Commands](#1-standard-django-commands)
2. [Geography](#2-geography)
3. [Demographics (ACS)](#3-demographics-acs)
4. [Health Statistics](#4-health-statistics)
5. [Providers (Marion Health)](#5-providers-marion-health)
6. [Synthea Engine](#6-synthea-engine)
7. [Patients](#7-patients)
8. [Terminology](#8-terminology)
9. [Full Pipeline Execution Order](#9-full-pipeline-execution-order)

---

## 1. Standard Django Commands

These are built-in Django commands used as part of the project pipeline.

### `migrate`

Applies all pending database migrations.

```powershell
python manage.py migrate
```

**Use case:** Run once on a fresh database, or after pulling new code that adds model changes.  
**No custom arguments.** Runs the standard Django migration framework.

---

### `createsuperuser`

Creates a Django admin superuser account.

```powershell
python manage.py createsuperuser
```

**Use case:** Required to access the Django admin interface at `/admin/`.

---

## 2. Geography

### `import_tiger_geographies`

**App:** `geography`

Imports 2024 Census TIGER/Line shapefiles into PostGIS. Loads Counties, Tracts, Block Groups, Places, and ZCTAs for the 9 target Indiana counties, then builds area-weighted intersection tables (block group → ZCTA, ZCTA → county).

**Required data:** TIGER ZIP files must exist in `data/raw/geography/tiger/2024/` before running. See `data/` directory for expected filenames.

```powershell
python manage.py import_tiger_geographies
python manage.py import_tiger_geographies --vintage 2023
python manage.py import_tiger_geographies --raw-dir C:\path\to\tiger\zips
python manage.py import_tiger_geographies --skip-intersections
```

| Flag | Type | Default | Description |
|---|---|---|---|
| `--vintage` | int | `2024` | Census vintage year to tag imported records with |
| `--raw-dir` | path | `data/raw/geography/tiger/<vintage>/` | Directory containing TIGER ZIP files |
| `--skip-intersections` | flag | off | Load geometry records but skip building the area-weighted `GeoIntersection` tables |

**Output:** Counties, Tracts, Block Groups, Places, ZCTAs, and GeoIntersection rows committed to the database in a single transaction. All existing records for the specified vintage are deleted before re-import (idempotent).

**Prerequisite:** None (first step after `migrate`).

---

### `validate_geography`

**App:** `geography`

Validates the imported geography against expected target counties, checks for orphaned tracts/block groups, invalid geometries, and confirms intersection tables were built.

```powershell
python manage.py validate_geography
python manage.py validate_geography --vintage 2023
```

| Flag | Type | Default | Description |
|---|---|---|---|
| `--vintage` | int | `2024` | Vintage year to validate |

**Output:** Summary counts for each layer and PASS/FAIL status. Raises `CommandError` and exits non-zero if any check fails.

**Prerequisite:** `import_tiger_geographies`

---

### `load_address_points`

**App:** `geography`

Synthesises real address points for target counties by interpolating house numbers along TIGER/Line Address Feature (ADDRFEAT) road edges. Points are placed 15 m perpendicular to the road centreline on the correct (left/right) side. City names are resolved from Place polygon containment.

**Required data:** TIGER ADDRFEAT ZIP files (`tl_2024_<geoid>_addrfeat.zip`) in `data/raw/addresses/tiger_addrfeat/`. Pass `--auto-download` to fetch them automatically.

```powershell
# Default: Grant County only
python manage.py load_address_points

# Process a specific county
python manage.py load_address_points --county-geoid 18053

# Process all 9 target counties
python manage.py load_address_points --county-geoid all

# Download missing ZIPs and clear existing rows before loading
python manage.py load_address_points --county-geoid all --auto-download --clear

# Custom ZIP directory
python manage.py load_address_points --raw-dir D:\data\addrfeat
```

| Flag | Type | Default | Description |
|---|---|---|---|
| `--county-geoid` | string | `18053` (Grant County) | County FIPS to process. Pass `all` for all 9 target counties |
| `--raw-dir` | path | `data/raw/addresses/tiger_addrfeat/` | Directory containing ADDRFEAT ZIP files |
| `--auto-download` | flag | off | Automatically download missing ADDRFEAT ZIPs from the Census Bureau |
| `--batch-size` | int | `2000` | Bulk-create batch size for DB inserts |
| `--clear` | flag | off | Delete **all** existing `AddressPoint` rows before loading |

**Target counties and download URLs:**

| County | FIPS | URL |
|---|---|---|
| Blackford | 18009 | `https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18009_addrfeat.zip` |
| Delaware | 18035 | `https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18035_addrfeat.zip` |
| Grant | 18053 | `https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18053_addrfeat.zip` |
| Howard | 18067 | `https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18067_addrfeat.zip` |
| Huntington | 18069 | `https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18069_addrfeat.zip` |
| Miami | 18103 | `https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18103_addrfeat.zip` |
| Tipton | 18159 | `https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18159_addrfeat.zip` |
| Wabash | 18169 | `https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18169_addrfeat.zip` |
| Wells | 18179 | `https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18179_addrfeat.zip` |

**Prerequisite:** `import_tiger_geographies` (Place polygons must exist for city lookup).

---

### `tailor_synthea_geography`

**App:** `geography`

Updates the three Synthea geography CSV files in `synthea/src/main/resources/geography/` to restrict Synthea to exactly the target ZCTAs and counties:

- **`zipcodes.csv`** — filtered to target ZCTAs; `NAME` column updated to the real city/town name resolved from Place polygon containment.
- **`fipscodes.csv`** — filtered to target ZCTAs.
- **`demographics.csv`** — filtered to the 9 Indiana target counties.

```powershell
python manage.py tailor_synthea_geography
```

**No custom arguments.** Reads ZCTA, County, and Place records from the database.

**Prerequisite:** `import_tiger_geographies`, `export_synthea_demographics`

---

## 3. Demographics (ACS)

### `import_acs_data`

**App:** `demographics`

Imports 2024 ACS 5-year estimates from the US Census API for 11 core demographic/socioeconomic tables, at county, tract, and block-group level for all Indiana counties. Populates `ACSTable`, `ACSVariable`, and `ACSRawValue` models.

**Required environment variable:** `US_CENSUS_API_KEY`

**Tables fetched:**

| Code | Description |
|---|---|
| B01001 | Age by sex |
| B02001 | Race |
| B03002 | Hispanic or Latino origin by race |
| B19001 | Household income |
| B17001 | Poverty |
| B15003 | Educational attainment |
| B27010 | Health insurance by age/sex |
| B23025 | Employment status |
| B08301 | Commute mode |
| B08201 | Vehicles available |
| B18101 | Disability |

```powershell
python manage.py import_acs_data
```

**No custom arguments.** Vintage year is hard-coded to `2024`. Uses `ignore_conflicts=True` on bulk creates (safe to re-run).

**Prerequisite:** `import_tiger_geographies` (county list must exist), `US_CENSUS_API_KEY` set in environment.

---

### `import_acs_demographics`

**App:** `demographics`

**Note:** This is an earlier, simpler command that imports only `B01001_001E` (total population) and `B19013_001E` (median household income) at block-group level for the 9 target counties, storing results in `SyntheaDemographicDistribution`. It uses the `ACSClient` utility and targets ACS vintage 2022.

Use `import_acs_data` + `derive_synthea_demographics` for the full, current pipeline. This command is retained for legacy/debugging purposes.

**Required setting:** `CENSUS_API_KEY` in Django settings.

```powershell
python manage.py import_acs_demographics
```

**No custom arguments.**

**Prerequisite:** `import_tiger_geographies`

---

### `derive_synthea_demographics`

**App:** `demographics`

Reads all `ACSRawValue` records for vintage year 2024 and computes normalised distributions (proportions summing to 1.0) for 8 demographic dimensions per GEOID. Writes results to the `SyntheaDemographicDistribution` table. Clears existing rows for vintage 2024 before writing (idempotent).

**Distributions computed:**

- Gender (male/female)
- Race (white, black, native, asian, hawaiian, other, two_or_more)
- Ethnicity (non-hispanic, hispanic)
- Age brackets (12 bands from 0–4 through 85+)
- Household income (10 bands from <$10k through $200k+)
- Educational attainment (5 levels)
- Employment status (employed, unemployed, not in labor force)
- Vehicle availability (no vehicle, has vehicle)

```powershell
python manage.py derive_synthea_demographics
```

**No custom arguments.** Vintage year is hard-coded to `2024`.

**Prerequisite:** `import_acs_data`

---

### `export_synthea_demographics`

**App:** `demographics`

Reads `SyntheaDemographicDistribution` records and writes/updates the corresponding rows in Synthea's `demographics.csv` (`synthea/src/main/resources/geography/demographics.csv`). For each target county, creates a row named `"<County Name> County"` under `STNAME=Indiana`, replacing any existing row of the same name. All other rows in the file are preserved.

```powershell
python manage.py export_synthea_demographics
```

**No custom arguments.** Reads/writes Synthea's demographics CSV directly.

**Prerequisite:** `derive_synthea_demographics`

---

## 4. Health Statistics

### `import_cdc_places`

**App:** `healthstats`

Fetches CDC PLACES 2024 health measure data from the Socrata API for Indiana target counties, tracts, and ZCTAs. Stores results in `PlacesMeasure` and `PlacesDataValue`. Values are converted from percentage (e.g. `15.4`) to decimal fraction (`0.154`) on import.

**Priority measures imported:**

| Measure ID | Description | Category |
|---|---|---|
| DIABETES | Diabetes | Health Outcomes |
| BPHIGH | High Blood Pressure | Health Outcomes |
| OBESITY | Obesity | Health Outcomes |
| CSMOKING | Current Smoking | Unhealthy Behaviors |
| DEPRESSION | Depression | Health Outcomes |
| MHLTH | Poor Mental Health | Health Outcomes |
| PHLTH | Poor Physical Health | Health Outcomes |
| ACCESS2 | Lack of Health Insurance | Prevention |
| CHECKUP | Routine Checkup | Prevention |

```powershell
python manage.py import_cdc_places
```

**No custom arguments.** Clears existing values for vintage 2024 for target GEOIDs before bulk-inserting (idempotent).

**Data source:** `https://data.cdc.gov/resource/` (Socrata API, no auth required).

**Prerequisite:** `import_tiger_geographies` (target county/tract/ZCTA lists required).

---

### `import_cdc_opioid`

**App:** `healthstats`

Fetches provisional drug overdose death counts for Indiana from the CDC VSRR dataset (`gb4e-yj24`) via the Socrata API. Keeps the most recent 12-month period per county, converts counts to a per-population rate, and stores a `OPIOID_DEATH` measure value for each county, tract, and ZCTA. Tracts inherit their county's rate. ZCTAs receive the average rate across all target counties.

```powershell
python manage.py import_cdc_opioid
```

**No custom arguments.** Requires `SyntheaDemographicDistribution` county-level records to calculate rates. Clears existing OPIOID_DEATH values for vintage 2024 before inserting (idempotent).

**Prerequisite:** `import_tiger_geographies`, `derive_synthea_demographics`

---

## 5. Providers (Marion Health)

### `import_marion_health`

**App:** `providers`

Imports Marion Health facilities from `data/raw/hospitals.csv` and clinicians from `data/raw/marion_health_providers.csv`. Performs spatial lookups to link each facility to its County, Tract, and ZCTA. Uses `update_or_create` keyed on `name` (facilities) and `name + license_num` (providers) — safe to re-run.

```powershell
python manage.py import_marion_health
```

**No custom arguments.**

**Required files:**
- `data/raw/hospitals.csv` — columns: `name, address, city, state, zip, phone, lat, lon`
- `data/raw/marion_health_providers.csv` — columns: `Name, LicenseNum, Profession, LicenseType, Status`

**Prerequisite:** `import_tiger_geographies`

---

### `import_marion_health_clinicians`

**App:** `providers`

Imports clinicians from `data/raw/marion_health_providers.csv` and attempts to link each to a `Facility` based on ZIP code matching. Handles the irregular header format of the source file. Uses `get_or_create` keyed on `name + license_num`.

```powershell
python manage.py import_marion_health_clinicians
```

**No custom arguments.**

**ZIP → Facility mapping:**

| ZIP | Mapped Facility |
|---|---|
| 46952 (Marion) | Marion Health – MGH Campus |
| 46933 (Gas City) | Marion Health – East Campus |
| 46989 (Upland) | Family Medicine Center – Upland |
| 46986 (Swayzee) | Family Medicine Center – Swayzee |
| 46928 (Fairmount) | Fairmount Medical Associates |
| 46919 (Converse) | Family Medicine Center – Converse |
| 46953 (Marion South) | Family Medicine Center – South |

**Prerequisite:** `import_marion_health` (Facility records must exist).

---

### `patch_geoms`

**App:** `providers`

Patches `Facility` records that are missing a `geom` value by assigning hard-coded approximate coordinates based on address/city keywords. After assigning coordinates, re-runs spatial intersections to populate the County, Tract, and ZCTA foreign keys.

**Hard-coded fallback coordinates:**

| Location key | Approximate coordinates |
|---|---|
| Address contains "Bella" | lon=-85.675, lat=40.530 |
| City "Gas City" or address "Kay Bee" | lon=-85.590, lat=40.485 |
| Address contains "Theatre" | lon=-85.670, lat=40.560 |
| All others | lon=-85.675, lat=40.530 (Marion Bella default) |

```powershell
python manage.py patch_geoms
```

**No custom arguments.**

**Prerequisite:** `import_marion_health` or `import_marion_health_clinicians`

---

### `export_synthea_providers`

**App:** `providers`

Exports all `Facility` and `Provider` records from the database to:
- `data/raw/hospitals.csv` — Synthea-compatible hospital/organization file
- `data/raw/providers.csv` — Synthea-compatible provider/clinician file

Specialty mapping: Osteopathic → `OSTEOPATHIC MEDICINE`, Physician Assistant → `PHYSICIAN ASSISTANT`, all others → `GENERAL PRACTICE`.

```powershell
python manage.py export_synthea_providers
```

**No custom arguments.** Creates `data/raw/` if it does not exist.

**Prerequisite:** `import_marion_health`, `patch_geoms`

---

## 6. Synthea Engine

### `run_synthea_simulation`

**App:** `synthea_engine`

Invokes `synthea/run_synthea.bat` as a subprocess, targeting `Indiana "Grant County"`, and streams output to the console. Output CSVs are written to `synthea/output/grant_county/csv/`.

```powershell
python manage.py run_synthea_simulation
python manage.py run_synthea_simulation --population 5000
```

| Flag | Type | Default | Description |
|---|---|---|---|
| `--population` | int | `1000` | Number of synthetic patients to generate |

**Prerequisite:** `tailor_synthea_geography`, `export_synthea_demographics`, `export_synthea_providers`, `apply_sdoh_risk`, `apply_opioid_risk` (run risk scoring before simulation to patch JSON modules first)

---

### `apply_sdoh_risk`

**App:** `synthea_engine`

Two-phase command:

1. **Patches 5 Synthea JSON modules** to scale disease prevalence transitions to Grant County CDC PLACES rates. Multipliers are capped at `[0.5, 2.0]`. On first run, saves original module values to `_sdoh_originals.json` (subsequent runs always patch from the originals — idempotent).

   Modules patched:
   - `metabolic_syndrome_disease.json` (diabetes)
   - `hypertension.json` (hypertension)
   - `metabolic_syndrome_disease.json` (obesity)
   - `lung_cancer.json` / `copd.json` (smoking)
   - `depression_screening.json` (depression)

2. **Computes per-patient SDOH composite risk scores** (0–100) for every `SyntheticPatient` that has a block group, using ACS block-group-level indicators. Scores are upserted into `PatientRiskScore`.

   SDOH indicators scored (each contributes up to 20 points):
   - Poverty rate (ACS B17001)
   - Uninsured rate (ACS B27010)
   - Unemployment rate (ACS B23025)
   - No-vehicle rate (ACS B08201)
   - Low-education rate (ACS B15003, less than high school)

```powershell
python manage.py apply_sdoh_risk
```

**No custom arguments.** Target FIPS is hard-coded to Grant County (`18053`).

**Prerequisite:** `import_cdc_places`, `import_acs_data`, `import_synthea_output`

---

### `apply_opioid_risk`

**App:** `synthea_engine`

Two-phase command:

1. **Patches `synthea/src/main/resources/modules/opioid_addiction.json`** by scaling key transition probabilities using the Grant County opioid death rate relative to the national baseline (`0.00032`, ~32 per 100k). Multiplier is capped at `[0.5, 10.0]`.

   Transitions patched:
   - `Directed_Use` → `End_Prescription_Towards_Misuse`
   - `Misuse` → `Active_Addiction_Symptom_Onset`
   - `Directed_Use_Overdose_Encounter` → `Death`
   - `Misuse_Overdose_Encounter` → `Death`
   - `Addiction_Overdose_Encounter` → `Death`

2. **Computes per-patient opioid risk scores** (0–100) for every `SyntheticPatient`. Scores are upserted into `PatientRiskScore`.

   Score components (each up to 25 pts):
   - Area opioid death rate vs. national baseline (0–25 pts)
   - County smoking rate above national average (0 or 12.5 pts)
   - County depression rate above national average (0 or 12.5 pts)
   - Patient has an opioid-related SNOMED condition code (0 or 25 pts)
   - Patient has an opioid-related RxNorm medication code (0 or 25 pts)

```powershell
python manage.py apply_opioid_risk
```

**No custom arguments.** Target FIPS is hard-coded to Grant County (`18053`).

**Prerequisite:** `import_cdc_opioid`, `import_cdc_places`, `import_synthea_output`

---

## 7. Patients

### `import_synthea_output`

**App:** `patients`

Reads Synthea CSV output from `synthea/output/grant_county/csv/` and imports patients, encounters, conditions, medications, payers, payer transitions, claims, and claim transactions into the database.

**Import behaviour per entity:**

- **Patients** (`patients.csv`) — `update_or_create` on `synthea_id`. Performs spatial join to assign Block Group, Tract, County, and ZCTA. Replaces Synthea-generated addresses with real `AddressPoint` records using population-weighted random selection by Place (city). Falls back to Synthea addresses if `AddressPoint` table is empty.
- **Encounters** (`encounters.csv`) — `update_or_create` on `synthea_id`. Links to `Facility` and `Provider` by matching Synthea organization/provider UUIDs to names.
- **Conditions** (`conditions.csv`) — Deletes existing conditions for the current patient set, then bulk-inserts fresh.
- **Medications** (`medications.csv`) — Deletes existing medications for the current patient set, then bulk-inserts fresh.
- **Claims / ClaimTransactions** — Skipped when `--skip-claims` is used (recommended for large cohorts; use `import_claims_bulk` instead).

```powershell
python manage.py import_synthea_output
python manage.py import_synthea_output --skip-claims          # skip large financial CSVs
python manage.py import_synthea_output --since 2021-01-01     # filter encounters/conditions/medications to post-2021 activity
python manage.py import_synthea_output --skip-claims --since 2021-01-01
```

| Flag | Description |
|---|---|
| `--skip-claims` | Skip `claims.csv` and `claims_transactions.csv` — use `import_claims_bulk` instead for large cohorts |
| `--since YYYY-MM-DD` | Skip encounters before this date. Active conditions/medications (no STOP date) are always imported regardless. |
| `--csv-dir <path>` | Override default CSV directory |

**Prerequisite:** `run_synthea_simulation`, `import_tiger_geographies`, `load_address_points` (optional but recommended for real addresses), `import_marion_health`

---

### `import_claims_bulk`

**App:** `patients`

High-throughput loader for `claims.csv` and `claims_transactions.csv` using PostgreSQL native `COPY` + `INSERT … SELECT`. Required for large cohorts where the Python row-by-row importer would be impractically slow (`claims_transactions.csv` is 65.5 GB at full population scale).

**Strategy:**
1. PostgreSQL `COPY FROM STDIN` → temporary staging table (no FK constraints, raw text types)
2. `INSERT … SELECT … JOIN` resolves all Synthea UUIDs to Django integer PKs in one SQL operation
3. `ON CONFLICT (synthea_id) DO NOTHING` — idempotent

```powershell
python manage.py import_claims_bulk
python manage.py import_claims_bulk --clear                   # truncate before loading (re-run)
python manage.py import_claims_bulk --skip-transactions       # load claims.csv only
python manage.py import_claims_bulk --csv-dir /custom/path
```

| Flag | Description |
|---|---|
| `--clear` | Truncate `patients_claimtransaction` and `patients_claim` before loading |
| `--skip-transactions` | Load `claims.csv` only; skip `claims_transactions.csv` |
| `--csv-dir <path>` | Override default CSV directory |

**Estimated runtime (78k-patient cohort):**
- `claims.csv` (6.1 GB): ~2–5 minutes
- `claims_transactions.csv` (65.5 GB): ~30–90 minutes

After loading, refresh `mv_claim_financials`:
```powershell
python manage.py shell -c "
from django.db import connection
with connection.cursor() as c:
    c.execute('REFRESH MATERIALIZED VIEW CONCURRENTLY mv_claim_financials;')
print('Done.')
"
```

**Prerequisite:** `import_synthea_output` (patients, payers, and encounters must exist)

---

### `import_clinical_bulk`

**App:** `patients`

High-throughput loader for the 7 remaining Synthea CSV files not handled by `import_synthea_output`. Uses the same PostgreSQL `COPY` + `INSERT … SELECT` strategy as `import_claims_bulk`.

**Files loaded:**

| Dataset name | CSV file | Table | Size (78k cohort) |
|---|---|---|---|
| `allergies` | `allergies.csv` | `patients_allergy` | 12 MB |
| `careplans` | `careplans.csv` | `patients_careplan` | 74 MB |
| `devices` | `devices.csv` | `patients_device` | 188 MB |
| `immunizations` | `immunizations.csv` | `patients_immunization` | 279 MB |
| `supplies` | `supplies.csv` | `patients_supply` | 552 MB |
| `imaging_studies` | `imaging_studies.csv` | `patients_imagingstudy` | 3.2 GB |
| `observations` | `observations.csv` | `patients_observation` | **24.3 GB** |

```powershell
python manage.py import_clinical_bulk                         # all 7 files
python manage.py import_clinical_bulk --skip observations     # skip 24 GB file
python manage.py import_clinical_bulk --only observations     # run separately
python manage.py import_clinical_bulk --only allergies careplans immunizations
python manage.py import_clinical_bulk --clear                 # truncate all target tables first
python manage.py import_clinical_bulk --csv-dir /custom/path
```

| Flag | Description |
|---|---|
| `--clear` | Truncate all target clinical tables before loading |
| `--skip NAME [NAME …]` | Skip one or more datasets by short name |
| `--only NAME [NAME …]` | Load only the named datasets |
| `--csv-dir <path>` | Override default CSV directory |

**Recommended run order** (load small files first, then observations separately):
```powershell
python manage.py import_clinical_bulk --skip observations
python manage.py import_clinical_bulk --only observations
```

**Prerequisite:** `import_synthea_output` (patients and encounters must exist)

---

### `validate_cohort`

**App:** `patients`

Comprehensive cohort quality report. Validates the synthetic population against real-world benchmarks:

- **ACS 2024 demographics** (Grant County block groups, FIPS 18053) — PASS if synthetic share within ±5 percentage points of ACS target.
- **CDC PLACES 2024** county-level health measures — PASS if synthetic prevalence within ±8 percentage points of PLACES target.
- **Internal data quality** — geography linkage coverage, encounter linkage rates, risk score coverage.

**Report sections:**

1. Cohort basics (total, alive/deceased, Grant County assignment, block group / ZCTA coverage)
2. City distribution
3. Demographics vs ACS (gender, race, ethnicity)
4. Clinical prevalence vs CDC PLACES (diabetes, hypertension, obesity, smoking, depression)
5. Opioid clinical flags (condition codes, Rx codes, either)
6. Risk score distribution (SDOH and opioid score min/max/mean/std, high-risk counts)
7. Encounter quality (total, avg/patient, facility/provider linkage, class breakdown)
8. SDoH encounter reasons
9. Top 15 conditions
10. Top 10 medications

```powershell
python manage.py validate_cohort
```

**No custom arguments.**

**Prerequisite:** `import_synthea_output`, `apply_sdoh_risk`, `apply_opioid_risk`, `import_cdc_places`, `import_cdc_opioid`, `import_acs_data`

---

## 8. Terminology

### `import_nucc`

**App:** `terminology`

Imports the NUCC Health Care Provider Taxonomy (v25.1) into `NuccTaxonomy`. Uses `update_or_create` keyed on `code` — safe to re-run.

**Required file:** `data/raw/nucc/nucc_taxonomy_251.csv`

```powershell
python manage.py import_nucc
python manage.py import_nucc --clear
```

| Flag | Type | Default | Description |
|---|---|---|---|
| `--clear` | flag | off | Delete all existing `NuccTaxonomy` rows before importing |

---

### `import_ndc`

**App:** `terminology`

Imports the FDA NDC Directory from pipe-delimited flat files into `NdcProduct` and `NdcPackage`. Uses `update_or_create` keyed on `product_id` and `ndc_package_code` respectively. Packages referencing an absent product are skipped with a count reported.

**Required files:**
- `data/raw/ndc_directory/product.txt` (TAB-delimited, header on line 1)
- `data/raw/ndc_directory/package.txt` (TAB-delimited, header on line 1)

```powershell
python manage.py import_ndc
python manage.py import_ndc --clear
```

| Flag | Type | Default | Description |
|---|---|---|---|
| `--clear` | flag | off | Delete all existing `NdcPackage` and `NdcProduct` rows before importing (packages deleted first to respect FK) |

---

### `import_snomed`

**App:** `terminology`

Fetches SNOMED CT preferred terms and semantic tags for locally referenced codes (from `Condition` and `Encounter` tables) via the NIH UMLS REST API. Only fetches codes not already present in the `SnomedConcept` table.

**Required environment variable:** `NIH_API_KEY` — obtain a free API key from [https://uts.nlm.nih.gov/uts/signup-login](https://uts.nlm.nih.gov/uts/signup-login).

```powershell
python manage.py import_snomed
python manage.py import_snomed --codes 73211009,44054006
python manage.py import_snomed --clear
```

| Flag | Type | Default | Description |
|---|---|---|---|
| `--codes` | string | (all in Condition + Encounter tables) | Comma-separated SNOMED codes to import; skips auto-collection from DB |
| `--clear` | flag | off | Delete all existing `SnomedConcept` rows before importing |

**API rate limit:** 0.1 s pause between requests (≤10 req/s, well within NLM limits).

**Prerequisite:** `import_synthea_output` (Condition and Encounter tables must be populated).

---

### `import_rxnorm`

**App:** `terminology`

Fetches RxNorm concept names and term types (TTY) for locally referenced medication codes (from `Medication` table) via the NIH NLM RxNorm REST API. Only fetches codes not already present in the `RxNormConcept` table. No API key required — RxNorm REST is freely accessible.

```powershell
python manage.py import_rxnorm
python manage.py import_rxnorm --rxcuis 1049502,1049543
python manage.py import_rxnorm --clear
```

| Flag | Type | Default | Description |
|---|---|---|---|
| `--rxcuis` | string | (all in Medication table) | Comma-separated RxCUI codes to import; skips auto-collection from DB |
| `--clear` | flag | off | Delete all existing `RxNormConcept` rows before importing |

**API rate limit:** 0.1 s pause between requests (polite rate for public RxNorm REST API).

**Prerequisite:** `import_synthea_output` (Medication table must be populated).

---

## 9. Regional Comparative Analytics

### `build_regional_views`

**App:** `analytics`

Creates two PostgreSQL materialized views that surface all 9 target counties as a comparative dataset. Draws exclusively from already-populated tables — no synthetic patient cohorts are required for the surrounding counties.

**Views created:**

| View | Purpose |
|---|---|
| `mv_county_health_profile` | One row per county — CDC PLACES measures (9 indicators), ACS SDOH rates, population, cohort patient count and avg risk scores |
| `mv_county_geojson` | Same data with `ST_AsGeoJSON(geom)` embedded for Mapbox GL FeatureCollection rendering |
| `mv_regional_health_comparison` | Long-format table (9 counties × 15 measures = 135 rows) with `county_value`, `national_ref`, `delta_vs_national`, `grant_value`, `delta_vs_grant`, and `burden_rank` — Tableau datasource for `07_regional_health_comparison.html` |

```powershell
python manage.py build_regional_views
python manage.py build_regional_views --refresh   # fast REFRESH CONCURRENTLY after data changes
python manage.py build_regional_views --drop      # DROP + recreate from scratch
```

| Flag | Description |
|---|---|
| `--refresh` | `REFRESH MATERIALIZED VIEW CONCURRENTLY` (requires existing views with data) |
| `--drop` | Drop both views and recreate; use after schema changes |

**API endpoints exposed after running:**

| Endpoint | Format | Purpose |
|---|---|---|
| `GET /api/analytics/county-profiles/` | JSON / CSV | 9-county comparative table; Tableau-compatible |
| `GET /api/analytics/county-geojson/` | GeoJSON FeatureCollection | Duplicate of geography endpoint; convenience alias |
| `GET /api/geography/counties/geojson/` | GeoJSON FeatureCollection | Mapbox GL source — all 9 county polygons with health-stat properties |

**Mapbox GL usage:**

```js
map.addSource('counties', {
    type: 'geojson',
    data: 'http://localhost:8000/api/geography/counties/geojson/'
});
map.addLayer({
    id: 'county-fill',
    type: 'fill',
    source: 'counties',
    paint: {
        'fill-color': [
            'interpolate', ['linear'],
            ['get', 'diabetes_pct'],
            8, '#ffffcc', 20, '#fd8d3c', 35, '#800026'
        ],
        'fill-opacity': 0.7
    }
});
```

**Prerequisite:** `import_tiger_geographies`, `import_acs_data`, `derive_synthea_demographics`, `import_cdc_places`, `import_cdc_opioid`

**Idempotency:** `CREATE MATERIALIZED VIEW IF NOT EXISTS` — safe to re-run. Use `--drop` to force full rebuild.

---

## 10. Full Pipeline Execution Order

Run from `backend/` with `.venv` activated. Only required end-to-end when starting from a completely clean database.

```powershell
# ─── Step 1: Schema ────────────────────────────────────────────────────────
python manage.py migrate

# ─── Step 2: Geography ─────────────────────────────────────────────────────
python manage.py import_tiger_geographies
python manage.py validate_geography
python manage.py load_address_points --county-geoid 18053 --auto-download
# Optional: load all 9 counties
# python manage.py load_address_points --county-geoid all --auto-download

# ─── Step 3: ACS Demographics ──────────────────────────────────────────────
python manage.py import_acs_data            # requires US_CENSUS_API_KEY
python manage.py derive_synthea_demographics
python manage.py export_synthea_demographics

# ─── Step 4: Health Statistics ─────────────────────────────────────────────
python manage.py import_cdc_places
python manage.py import_cdc_opioid

# ─── Step 5: Providers ─────────────────────────────────────────────────────
python manage.py import_marion_health
python manage.py import_marion_health_clinicians
python manage.py patch_geoms
python manage.py export_synthea_providers

# ─── Step 6: Synthea Pre-flight ────────────────────────────────────────────
python manage.py tailor_synthea_geography
python manage.py apply_sdoh_risk            # patch JSON modules BEFORE simulation
python manage.py apply_opioid_risk          # patch JSON modules BEFORE simulation

# ─── Step 7: Synthea Simulation ────────────────────────────────────────────
python manage.py run_synthea_simulation --population 1000

# ─── Step 8: Patient Import ────────────────────────────────────────────────
python manage.py import_synthea_output --skip-claims
python manage.py import_claims_bulk
python manage.py import_clinical_bulk --skip observations   # small clinical files
python manage.py import_clinical_bulk --only observations   # 24 GB — run separately

# ─── Step 9: Risk Scoring (post-import) ────────────────────────────────────
python manage.py apply_sdoh_risk            # re-run to score the imported patients
python manage.py apply_opioid_risk          # re-run to score the imported patients

# ─── Step 10: Validation ───────────────────────────────────────────────────
python manage.py validate_cohort

# ─── Step 11: Terminology ──────────────────────────────────────────────────
python manage.py import_nucc
python manage.py import_ndc
python manage.py import_snomed              # requires NIH_API_KEY
python manage.py import_rxnorm

# ─── Step 12: Analytics Views ──────────────────────────────────────────────
python manage.py build_analytics_views
python manage.py build_implementation_plan_views
python manage.py build_regional_views
```

### Environment Variables Required

| Variable | Used By | Where to Get |
|---|---|---|
| `US_CENSUS_API_KEY` | `import_acs_data` | [https://api.census.gov/data/key_signup.html](https://api.census.gov/data/key_signup.html) |
| `NIH_API_KEY` | `import_snomed` | [https://uts.nlm.nih.gov/uts/signup-login](https://uts.nlm.nih.gov/uts/signup-login) |

Set these in `backend/.env` or your shell before running the pipeline.

---

### Idempotency Notes

Most commands are safe to re-run:

| Command | Re-run behaviour |
|---|---|
| `import_tiger_geographies` | Deletes existing records for the vintage, then re-imports |
| `load_address_points` | Appends by default; use `--clear` to replace |
| `import_acs_data` | `ignore_conflicts=True` on bulk creates — no duplicates |
| `derive_synthea_demographics` | Deletes vintage 2024 rows, then re-derives |
| `export_synthea_demographics` | Replaces matching Indiana county rows in the CSV |
| `import_cdc_places` | Deletes vintage 2024 values for target GEOIDs, then re-inserts |
| `import_cdc_opioid` | Deletes vintage 2024 OPIOID_DEATH values, then re-inserts |
| `import_marion_health` | `update_or_create` — safe |
| `import_marion_health_clinicians` | `get_or_create` — safe |
| `import_synthea_output` | `update_or_create` for patients/encounters; **deletes and re-inserts** conditions/medications |
| `import_claims_bulk` | `ON CONFLICT (synthea_id) DO NOTHING` — safe to re-run; use `--clear` to replace |
| `import_clinical_bulk` | No unique key on most tables (allergies, devices, immunizations, supplies, observations) — use `--clear` to avoid duplicates on re-run; `careplans` and `imaging_studies` are `ON CONFLICT … DO NOTHING` |
| `apply_sdoh_risk` | Patches from original JSON snapshots; upserts risk scores |
| `apply_opioid_risk` | Rewrites opioid module; upserts risk scores |
| `import_nucc` | `update_or_create` — safe |
| `import_ndc` | `update_or_create` — safe |
| `import_snomed` | Skips already-present codes; use `--clear` to fully refresh |
| `import_rxnorm` | Skips already-present codes; use `--clear` to fully refresh |
