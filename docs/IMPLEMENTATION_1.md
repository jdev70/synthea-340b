# ACS Demographics Ingestion Plan

Implement the ACS ingestion for the 2024 ACS 5-year data at the block-group, tract, and county levels. The goal is to download core demographic tables, store the raw Census data, and then derive distributions that can be consumed by the Synthea engine.

## User Review Required

> [!WARNING]
> This plan introduces new models and a management command to fetch and store ACS data. Please review the proposed model schema to ensure it captures the distinction between "raw census values" and "derived synthea distributions" as intended.

## Open Questions

> [!IMPORTANT]
> 1. **Census API Key**: Do you have a Census API key to use for the ingestion script, or should we rely on the default unauthenticated public limits (which might throttle if we pull many tables)?
> 2. **Target Geographies**: Do you want the ingestion command to dynamically fetch data for the 9 target counties based on what is currently loaded in the `geography` app, or hardcode the FIPS codes?

## Proposed Changes

---

### `apps.demographics.models`

I will add the following models to `backend/apps/demographics/models.py`:

#### [MODIFY] [models.py](file:///P:/Development/repos/Synthea-Enhanced/backend/apps/demographics/models.py)
- **`ACSTable`**: Metadata about the Census tables (e.g., `B01001`).
- **`ACSVariable`**: Definitions for individual variables (e.g., `B01001_001E`). Links to `ACSTable`.
- **`ACSRawValue`**: Stores the raw Census data. 
  - Fields: `geoid` (indexed string to match geography layer), `vintage_year`, `variable` (ForeignKey to `ACSVariable`), `estimate` (float/int), `moe` (margin of error).
- **`SyntheaDemographicDistribution`**: Derived fields to hold Synthea-compatible probability distributions for a given `geoid` and `vintage_year`.
  - E.g., `geoid`, `vintage_year`, `age_distribution` (JSON), `race_distribution` (JSON), `income_distribution` (JSON).

### `apps.demographics.management.commands`

I will create two new Django management commands to orchestrate the pipeline:

#### [NEW] `import_acs_data.py`
- A script to fetch data from the US Census API for Indiana (State `18`) and the target counties (`18009`, `18035`, `18053`, `18067`, `18069`, `18103`, `18159`, `18169`, `18179`).
- Will fetch block-group, tract, and county level data for the required tables (B01001, B02001, B03002, B19001, B17001, B15003, B27010, B23025, B08301, B08201, B18101).
- Populates `ACSTable`, `ACSVariable`, and `ACSRawValue`.

#### [NEW] `derive_synthea_demographics.py`
- A script to calculate the normalized percentages and distributions required by Synthea from the raw ACS counts, populating the `SyntheaDemographicDistribution` model.

## Verification Plan

### Automated Tests
- The commands will be tested locally for data correctness. I'll write some unit tests or assertions to ensure the sum of percentage distributions in `SyntheaDemographicDistribution` equals 1.0 (or 100%).

### Manual Verification
- We will run the migration for the new models.
- We will run `python manage.py import_acs_data` and verify the row counts in `ACSRawValue`.
- We will run `python manage.py derive_synthea_demographics` and inspect the JSON distributions for Grant County to ensure they represent reasonable demographic structures.
