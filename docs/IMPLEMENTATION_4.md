# Phase 5: Synthea Engine Integration

This phase connects the curated Django backend with the Synthea Engine to generate the synthetic population and ingest it back into our spatial database for final validation and analytics.

## User Review Required
> [!IMPORTANT]
> **Synthea Output Format**: I propose we configure Synthea to output **CSV** (rather than FHIR). While FHIR is the healthcare standard for interoperability, CSV is drastically faster and easier to parse for bulk database ingestion and analytics modeling inside of Django. We can always re-run Synthea to output FHIR if you need to export the data to an external FHIR server later. Let me know if you agree.

> [!WARNING]
> **Data Generation Size**: By default, Synthea runs can take significant time for large populations. For the initial end-to-end integration test, I will configure the runner script to generate exactly `1000` patients in Grant County. We can increase this to the full population size once the pipeline is verified.

## Open Questions
> [!NOTE]
> Do you have any specific configuration properties for Synthea you'd like to override (e.g., mortality rates, specific module toggles), or should we stick to the defaults along with our custom geography and providers?

## Proposed Changes

### 1. `apps.demographics`
We need to generate Synthea's exact `demographics.csv` configuration file based on the ACS data we curated in Phase 2.
- **[NEW]** `backend/apps/demographics/management/commands/export_synthea_demographics.py`: This script will read from the `SyntheaDemographicDistribution` table and output the formatted `demographics.csv` replacing the default Synthea population counts and age/sex/race/income bins with our local truth.

### 2. `apps.synthea_engine`
We need a robust runner that prepares the environment and executes the Java engine.
- **[NEW]** `backend/apps/synthea_engine/management/commands/run_synthea_simulation.py`: This wrapper will:
  1. Copy `data/raw/hospitals.csv` and `data/raw/providers.csv` into `synthea/src/main/resources/providers/`.
  2. Copy the generated `demographics.csv` into `synthea/src/main/resources/geography/`.
  3. Execute the `run_synthea.bat` command natively via subprocess for `Indiana` and `Grant County`.

### 3. `apps.patients`
Once Synthea finishes generating the CSVs, we need to bring the synthetic patients back into Django, geolocating them to their respective Census Block Groups.
- **[MODIFY]** `backend/apps/patients/models.py`: 
  - Define `SyntheticPatient` (with `PointField` for home address).
  - Define `Encounter`, `Condition`, `Medication` mapped back to the `SyntheticPatient` and `Facility`/`Provider`.
- **[NEW]** `backend/apps/patients/management/commands/import_synthea_output.py`:
  - Parses Synthea's `patients.csv`, `encounters.csv`, and `conditions.csv`.
  - Performs a PostGIS `ST_Contains` spatial query using the patient's `LAT`/`LON` to assign them to their official Django `BlockGroup`, `Tract`, and `ZCTA`.

## Verification Plan
### Automated Verification
- Verify that `demographics.csv` matches the Synthea schema.
- Run the Synthea wrapper for `1000` patients and ensure it completes with exit code 0.
- Ensure the `import_synthea_output.py` successfully parses the records and that patients successfully intersect with Grant County Block Groups.

### Manual Verification
- Check the Django admin or database shell to confirm patients are spatially distributed and have accurate clinical histories.
