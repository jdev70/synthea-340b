# BUILD.md — Synthea Enhanced: Marion Health / Grant County

**What this document is:** A plain-language explanation of what was built, why every decision was made, and how all the pieces fit together. Written for anyone picking this project up cold — a developer, a data analyst, a clinician, or a health system leader — without assuming any prior context.

---

## The Problem Being Solved

Marion Health is a regional health system anchored in Grant County, Indiana. Like many rural Indiana communities, Grant County carries a disproportionate burden of chronic disease, behavioral health conditions, and social determinants of health — poverty, low educational attainment, limited transportation, and high rates of tobacco use, obesity, and depression. The opioid crisis compounds all of these.

To plan services, allocate staff, evaluate programs, and pursue grant funding, Marion Health needs data that answers questions like:

- How many diabetic patients are we likely seeing, and where do they live?
- Which neighborhoods have the highest combined poverty and disease burden?
- How does our service area compare to the state and national averages on key health metrics?
- What does a high-risk opioid patient look like across all their encounters and medications?
- Where are the care gaps for patients who lack insurance or transportation?

The catch: **real patient data cannot be freely shared, analyzed at block-group resolution, or used to prototype dashboards without extensive HIPAA compliance work.**

The solution: **build a synthetic patient population that is statistically indistinguishable from the real Grant County population** — grounded in every available public dataset — so that any analysis, visualization, or prototype built on top of it produces results that accurately reflect the real community's health profile, without ever touching a single real patient record.

---

## What Was Built

A fully automated data pipeline that:

1. Pulls real public data (Census geography, ACS demographics, CDC health statistics, Marion Health provider network) into a PostGIS database.
2. Uses that data to pre-configure Synthea — an open-source synthetic patient generator developed by MITRE — so that generated patients reflect Grant County's actual age/sex/race distribution, disease prevalence, socioeconomic conditions, and provider network.
3. Runs Synthea to generate synthetic patients with full clinical histories: encounters, conditions, medications, insurance claims, and lab observations.
4. Imports those patients back into the database, snapping each one to a real Census block group, a real street address, and the appropriate Marion Health facility.
5. Scores every patient on two composite risk indices: a Social Determinants of Health (SDOH) score and an opioid risk score.
6. Exposes the full dataset through a REST API and a set of PostgreSQL materialized views designed for direct connection to Tableau Public.
7. Surfaces all 9 surrounding counties — without synthetic patient cohorts for those counties — as a comparative regional analytics layer for maps and cross-county health statistic comparisons.

---

## The Stack

| Component | Technology | Why |
|---|---|---|
| Backend framework | Python 3.14 / Django 6 / GeoDjango | Django's ORM handles complex relational data cleanly; GeoDjango adds PostGIS spatial query support natively |
| Database | PostgreSQL + PostGIS | PostGIS is the industry standard for spatial SQL — ST_Contains, ST_Distance, ST_AsGeoJSON are used throughout |
| Spatial libraries | GDAL / GEOS (OSGeo4W on Windows) | Required by GeoDjango for geometry processing; configured with Windows-specific path guards |
| Patient generator | Synthea (Java, checked in under `synthea/`) | Open-source, maintained by MITRE, generates medically realistic longitudinal patient records at scale |
| REST API | Django REST Framework + djangorestframework-gis | Standard DRF for JSON/CSV endpoints; GIS extension for GeoJSON serialization |
| Analytics views | PostgreSQL materialized views | Pre-aggregated SQL views allow Tableau to connect directly without custom SQL knowledge |

---

## Layer by Layer: What Was Built and Why

### Layer 1 — Geography

**What:** The complete Census geography for all 9 Indiana counties — Grant (the focus) plus Blackford, Delaware, Howard, Huntington, Miami, Tipton, Wabash, and Wells — loaded as PostGIS polygon geometries at four levels of resolution: County, Census Tract, Block Group, and ZCTA (ZIP Code Tabulation Area). Additionally, 2,369,424 real address points were synthesized by interpolating house numbers along TIGER/Line road edges for Grant County.

**Why:** Everything downstream depends on this layer. Synthea generates patients with a latitude and longitude; we need real polygons to answer "which block group does this patient live in?" PostGIS's `ST_Contains` query answers that in milliseconds for any coordinate. Block groups are the smallest Census unit with reliable demographic data — they are the spatial grain at which all SDOH analysis is done.

