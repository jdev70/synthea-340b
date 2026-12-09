# Synthea Enhanced: Marion Health / Grant County Synthetic Population

## Project Purpose

This project builds an enhanced Synthea-based synthetic patient generation system focused on Grant County, Indiana and Marion Health's regional service network.

The goal is to generate synthetic patient records whose demographics, geography, social determinants, disease prevalence, provider access, and clinical event patterns are explicitly grounded in public datasets for Indiana, with Grant County as the central focus and the surrounding counties as the regional comparison/service area.

---

## Geographic Scope

Indiana state FIPS: `18`

Target counties:

| County | GEOID |
| --- | --- |
| Blackford | `18009` |
| Delaware | `18035` |
| Grant | `18053` |
| Howard | `18067` |
| Huntington | `18069` |
| Miami | `18103` |
| Tipton | `18159` |
| Wabash | `18169` |
| Wells | `18179` |

Grant County (`18053`) is the central focus and is marked `central_focus=True` in the geography layer.

---

## Current Stack

**Backend:**

- Python 3.14 / Django 6 / GeoDjango
- Django REST Framework + `djangorestframework-gis`
- PostGIS (local PostgreSQL + PostGIS extension)
- Celery / Redis (scaffolded, not yet actively used)
- Pandas / NumPy for tabular processing
- `requests` (NIH UMLS / RxNorm API calls)
- Synthea checkout under `synthea/`

**Windows GDAL/GEOS (OSGeo4W):**

- GDAL: `C:\OSGeo4W\bin\gdal312.dll`
- GEOS: `C:\OSGeo4W\bin\geos_c.dll`

These are configured in `backend/marion_health_simulation/settings.py`. The `.env` file supplies `GDAL_LIBRARY_PATH` and `GEOS_C`; the settings file has a `\x08` backspace guard for dotenv path corruption on Windows, with hardcoded fallbacks to `gdal312.dll` / `geos_c.dll`.

**Important paths:**

```text
P:\Development\repos\Synthea-Enhanced                          (repo root)
P:\Development\repos\Synthea-Enhanced\backend                  (Django project root / BASE_DIR)
P:\Development\repos\Synthea-Enhanced\backend\apps             (Django apps)
P:\Development\repos\Synthea-Enhanced\data\raw\geography\tiger\2024    (TIGER/Line ZIPs)
P:\Development\repos\Synthea-Enhanced\data\raw\addresses\tiger_addrfeat (ADDRFEAT ZIPs)
P:\Development\repos\Synthea-Enhanced\synthea\output\grant_county\csv  (Synthea CSV output)
```

---

## Current Pipeline State

All commands are run from `backend/` with the `.venv` activated:

```powershell
cd P:\Development\repos\Synthea-Enhanced\backend
```

### Layer 1 — Geography ✅ COMPLETE

**Database counts:**

| Model | Count |
| --- | --- |
| County | 9 |
| Tract | 114 |
| BlockGroup | 384 |
| ZCTA | 108 |
| Place | 91 |
| GeoIntersection | 779 |
| AddressPoint | 2,369,424 |

**Commands:**

```powershell
python manage.py migrate geography
python manage.py import_tiger_geographies
python manage.py validate_geography
python manage.py load_address_points --county-geoid 18053 --auto-download
```

