# Phase 7: Tailoring Synthea Geography

This plan outlines the steps to tailor Synthea's core geography files (`demographics.csv`, `zipcodes.csv`, `fipscodes.csv`) strictly to our 9 location segments (Counties) and their 108 ZCTAs. This will perfectly resolve the spatial bounding box limitations we encountered in Phase 5 and ensure synthetic patients are strictly generated within our exact target borders.

## Proposed Changes

We will create a new Django management command that rewrites Synthea's base CSVs to map specifically to our ingested counties and ZCTAs.

### 1. New Command: `tailor_synthea_geography.py`
**`backend/apps/geography/management/commands/tailor_synthea_geography.py`**
- We will fetch all 108 ZCTAs and 9 Counties from our Django database.
- For each ZCTA, we will determine which County it belongs to using a spatial centroid intersection (e.g., `County.objects.filter(geom__contains=zcta.geom.centroid)`).
- **`zipcodes.csv`:** We will filter the original file, keeping only the 108 target ZCTAs. Crucially, we will replace the `NAME` column for these rows with `{county.name} County` (e.g., "Grant County"). This perfectly aligns with our `export_synthea_demographics.py` script and forces Synthea's bounding box logic to wrap the entire county rather than a single city!
- **`fipscodes.csv`:** We will filter the original file to only include the 108 target zip codes.
- **`demographics.csv`:** We will filter the demographics file (after our demographics export runs) to ONLY include our 9 counties and wipe out the rest of the US/Indiana. This guarantees Synthea will never spawn a patient outside our segments, even if run indiscriminately.

### 2. Execution Pipeline Update
We will update our pipeline to run this tailoring script before running the Synthea simulation.

## Open Questions

> [!WARNING]
> **Overwriting Base Synthea Files**
> This script will irreversibly overwrite the base `zipcodes.csv`, `fipscodes.csv`, and `demographics.csv` files inside the Synthea repository. While this makes Synthea perfectly tailored to our 9 counties, it means Synthea will *fail* to run for any other state or city unless you `git restore` those CSVs. Is this acceptable for the scope of this project?

> [!NOTE]
> **Spatial Assignment**
> Because ZIP codes (ZCTAs) occasionally cross county lines, we will assign each ZCTA to the County that contains its physical center point (centroid). This ensures every ZCTA is uniquely assigned to one of our 9 counties for Synthea's bounding boxes. Does this spatial logic sound correct?

## Verification Plan

### Automated Checks
- Run `python manage.py tailor_synthea_geography`.
- Inspect `zipcodes.csv` to ensure it only has ~108 rows and the `NAME` column lists our county names (e.g., "Grant County County").
- Inspect `demographics.csv` to ensure it only contains our 9 target counties.

### Manual Verification
- Re-run the Synthea simulation for Grant County.
- Import the new patients into our database.
- Run a PostGIS spatial query (`ST_Contains(Tract, Patient)`) to verify that near 100% of the generated patients now fall cleanly within our 9 target counties, rather than being globally dispersed!