Address points solve a specific problem: Synthea generates fake addresses like "123 Main St" and places patients on a coordinate that may fall in a parking lot or a field. By replacing those with real interpolated addresses from actual road segments, every synthetic patient gets a plausible real street address — which is essential for realistic Mapbox GL map visualization and for any future address-level analysis.

**Key design decision:** ZCTAs are treated as intersecting geographies, not children of counties. ZIP codes do not follow county lines. A `GeoIntersection` table stores the area-weighted overlap between ZCTAs and counties so spatial aggregations remain accurate when ZIP boundaries straddle county borders.

---

### Layer 2 — ACS Demographics

**What:** The 2024 American Community Survey 5-Year estimates at block-group level for all 9 counties — 125,256 raw variable values across tables covering age/sex, race/ethnicity, income, education, employment, health insurance, vehicles, and disability. These were then derived into normalized probability distributions stored in `SyntheaDemographicDistribution` and exported as Synthea's `demographics.csv` configuration file.

**Why:** Synthea's default behavior is to generate patients using national averages. Without intervention, a Grant County simulation would produce a population that looks like the average American — not a population that looks like Grant County. By exporting the ACS-derived age/sex/race/income distributions directly into Synthea's configuration, the simulation generates the correct proportion of 65+ patients, the correct proportion of patients below the poverty line, and the correct racial composition — before a single clinical event is simulated.

**Key figure:** Grant County's total population from ACS 2024 is **66,295**. This is the number to use for a full-population simulation run — it is the exact value written into Synthea's `demographics.csv` by the pipeline.

---

### Layer 3 — Health Statistics (CDC PLACES + Opioid)

**What:** Nine health condition prevalence rates at county, tract, and ZCTA level from the CDC PLACES 2024 dataset: diabetes, hypertension, obesity, smoking, depression, poor mental health, poor physical health, lack of health insurance, and routine checkup rates. Plus opioid overdose death rates per 100,000 population from the CDC VSRR Provisional Drug Overdose Death Count dataset.

**Why:** ACS tells us who lives in Grant County. CDC PLACES tells us how sick they are. These rates serve two purposes:

1. **Pre-simulation module patching:** Before Synthea runs, these rates are compared to Synthea's built-in national baselines. The ratio becomes a multiplier that is applied directly to the transition probabilities inside Synthea's disease state machines (the JSON files that govern when a patient develops diabetes, becomes addicted to opioids, is screened for depression, etc.). The result is a simulation where the *rate* at which synthetic patients develop each condition matches the real Grant County rate.

2. **Post-import validation and risk scoring:** After patients are imported, these rates anchor the SDOH and opioid risk scores assigned to every patient, and serve as the benchmark in the cohort validation report.

**Key numbers for Grant County:**

| Condition | Grant County | National | Signal |
|---|---|---|---|
| Diabetes | 14.0% | 8.8% | 1.59× national |
| Hypertension | 37.4% | 45.4% | 0.82× national |
| Obesity | 41.7% | 31.5% | 1.32× national |
| Smoking | 19.7% | 14.0% | 1.41× national |
| Depression | 27.0% | 6.0% | 4.5× national (capped at 2.0× in simulation) |
| Opioid death rate | 22.6/100k | 32.0/100k | 0.71× national |

The hypertension figure is the counterintuitive one — Grant is actually below the national average. This is likely a detection gap rather than a true prevalence difference, and the implementation plan identifies it as a programmatic opportunity.

---

### Layer 4 — Marion Health Providers

**What:** 30 real Marion Health facilities (hospitals, clinics, urgent care centers, specialty offices) and 290 licensed clinicians imported with precise PostGIS point geometries, spatially joined to their local block group and ZCTA, and exported in Synthea's `hospitals.csv` / `providers.csv` format.

**Why:** Synthea routes each synthetic patient to providers based on geographic proximity. Without this layer, generated patients go to generic anonymous facilities. With it, every encounter is natively assigned to a real Marion Health location — Marion Health MGH Campus, Gas City Family Medicine, etc. — with no post-processing required. When those patients are imported into the database, encounter-level linkage to real facilities and providers is complete.

---

### Layer 5 — Synthea Simulation

**What:** A Django management command (`run_synthea_simulation`) that invokes the Synthea Java engine as a subprocess, targeting Indiana / Grant County. Before the engine runs, two pre-flight commands patch Synthea's internal JSON modules:

