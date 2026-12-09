# Phase 6: Opioid Metrics Integration

This plan details the addition of a secondary data source for opioid statistics (CDC Provisional Overdose Death Counts) and the integration of these metrics into our Django models and Synthea simulations.

## Proposed Changes

We will fetch real-world opioid overdose statistics from the CDC and use them to scale the probability of opioid addiction and overdose dynamically within the Synthea engine.

### 1. New Ingestion Script for CDC Opioid Data
**`backend/apps/healthstats/management/commands/import_cdc_opioid.py`**
- We will query the CDC's VSRR Provisional County-Level Drug Overdose Death Counts (`gb4e-yj24`).
- We will extract the latest rolling 12-month provisional overdose counts for Indiana counties (specifically Grant County FIPS `18053`).
- We will calculate the Overdose Death Rate per 100,000 population (using our existing ACS `total_population` data).
- We will store this as a new Priority Measure within our existing `PlacesMeasure` and `PlacesDataValue` models (e.g., `measure_id="OPIOID_DEATH_RATE"`).

### 2. Synthea Simulation Configuration Update
**`backend/apps/synthea_engine/management/commands/apply_opioid_risk.py`**
- We will create a new pre-processing script to dynamically patch the Synthea `opioid_addiction.json` clinical module.
- **The Math:** We will compare the ingested Grant County Overdose Death Rate against the national baseline (~32 per 100k). If Grant County has a rate of 48 per 100k, the Risk Multiplier is `1.5`.
- **The Patch:** We will programmatically read `synthea/src/main/resources/modules/opioid_addiction.json`, find the transition distributions (e.g., the chance to transition from `End_Prescription_Towards_Misuse`, or the chance of `Directed_Use_Overdose`), and scale them by the Risk Multiplier. 

### 3. Simulation Re-run
**`backend/manage.py run_synthea_simulation`**
- We will re-run the Grant County simulation with the patched Opioid module to generate synthetic patients that explicitly reflect the real-world opioid severity of the county.

## Open Questions

> [!WARNING]
> **Data Scope and Re-Ingestion**
> Since we will be modifying the core probabilities in the Synthea `opioid_addiction.json` module, we will need to re-generate the synthetic patients and clear the database of the current 1,180 patients to prevent duplicate overlapping data. Is it acceptable to wipe the existing synthetic patients and re-generate them with the opioid logic applied?

> [!NOTE]
> **Dashboard Priority Measures**
> We will inject this data into the `PlacesMeasure` model so it sits alongside the CDC PLACES data. When we build the dashboard later, we can isolate this measure as a top-level "Priority Measure". Does this schema approach work for you?

## Verification Plan

### Automated Checks
- Run `python manage.py import_cdc_opioid` and verify that Grant County (FIPS 18053) is populated with a `PlacesDataValue`.
- Run `python manage.py apply_opioid_risk` and verify that `opioid_addiction.json` probabilities were successfully scaled without breaking JSON syntax.

### Manual Verification
- Re-run the Synthea simulation and verify it completes without errors.
- Query the generated patient data to confirm an increase in `Overdose` encounters or `Opioid Addiction` conditions compared to the baseline run.
