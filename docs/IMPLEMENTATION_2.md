# Phase 3: Health Statistics (CDC PLACES) Implementation Plan

Implement the ingestion of CDC PLACES data at the County and ZCTA (and optionally Tract) levels. This provides localized disease prevalence and health behavior rates (e.g., diabetes, obesity, smoking) to inject real-world baseline risks into the synthetic patient generation logic.

## User Review Required

> [!WARNING]
> This plan introduces new models and management commands to `apps.healthstats`. Please verify that the data structure aligns with your downstream analytical and generation goals.

## Open Questions

> [!IMPORTANT]
> 1. **Data Ingestion Source**: Do you prefer to pull the data directly via the **CDC Socrata API** (requires no auth for small pulls, but we need the specific 2023/2024 dataset IDs like `swc5-untb`), or do you want to point the management command to **bulk CSVs** downloaded to the `data/raw/` folder?
> 2. **Tract-Level Data**: The roadmap mentioned tract-level PLACES is a "later" addition, but we can easily import it alongside County and ZCTA if we use the API. Should we include Tract data now?

## Proposed Changes

---

### `apps.healthstats.models`

I will define the following Django models to store the health statistics:

#### [MODIFY] [models.py](file:///P:/Development/repos/Synthea-Enhanced/backend/apps/healthstats/models.py)
- **`PlacesMeasure`**: Metadata about the specific CDC PLACES metric.
  - `measure_id`: e.g., `DIABETES`, `OBESITY`, `DEPRESSION`.
  - `description`: Human-readable label.
  - `category`: e.g., Health Outcomes, Prevention, Unhealthy Behaviors.
- **`PlacesDataValue`**: The actual statistical value for a geography.
  - `geoid`: CharField to link to County, Tract, or ZCTA.
  - `vintage_year`: The year of the data release.
  - `measure`: ForeignKey to `PlacesMeasure`.
  - `data_value`: Float representing the percentage prevalence.
  - `confidence_interval_low` / `confidence_interval_high`: Floats for the margin of error bounds.

### `apps.healthstats.management.commands`

I will create a management command to handle the import process:

#### [NEW] `import_cdc_places.py`
- A script to pull priority measures (`diabetes`, `hypertension`, `obesity`, `smoking`, `depression`, `lack of insurance`, etc.) for Indiana (`stateabbr='IN'`).
- It will filter to the target counties (and their corresponding ZCTAs/Tracts).
- It will cleanly map the API responses to the `PlacesMeasure` and `PlacesDataValue` tables.

## Verification Plan

### Automated Tests
- Basic data validation during the import to ensure all priority measures are properly captured and no NULL percentage values are silently saved without handling.

### Manual Verification
- We will run `python manage.py makemigrations healthstats` and `migrate`.
- We will run `python manage.py import_cdc_places` and verify row counts.
- We will query a sample geoid (e.g., Grant County `18053`) in the database to confirm it has prevalence percentages for Diabetes, Obesity, and Depression.