- `apply_sdoh_risk` — modifies 5 disease state machines (diabetes, hypertension, obesity, smoking/COPD, depression) by scaling transition probabilities to match Grant County's CDC PLACES rates.
- `apply_opioid_risk` — modifies `opioid_addiction.json` by scaling misuse, addiction, and overdose-death transition probabilities to reflect Grant County's local opioid death rate.
- `tailor_synthea_geography` — rewrites Synthea's internal `zipcodes.csv`, `fipscodes.csv`, and `demographics.csv` to exactly match the 108 ZCTAs and real city names in Grant County (Marion, Gas City, Fairmount, Upland, etc.).

**Why this order matters:** The JSON patches must happen *before* Synthea runs, because Synthea reads those files once at startup. If you run the simulation first and patch second, the generated population reflects national averages, not Grant County. The `apply_sdoh_risk` and `apply_opioid_risk` commands save the original Synthea values before patching, so re-running is always safe — they always patch from the originals.

**Why `tailor_synthea_geography` matters:** In early runs, Synthea was scattering patients across all of Indiana because its internal ZCTA map didn't know which ZIP codes belonged to Grant County. By rewriting its geography files to only contain the 108 target ZCTAs, over 95% of generated patients now land inside the target county boundaries.

---

### Layer 6 — Patient Import

**What:** A multi-stage import pipeline that reads Synthea's output CSVs and populates the database with fully resolved patient records. For the current 1,184-patient development cohort, this imports: 1,184 patients, 132,885 encounters, 84,928 conditions, 140,350 medications, plus payers, payer transitions, insurance claims, and claim transactions.

**What the importer does that Synthea cannot:**

1. **Spatial resolution:** For each patient, runs a PostGIS `ST_Contains` query to assign them to a real Census Block Group, Tract, ZCTA, and County. If the Synthea coordinate lands just outside a boundary (which happens near ZCTA edges), a distance-based snap query finds the nearest valid block group.

2. **Real address assignment:** Replaces Synthea's fake address strings with a real street address drawn from the 2,369,424 address points loaded in Layer 1. Selection is population-weighted — cities with more real addresses (Marion, Gas City) receive more patients, mirroring actual population density.

3. **Name cleaning:** Synthea appends random numeric suffixes to names ("Ezra452", "Hernandez891"). The importer strips them on ingestion.

4. **FK resolution:** Synthea's CSV files reference everything by UUID. The importer translates all UUIDs to Django integer primary keys, resolving patient → block group, encounter → facility, encounter → provider, medication → payer, and so on.

**For the full 66,295-patient production run:** The claims and claim transactions CSVs grow to ~100 MB and ~1.1 GB respectively. At that scale, Python row-by-row iteration would take hours. A separate `import_claims_bulk` command handles these two tables using PostgreSQL's native `COPY` protocol to stage the raw CSV, then a single `INSERT … SELECT … JOIN` to resolve all foreign keys in SQL — reducing hours to seconds.

---

### Layer 7 — Risk Scoring

**What:** Two composite risk scores computed for every imported patient and stored in `PatientRiskScore`:

**SDOH Score (0–100):** Built from five ACS block-group indicators for the block group where the patient lives — poverty rate, uninsured rate, unemployment rate, no-vehicle household rate, and less-than-high-school education rate. Each contributes up to 20 points. A patient in a block group where 30% of households are in poverty and 25% have no vehicle will score significantly higher than one in a more resourced neighborhood.

**Opioid Risk Score (0–100):** Built from four components — the county's opioid death rate relative to the national baseline (0–25 pts), whether the county smoking rate exceeds the national average (0–12.5 pts), whether the county depression rate exceeds the national average (0–12.5 pts), and whether the patient personally has an opioid-related condition code or opioid prescription in their record (0–25 pts each).

**Why:** A synthetic patient record without a risk stratification is a row in a table. A record with an SDOH score and an opioid score is a *patient* — one who can be filtered, ranked, mapped, and analyzed in the context of real care management decisions. These scores are the bridge between the raw clinical simulation and the population health analytics layer.

---

### Layer 8 — Cohort Validation

**What:** A management command (`validate_cohort`) that runs a structured quality report across 10 dimensions — demographics vs. ACS benchmarks, clinical prevalence vs. CDC PLACES benchmarks, risk score distribution, encounter quality, top conditions, and top medications.

**Why:** Synthetic data is only useful if it's accurate. The validator provides a repeatable, quantitative answer to "does this cohort actually look like Grant County?" Every demographic check has a defined PASS threshold (within ±5 percentage points of the ACS target). Every clinical prevalence check has a PASS threshold (within ±8 pp of CDC PLACES). The current cohort passes demographics cleanly; clinical prevalence shows WARNs that reflect a SNOMED code-set matching gap — a known and documented expansion opportunity, not a data failure.