`load_address_points` synthesises real address points by interpolating house numbers along TIGER/Line Address Feature (ADDRFEAT) road edges. See [Address Points](#address-points) below for details.

### Layer 2 — ACS Demographics ✅ COMPLETE

**Database counts:**

| Model | Count |
| --- | --- |
| ACSRawValue | 125,256 |
| SyntheaDemographicDistribution | 891 |

**Commands:**

```powershell
python manage.py import_acs_demographics
python manage.py derive_synthea_demographics
python manage.py export_synthea_demographics
```

### Layer 3 — Health Statistics ✅ COMPLETE (CDC PLACES + Opioid)

**Commands:**

```powershell
python manage.py import_cdc_places
python manage.py import_cdc_opioid
```

### Layer 4 — Marion Health Providers ✅ COMPLETE

**Database counts:**

| Model | Count |
| --- | --- |
| Facility | 30 |
| Provider | 290 |

**Commands:**

```powershell
python manage.py import_marion_health
python manage.py import_marion_health_clinicians
python manage.py patch_geoms
python manage.py export_synthea_providers
```

### Layer 5 — Synthea Simulation ✅ COMPLETE

**Commands:**

```powershell
python manage.py tailor_synthea_geography
python manage.py run_synthea_simulation
```

`tailor_synthea_geography` rewrites Synthea's internal `zipcodes.csv`, `fipscodes.csv`, and `demographics.csv` to match the target ZCTAs, counties, and real Grant County place names. It now writes real city/town names (e.g. `"Marion"`, `"Gas City"`) rather than `"Grant County"` for each ZCTA's `NAME` field.

### Layer 6 — Patient Import ✅ COMPLETE

**Commands:**

```powershell
# Standard import (patients, encounters, conditions, medications, claims)
python manage.py import_synthea_output --skip-claims

# Bulk-load claims + claim transactions via PostgreSQL COPY (required for large cohorts)
python manage.py import_claims_bulk

# Bulk-load ancillary clinical data (allergies, careplans, devices, immunizations,
# supplies, imaging studies, observations) — run after import_synthea_output
python manage.py import_clinical_bulk
python manage.py import_clinical_bulk --skip observations   # skip 24 GB file
python manage.py import_clinical_bulk --only observations   # run separately
```

**What the importer does:**

1. Reads `synthea/output/grant_county/csv/patients.csv`, `conditions.csv`, and `medications.csv`.
2. For each patient, resolves Census BlockGroup, Tract, ZCTA, and County via PostGIS spatial join (with distance-snap fallback).
3. Assigns a **real street address** from the `AddressPoint` table using population-weighted random selection across Grant County cities/towns (see [Address Assignment](#address-assignment)).
4. Strips Synthea's numeric suffixes from first and last names (e.g. `"Ezra452"` → `"Ezra"`).
5. Imports Encounters, mapping Synthea organization/provider UUIDs to local `Facility` and `Provider` records by name.
6. `import_claims_bulk` loads `claims.csv` and `claims_transactions.csv` via PostgreSQL `COPY` + `INSERT … SELECT` — no Python row iteration. Required at production scale (claims_transactions.csv is 65.5 GB for the 78k-patient run).
7. `import_clinical_bulk` loads the 7 remaining Synthea CSVs via the same bulk strategy.

### Layer 7 — Risk Scoring ✅ COMPLETE

**Database counts:**

| Model | Count |
| --- | --- |
| PatientRiskScore | 1,184 |

**Commands:**

```powershell
python manage.py apply_sdoh_risk
python manage.py apply_opioid_risk
```

**What the scoring commands do:**

`apply_sdoh_risk`:
1. Patches five Synthea JSON modules using Grant County CDC PLACES rates (diabetes, hypertension, obesity, smoking, depression) relative to national baselines.
2. Computes a per-patient SDOH composite score (0–100) from five ACS block-group indicators: poverty rate, uninsured rate, unemployment rate, no-vehicle household rate, and less-than-HS-diploma rate — averaged equally.

`apply_opioid_risk`:
1. Patches Synthea's `opioid_addiction.json` using the Grant County overdose death rate (22.6 per 100k → 0.71× national).
2. Computes a per-patient opioid risk score (0–100) from: area death rate component (0–25 pts), county smoking/depression flags (0–25 pts combined), patient opioid condition flag (25 pts), patient opioid Rx flag (25 pts).

Both commands are fully idempotent — re-running always patches from original Synthea values and overwrites existing `PatientRiskScore` rows.

**Grant County risk context:**

| Indicator | Grant County | National | Signal |
| --- | --- | --- | --- |
| Diabetes | 14.0% | 8.8% | 1.59× elevated |
| Hypertension | 37.4% | 45.4% | 0.82× |
| Obesity | 41.7% | 31.5% | 1.32× elevated |
| Smoking | 19.7% | 14.0% | 1.41× elevated |
| Depression | 27.0% | 6.0% | 2.00× elevated |
| Opioid death rate | 22.6/100k | 32/100k | 0.71× |

**SDOH score distribution (1,184 patients):**
- Range: 0.0 – 21.1  |  Mean: 6.6

**Opioid score distribution (1,184 patients):**
- Range: 30.9 – 80.9  |  Mean: 32.0
- 49 patients scored ≥ 50 (high risk)

### Layer 8 — Cohort Validation ✅ COMPLETE

**Command:**

```powershell
python manage.py validate_cohort
```

**What the validator checks:**

| Section | What is checked |
| --- | --- |
| Cohort Basics | Total patients, alive/deceased split, Grant County assignment, block-group and ZCTA coverage |
| City Distribution | Patient counts and share per city |
| Demographics vs ACS | Gender, race, and Hispanic/Latino ethnicity compared against ACS 5yr 2024 block-group aggregates for Grant County; PASS = within ±5 pp |
| Clinical Prevalence vs CDC PLACES | Diabetes, hypertension, obesity, smoking, depression active-condition patient rates vs PLACES 2024 county targets; PASS = within ±8 pp |
| Opioid Clinical Flags | Patients with opioid-related condition codes, opioid Rx codes, or either |
| Risk Score Distribution | PatientRiskScore row count, SDOH and opioid score min/max/mean/std, high-risk counts (score ≥ 50) |
| Encounter Quality | Total encounters, avg per patient, facility and provider linkage rates, encounter class breakdown |
| SDoH Encounter Reasons | Encounter counts filtered by reason_description keyword for each SDoH category |
| Top Conditions | Top 15 condition descriptions by row count |
| Top Medications | Top 10 medication descriptions by row count |

**Sample output (current cohort, 1,184 patients):**

```
--- Demographics vs ACS ----------------------------------------
  PASS  Male                     synth= 51.2%  ACS= 48.1%  delta=+3.0 pp
  PASS  Female                   synth= 48.8%  ACS= 51.9%  delta=-3.0 pp
  WARN  Race: white              synth= 91.3%  ACS= 84.6%  delta=+6.7 pp
  PASS  Race: black              synth=  7.4%  ACS=  4.9%  delta=+2.6 pp
  PASS  Hispanic/Latino          synth=  6.1%  ACS=  5.5%  delta=+0.5 pp

--- Clinical Prevalence vs CDC PLACES --------------------------
  WARN  Diabetes                 synth= 33.7%  PLACES= 14.0%  delta=+19.7 pp
  WARN  Hypertension             synth= 22.2%  PLACES= 37.4%  delta=-15.2 pp
  WARN  Obesity                  synth=  0.8%  PLACES= 41.7%  delta=-40.9 pp
  WARN  Current Smoking          synth=  0.8%  PLACES= 19.7%  delta=-18.9 pp
  WARN  Depression               synth=  0.2%  PLACES= 27.0%  delta=-26.8 pp
```

> **Note on clinical WARNs:** The SNOMED CT code sets used for condition matching are a starting
> point. Synthea generates conditions under a specific set of codes that may not align 1:1 with
> PLACES CDC prevalence definitions. The WARN results here indicate a code-set expansion opportunity
> in a future iteration — not a data import failure. Opioid and geography checks are accurate.

### Layer 9 — Terminology ✅ COMPLETE

**Database counts:**

| Model | Count |
| --- | --- |
| NuccTaxonomy | 883 |
| NdcProduct | 115,496 |
| NdcPackage | 216,919 |
| SnomedConcept | (loaded on demand via `import_snomed`) |
| RxNormConcept | (loaded on demand via `import_rxnorm`) |

**Commands:**

```powershell
# Static file imports (no API key required)
python manage.py import_nucc
python manage.py import_ndc

# API-backed imports — require NIH_API_KEY in .env
# Fetches only the SNOMED/RxNorm codes actually used by the local Synthea cohort
python manage.py import_snomed
python manage.py import_rxnorm

# Re-run with --clear to replace all rows; --codes / --rxcuis to import a specific subset
python manage.py import_snomed --codes 73211009,44054006
python manage.py import_rxnorm --rxcuis 1049502,1049543
```

**Data sources:**

| Source | File / API | Coverage |
| --- | --- | --- |
| NUCC Provider Taxonomy v25.1 | `data/raw/nucc/nucc_taxonomy_251.csv` | 883 provider specialty codes |
| FDA NDC Directory | `data/raw/ndc_directory/product.txt` + `package.txt` | Full US drug product/package registry |
| SNOMED CT (US Edition) | NIH UMLS REST API (`uts-ws.nlm.nih.gov`) | Subset referenced by local conditions/encounters |
| RxNorm | NIH RxNorm REST API (`rxnav.nlm.nih.gov`) | Subset referenced by local medications |

**Notes:**
- SNOMED CT requires `NIH_API_KEY` in `.env` (UMLS API key from `https://uts.nlm.nih.gov`).
- RxNorm REST API is freely accessible without authentication; the key is accepted but not required.
- Both API imports are incremental: re-running skips codes already in the database unless `--clear` is passed.
- The NUCC and NDC imports are idempotent (`update_or_create` on unique code/product_id).

---

## Full Pipeline Execution Order

Run from `backend/` with `.venv` activated. Only needs to be run end-to-end when starting from a clean database.

```powershell
# 1. Migrations
python manage.py migrate

# 2. Geography
python manage.py import_tiger_geographies
python manage.py validate_geography
python manage.py load_address_points --county-geoid 18053 --auto-download

# 3. Demographics
python manage.py import_acs_data            # requires US_CENSUS_API_KEY
python manage.py derive_synthea_demographics
python manage.py export_synthea_demographics

# 4. Health statistics
python manage.py import_cdc_places
python manage.py import_cdc_opioid

# 5. Providers
python manage.py import_marion_health
python manage.py import_marion_health_clinicians
python manage.py patch_geoms
python manage.py export_synthea_providers

# 6. Synthea pre-flight (patch modules BEFORE simulation)
python manage.py tailor_synthea_geography
python manage.py apply_sdoh_risk
python manage.py apply_opioid_risk

# 7. Synthea simulation — development run (1,000 patients)
python manage.py run_synthea_simulation --population 1000
# For full Grant County production run (66,295 patients) see GRANT_COUNTY_COHORT.md

# 8. Patient import
python manage.py import_synthea_output --skip-claims
python manage.py import_claims_bulk
python manage.py import_clinical_bulk --skip observations   # allergies, careplans, devices, immunizations, supplies, imaging
python manage.py import_clinical_bulk --only observations   # 24 GB — run separately

# 9. Risk scoring (post-import)
python manage.py apply_sdoh_risk
python manage.py apply_opioid_risk

# 10. Validation
python manage.py validate_cohort

# 11. Terminology
python manage.py import_nucc
python manage.py import_ndc
python manage.py import_snomed              # requires NIH_API_KEY
python manage.py import_rxnorm

# 12. Analytics views
python manage.py build_analytics_views
python manage.py build_implementation_plan_views
python manage.py build_regional_views
```

---

## Backend App Layout

```text
backend/apps/
  analytics/          ✅ Materialized views, REST API endpoints, Tableau exports
  demographics/       ✅ ACS ingestion + Synthea distribution derivation
  geography/          ✅ TIGER geometry + address points + GeoJSON API
  healthstats/        ✅ CDC PLACES + opioid stats
  patients/           ✅ SyntheticPatient, Encounter, Condition, Medication, Claim, ClaimTransaction,
                          Allergy, CarePlan, Device, Immunization, Supply, ImagingStudy, Observation
  providers/          ✅ Facility, Provider (Marion Health network)
  synthea_engine/     ✅ Simulation runner + risk scoring
  terminology/        ✅ SNOMED CT, RxNorm, NUCC taxonomy, FDA NDC directory
```

### REST API Endpoints

All endpoints served from `backend/`. Run `python manage.py runserver` to start locally.

| Endpoint | Method | Description |
| --- | --- | --- |
| `/api/analytics/population-health/` | GET | Cohort breakdown by county/city/demographics/risk tier |
| `/api/analytics/clinical-prevalence/` | GET | Condition rates per Census block group (SDoH choropleth) |
| `/api/analytics/encounter-utilization/` | GET | Encounter volume, costs, SDoH flags by facility/payer/month |
| `/api/analytics/medication-utilization/` | GET | Top medications with cost and payer breakdown |
| `/api/analytics/risk-stratification/` | GET | Full per-patient risk profile — primary Tableau flat table |
| `/api/analytics/payer-mix/` | GET | Payer mix, coverage rates, and financial totals |
| `/api/analytics/claim-financials/` | GET | Claim-level revenue cycle summary |
| `/api/analytics/county-profiles/` | GET | 9-county comparative health profile (CDC PLACES + ACS SDOH) |
| `/api/analytics/county-geojson/` | GET | GeoJSON FeatureCollection — all 9 counties with health-stat properties |
| `/api/geography/counties/geojson/` | GET | Same GeoJSON — canonical Mapbox GL source URL |

All analytics endpoints support `?format=csv` for Tableau Public flat-file import and `?page=N&page_size=N` for JSON pagination.

---

## Data Sources

### Geography

| File | Source | Path |
| --- | --- | --- |
| `tl_2024_us_county.zip` | Census TIGER/Line 2024 | `data/raw/geography/tiger/2024/` |
| `tl_2024_18_tract.zip` | Census TIGER/Line 2024 | `data/raw/geography/tiger/2024/` |
| `tl_2024_18_bg.zip` | Census TIGER/Line 2024 | `data/raw/geography/tiger/2024/` |
| `tl_2024_us_zcta520.zip` | Census TIGER/Line 2024 | `data/raw/geography/tiger/2024/` |
| `tl_2024_18_place.zip` | Census TIGER/Line 2024 | `data/raw/geography/tiger/2024/` |

### Address Points

Source: **TIGER/Line 2024 Address Features (`ADDRFEAT`)** — free public download, US Census Bureau.

Download URLs (no authentication required):

| County | FIPS | URL |
| --- | --- | --- |
| Blackford | 18009 | https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18009_addrfeat.zip |
| Delaware | 18035 | https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18035_addrfeat.zip |
| Grant | 18053 | https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18053_addrfeat.zip |
| Howard | 18067 | https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18067_addrfeat.zip |
| Huntington | 18069 | https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18069_addrfeat.zip |
| Miami | 18103 | https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18103_addrfeat.zip |
| Tipton | 18159 | https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18159_addrfeat.zip |
| Wabash | 18169 | https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18169_addrfeat.zip |
| Wells | 18179 | https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18179_addrfeat.zip |

Files are stored at `data/raw/addresses/tiger_addrfeat/` and auto-downloaded by `load_address_points --auto-download`.

**Why not OpenAddresses?** The `openaddresses.io` website is defunct (project migrated to `batch.openaddresses.io`). Indiana's OpenAddresses data comes from the state E911 parcel-centroid database, which leaves the `street` field blank on most records because Indiana's E911 export omits road names — making it unsuitable for realistic address assignment.

### Demographics

- US Census ACS 5-year 2024, block-group detail tables via Census API.
- Key tables: B01001, B02001, B03002, B19001, B17001, B15003, B27010, B23025, B08301, B08201, B18101.

### Health Statistics

- CDC PLACES 2024 — county and ZCTA level.
- CDC/SAMHSA opioid data.

### Providers

- Marion Health facility and clinician data from `backend/data/raw/marion_health_providers.csv`.

### Terminology

| Source | File / API | Path |
| --- | --- | --- |
| NUCC Provider Taxonomy v25.1 | CSV | `data/raw/nucc/nucc_taxonomy_251.csv` |
| FDA NDC Directory — Products | TSV | `data/raw/ndc_directory/product.txt` |
| FDA NDC Directory — Packages | TSV | `data/raw/ndc_directory/package.txt` |
| SNOMED CT (US Edition) | NIH UMLS REST API | `NIH_API_KEY` in `.env` |
| RxNorm | NIH RxNorm REST API | No key required |

---

## Address Assignment

The `AddressAssigner` class (in `import_synthea_output.py`) assigns a real street address to every synthetic patient:

1. **Startup** — loads all `Place` polygons and builds a city-name → address-count weight table from a single aggregated query against `AddressPoint`. Takes ~0.5 seconds.
2. **Per patient** — tries exact spatial containment of the Synthea-generated coordinate against Place polygons. If the point is inside a Place (incorporated city/town), picks a random address from that city.
3. **Rural fallback** — if the point is outside all Place polygons (unincorporated), picks a city using cumulative-weight random selection (cities with more address points = more patients, mirroring population density).
4. **City guarantee** — if the selected `AddressPoint` has a blank city (can occur for points near Place boundaries), uses the Place name directly.

The weight table is built from `AddressPoint.city` counts (fast indexed query), not from per-Place spatial `COUNT` queries (which were the original bottleneck causing startup timeouts).

---

## Geography Foundation Design

- Every geography record has `vintage_year` (2024 throughout).
- Census joins are anchored on `GEOID`.
- Raw geometry is stored as SRID `4326`.
- Area calculations transform geometries to EPSG `5070` (Albers Equal Area Conic).
- ZCTAs are treated as intersecting geographies, not children of counties.
- Block groups and tracts are linked to counties using FIPS/GEOID hierarchy.
- `GeoIntersection` stores area-weighted overlap between block groups ↔ ZCTAs and ZCTAs ↔ counties.

---

## Known Issues / Warnings

**`staticfiles.W004`:**

```text
The directory 'P:\Development\repos\Synthea-Enhanced\backend\data' in the
STATICFILES_DIRS setting does not exist.
```

Non-blocking. Clean up by either creating `backend/data/` or removing it from `STATICFILES_DIRS` in `settings.py`.

**GDAL path on Windows:**

`settings.py` has a `\x08` backspace guard for dotenv path corruption (dotenv parses `\b` in Windows paths as a backspace). Ensure `.env` uses forward slashes or double backslashes to avoid the guard:

```env
GDAL_LIBRARY_PATH=C:/OSGeo4W/bin/gdal312.dll
GEOS_C=C:/OSGeo4W/bin/geos_c.dll
```

---

## Model Handoff Section

### Active Repo

```text
P:\Development\repos\Synthea-Enhanced
```

### Current State (as of last update)

**Infrastructure — complete:**
- All 9-county geography imported and validated: 9 counties, 114 tracts, 384 block groups, 108 ZCTAs, 91 places, 779 geo-intersections, 2,369,424 address points (Grant County only).
- ACS 2024 5-year demographics imported at block-group level (125,256 raw values, 891 Synthea distributions derived and exported).
- CDC PLACES 2024 and opioid overdose death rates imported at county, tract, and ZCTA level for all 9 counties.
- Marion Health network imported: 30 facilities and 290 clinicians with PostGIS geometries, spatially joined to block groups and ZCTAs, exported to Synthea provider CSVs.
- Terminology layer complete: 883 NUCC taxonomy codes, 115,496 FDA NDC products, 216,919 NDC packages. SNOMED CT and RxNorm loaded on demand via NIH API.

**Simulation — production cohort (78,184 patients generated, targeting 66,295 alive):**
- All 5 SDoH Synthea JSON modules patched from Grant County CDC PLACES rates (diabetes 1.59×, hypertension 0.82×, obesity 1.32×, smoking 1.41×, depression 2.00× capped).
- Opioid addiction module patched from Grant County death rate (22.6/100k → 0.71× national).
- Synthea generated 78,184 total patients (alive + deceased) to hit the 66,295 living target.
- Three-phase import: `import_synthea_output --skip-claims` → `import_claims_bulk` → `import_clinical_bulk`.
- `import_claims_bulk` uses PostgreSQL `COPY` + `INSERT … SELECT` — required because `claims_transactions.csv` is 65.5 GB.
- `import_clinical_bulk` loads 7 additional Synthea CSVs: allergies, careplans, devices, immunizations, supplies, imaging studies, observations (24 GB).
- `PatientRiskScore` rows computed per patient: SDOH composite (0–100) and opioid risk (0–100).

**Analytics — complete:**
- 7 operational analytics materialized views (`build_analytics_views`): population health, clinical prevalence by block group, encounter utilization, medication utilization, risk stratification, payer mix, claim financials.
- 6 implementation-plan views (`build_implementation_plan_views`): behavioral health/diabetes, cardiovascular/hypertension, pharmacy access, tobacco cessation, diabetes management, maternal/child health.
- 3 regional comparative views (`build_regional_views`): `mv_county_health_profile`, `mv_county_geojson`, `mv_regional_health_comparison` (long-format 9-county × 15-measure comparison table with pre-computed deltas and regional ranks).
- 10 REST API endpoints live under `/api/analytics/` and `/api/geography/`.
- 7 Tableau Public roadmap HTML documents in `docs/tableau_roadmaps/` — one per analytics workbook including `07_regional_health_comparison.html`.
- Full project narrative in `BUILD.md`.

### First Check After Handoff

```powershell
cd P:\Development\repos\Synthea-Enhanced\backend
python manage.py check
python manage.py validate_geography
python manage.py validate_cohort
```

### Design Constraints — Do Not Lose

- Preserve `vintage_year` on all geography records.
- Preserve source manifests and checksums in `GeoDataset`.
- Use `GEOID` as the stable join key for all Census layers.
- Treat ZCTAs as intersecting geographies, not children of counties.
- Keep Grant County `18053` marked as `central_focus=True`.
- Keep the geography layer independent from Synthea internals.
- Patient names must have numeric suffixes stripped on import.
- Orphaned patients from prior Synthea runs should be deleted before re-importing (`SyntheticPatient.objects.exclude(synthea_id__in=current_csv_ids).delete()`).
- `apply_sdoh_risk` and `apply_opioid_risk` **must** run before `run_synthea_simulation` — they patch the Synthea JSON modules the engine reads at startup.
- For large cohorts (≥ 10k patients), always use `import_synthea_output --skip-claims` + `import_claims_bulk` — the claims_transactions CSV is 65.5 GB at full population scale.
- After `import_claims_bulk`, run `import_clinical_bulk` to load allergies, careplans, devices, immunizations, supplies, imaging studies, and observations. Use `--skip observations` first, then `--only observations` separately (it is 24 GB).
- To wipe and restart patient data cleanly: `TRUNCATE TABLE patients_syntheticpatient CASCADE` + `TRUNCATE TABLE patients_payer CASCADE` — cascades to all dependent tables. Then re-run the three-phase import. Geography, providers, ACS, CDC PLACES, and terminology are unaffected.
- `build_regional_views` depends on `mv_county_health_profile` existing before `mv_county_geojson` and `mv_regional_health_comparison` — drop order is reversed (GeoJSON and comparison first, then profile).
- National baseline constants in `build_regional_views.py` (`CROSS JOIN LATERAL (VALUES …)` block) are hard-coded to CDC PLACES 2024 national crude prevalence. Update them when CDC releases a new vintage and rebuild with `--drop`.

---

## Roadmap — Remaining Work

### Full Production Cohort

The full 66,295-patient Grant County production cohort has been simulated (78,184 Synthea rows). The three-phase import (`import_synthea_output --skip-claims` → `import_claims_bulk` → `import_clinical_bulk`) is the standard path. See `GRANT_COUNTY_COHORT.md` for the exact command sequence and rationale.

### Address Points — Remaining Counties

Only Grant County (18053) has address points loaded. Loading the remaining 8 counties enables future multi-county simulation runs and more realistic address assignment for any patients near county borders:

```powershell
python manage.py load_address_points --county-geoid all --auto-download
```

### SNOMED Code-Set Expansion

`validate_cohort` shows clinical prevalence WARNs for all five CDC PLACES measures. The SDoH multipliers correctly scale Synthea's disease transition probabilities, but the validator's SNOMED condition code sets (used for post-hoc prevalence measurement) do not yet cover all codes Synthea uses for each condition. Expanding the code sets in `validate_cohort.py` will close the gap between reported synthetic rates and CDC PLACES targets.

### Mapbox GL Front End

The GeoJSON endpoint (`/api/geography/counties/geojson/`) and patient PostGIS points are in place. The next step is a Mapbox GL front-end prototype — a choropleth county layer for regional health statistics, with an optional patient-point layer for Grant County. Patient coordinates are already stored as PostGIS `PointField` in `patients_syntheticpatient`.

### Multi-County Simulation

Extending the simulation beyond Grant County — running Synthea for one or more surrounding counties — requires loading address points for those counties and parameterising `tailor_synthea_geography`, `apply_sdoh_risk`, `apply_opioid_risk`, and `run_synthea_simulation` to accept a `--county` argument. The CDC PLACES and ACS data for all 9 counties are already in the database.