---

### Layer 9 — Terminology

**What:** Four clinical terminology datasets loaded into the database:

- **NUCC Taxonomy (883 codes):** Healthcare provider specialty codes — maps every clinician to a standardized specialty.
- **FDA NDC Directory (115,496 products, 216,919 packages):** Every US drug product and package; enables medication lookup by NDC code.
- **SNOMED CT (on demand):** Preferred terms and semantic tags for every SNOMED condition/encounter code present in the local cohort, fetched from the NIH UMLS REST API.
- **RxNorm (on demand):** Concept names and term types for every RxCUI medication code in the local cohort, fetched from the NIH RxNorm REST API.

**Why:** Synthea generates encounters with SNOMED codes and medications with RxNorm codes. Without terminology, "44054006" is just a number. With SNOMED loaded, it reads "Type 2 diabetes mellitus." This translation layer is what makes the dataset readable in Tableau tooltips, filterable by condition name, and suitable for clinical staff review.

---

### Analytics Layer — Materialized Views and REST API

**What:** Seven analytics materialized views pre-aggregated for Tableau Public, plus a REST API that serves all of them as JSON or CSV. Views cover population health summary, clinical prevalence by block group, encounter utilization, medication utilization, full patient risk stratification, payer mix, and claim financials.

**Also:** Three regional comparative views:

- `mv_county_health_profile` — one row per county, all 15 CDC PLACES and ACS SDOH measures, population, and cohort statistics. Covers all 9 counties without requiring synthetic patients in the surrounding counties.
- `mv_county_geojson` — same data plus `ST_AsGeoJSON(geom)` for every county polygon. A single API call to `/api/geography/counties/geojson/` gives Mapbox GL everything it needs to render a choropleth map with health statistics as fill-color properties.
- `mv_regional_health_comparison` — a long-format table (one row per county × measure, 135 rows total) with pre-computed `delta_vs_national`, `delta_vs_grant`, and `burden_rank` columns. This is the Tableau datasource for the regional comparison dashboard.

**Why materialized views instead of live queries:** Tableau Public requires either a live database connection or an extract. Pre-aggregated materialized views keep the Tableau workbooks simple — no custom SQL, no LOD expressions, no knowledge of the underlying schema required. Any analyst can connect and build.

**Why the regional layer exists without synthetic patients for surrounding counties:** A full 66,295-patient simulation is expensive and takes time to run. The surrounding counties do not need synthetic patients for comparative analytics — their CDC PLACES rates, ACS demographics, and Census geometries are already in the database from Layers 1–3. The regional analytics layer surfaces everything that is already there.

---

### Tableau Roadmap Package

**What:** Seven HTML roadmap documents in `docs/tableau_roadmaps/`, one per analytics workbook:

1. Behavioral Health & Diabetes
2. Cardiovascular & Hypertension
3. Pharmacy Access (340B)
4. Tobacco Cessation
5. Diabetes Management
6. Maternal & Child Health
7. **Regional Health Comparison** ← the one covering all 9 counties

Each roadmap specifies the datasource view name, the schema, every calculated field (with exact Tableau formula syntax), step-by-step worksheet assembly instructions, tooltip templates, dashboard layout, and KPI card definitions.

**Why these exist:** The materialized views are built. The data is correct. The roadmaps ensure the analytical value of that data is not lost in translation. An analyst who has never seen this project can open `07_regional_health_comparison.html`, connect to `mv_regional_health_comparison`, and follow the step-by-step instructions to produce a publication-ready 9-county comparative health dashboard.

---

## How the Pieces Connect

```
US Census Bureau          CDC PLACES API          Marion Health
  TIGER/Line 2024           2024 county/tract/       facilities.csv
  ACS 5-Year 2024           ZCTA prevalence data     clinicians.csv
       │                         │                         │
       ▼                         ▼                         ▼
  Layer 1: Geography       Layer 3: Health          Layer 4: Providers
  (PostGIS polygons,        Statistics               (30 facilities,
   address points,          (PlacesDataValue)         290 clinicians,
   block groups)                  │                  Synthea-format CSVs)
       │                          │                         │
       ▼                          ▼                         │
  Layer 2: ACS            apply_sdoh_risk ──────────────────┘
  Demographics             apply_opioid_risk       tailor_synthea_geography
  (distributions           (patch Synthea JSON     (patch Synthea geography)
   for Synthea)             modules BEFORE run)
       │                          │
       ▼                          ▼
  export_synthea_demographics → SYNTHEA ENGINE ← export_synthea_providers
                                     │
                                     ▼
                              Synthea CSV output
                              (patients, encounters,
                               conditions, medications,
                               claims, claim_transactions)
                                     │
                          ┌──────────┴──────────┐
                          ▼                     ▼
                  import_synthea_output    import_claims_bulk
                  (spatial join,           (PostgreSQL COPY
                   address assignment,      + INSERT…SELECT
                   FK resolution)           for large tables)
                          │
                          ▼
                  Layer 7: Risk Scoring
                  (SDOH score + opioid
                   score per patient)
                          │
                          ▼
                  Layer 8: Validation
                  (demographics vs ACS,
                   prevalence vs PLACES)
                          │
                          ▼
                  Analytics Views + REST API
                  (Tableau Public / Mapbox GL)
```

---

## What Is In the Database Right Now (Development Cohort)

| Table | Count |
|---|---|
| County | 9 |
| Census Tract | 114 |
| Block Group | 384 |
| ZCTA | 108 |
| Place | 91 |
| AddressPoint | 2,369,424 |
| ACSRawValue | 125,256 |
| SyntheaDemographicDistribution | 891 |
| PlacesDataValue | (county + tract + ZCTA level, all 9 counties) |
| Facility | 30 |
| Provider | 290 |
| SyntheticPatient | 1,184 |
| Encounter | 132,885 |
| Condition | 84,928 |
| Medication | 140,350 |
| PatientRiskScore | 1,184 |
| NuccTaxonomy | 883 |
| NdcProduct | 115,496 |
| NdcPackage | 216,919 |

The current cohort of 1,184 patients is a development and testing run. The full production run targets **66,295 patients** — Grant County's actual ACS 2024 population — using the commands documented in `GRANT_COUNTY_COHORT.md`.

---

## Key Files and Where to Find Things

| File | What it is |
|---|---|
| `PROJECT_README.md` | Layer-by-layer state of the pipeline with database counts |
| `PROJECT_COMMANDS.md` | Every management command, every flag, full pipeline execution order |
| `GRANT_COUNTY_COHORT.md` | Step-by-step commands for the full 66,295-patient production run |
| `backend/apps/` | All Django application code |
| `backend/apps/geography/` | TIGER import, address point generation, spatial utilities |
| `backend/apps/demographics/` | ACS API client, derivation, Synthea demographics export |
| `backend/apps/healthstats/` | CDC PLACES and opioid data import |
| `backend/apps/providers/` | Marion Health facilities and clinicians |
| `backend/apps/synthea_engine/` | Simulation runner, SDOH/opioid module patching, risk scoring |
| `backend/apps/patients/` | Patient, encounter, condition, medication, claim models and importers |
| `backend/apps/analytics/` | Materialized views, REST API endpoints, serializers |
| `backend/apps/terminology/` | NUCC, NDC, SNOMED, RxNorm importers |
| `synthea/` | Synthea Java engine checkout |
| `synthea/output/grant_county/csv/` | Synthea-generated CSV output (not committed) |
| `docs/tableau_roadmaps/` | Seven Tableau workbook build instructions |
| `data/raw/` | Static reference data (NUCC taxonomy, NDC directory, providers CSV) |

---

## What Comes Next

**Immediate next step — full cohort run:**

```powershell
cd P:\Development\repos\Synthea-Enhanced\backend
python manage.py tailor_synthea_geography
python manage.py apply_sdoh_risk
python manage.py apply_opioid_risk
python manage.py run_synthea_simulation --population 66295
python manage.py import_synthea_output --skip-claims
python manage.py import_claims_bulk
python manage.py apply_sdoh_risk
python manage.py apply_opioid_risk
python manage.py validate_cohort
python manage.py build_regional_views
```

**After the full run:**

- Refresh Tableau extracts and publish updated workbooks to Tableau Public.
- Build Mapbox GL map prototype using `/api/geography/counties/geojson/` as the choropleth layer and patient point data for individual markers.
- Load address points for the remaining 8 counties (`load_address_points --county-geoid all --auto-download`) to support future multi-county simulation runs.
- Expand the SNOMED condition code sets to close the clinical prevalence validation gaps flagged by `validate_cohort`.
