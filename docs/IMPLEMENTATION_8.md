# Mega-Phase: Network, Demographics, and SDoH

Since you selected all three options, we will execute them sequentially as Phases 9, 10, and 11. This implementation plan outlines the architecture for all three phases. 

## User Review Required
> [!IMPORTANT]
> **Data Sequencing:** Because we are going to import real Marion Health facilities into the Django database, we will need to re-run the Synthea simulation ingestion command (`import_synthea_output.py`) afterwards so that the 106,000 generated medical encounters link correctly to the new `Facility` records instead of remaining anonymous.

## Open Questions
> [!TIP]
> For the ACS Demographics pipeline (Phase 10), downloading the massive Census tables manually is tedious. I plan to build a lightweight Python Census API client in Django to automatically query the Census Bureau for our 9 target counties and pull down the Block Group tables (Income, Age/Sex, Race, Education). Does building an API client sound good, or would you prefer to download static CSVs?

## Proposed Changes

---

### Phase 9: Marion Health Provider Network
We will build the ingestion script to load your raw Marion Health CSVs into the Django Geo-Database.

#### [NEW] [import_marion_health.py](file:///p:/Development/repos/Synthea-Enhanced/backend/apps/providers/management/commands/import_marion_health.py)
- Parse `data/raw/hospitals.csv` and create PostGIS `Facility` records with exact `Point` geometries.
- Perform a spatial join on insertion to link each facility to its canonical `County`, `Tract`, `BlockGroup`, and `ZCTA`.
- Parse `data/raw/marion_health_providers.csv` and populate the `Provider` model, mapping licensing types and professions.
- Re-run `import_synthea_output.py` to link synthetic patient encounters to the new facilities.

---

### Phase 10: ACS Demographics Pipeline
We will lay the foundation for overriding Synthea's default demographic generation by fetching real block-group demographics.

#### [NEW] [acs_client.py](file:///p:/Development/repos/Synthea-Enhanced/backend/apps/demographics/utils/acs_client.py)
- A utility to query the US Census API for 2024 ACS 5-Year Detail Tables.
- Focus on Core Tables: `B01001` (Age/Sex), `B02001` (Race), `B19001` (Income).

#### [NEW] [import_acs_demographics.py](file:///p:/Development/repos/Synthea-Enhanced/backend/apps/demographics/management/commands/import_acs_demographics.py)
- A Django management command that uses the `acs_client` to fetch data for all Block Groups inside our 9 target counties and saves them to a new `DemographicProfile` model.

---

### Phase 11: Continued SDoH Patches
We will expand the risk scaling logic from Phase 8 to include Obesity, Smoking, and Mental Health (Depression) using CDC PLACES.

#### [MODIFY] [apply_sdoh_risk.py](file:///p:/Development/repos/Synthea-Enhanced/backend/apps/synthea_engine/management/commands/apply_sdoh_risk.py)
- Add CDC queries for `OBESITY`, `CSMOKING`, and `DEPRESSION`.
- Patch the respective Synthea SDoH thresholds in the engine configurations to match the calculated local Grant County multipliers.

## Verification Plan

### Automated Verification
- **Phase 9**: Ensure `Facility.objects.count() == 30` and `Provider.objects.count() == 290`. Verify Encounters are correctly linked to facilities.
- **Phase 10**: Verify Block Groups have populated `DemographicProfile` records.
- **Phase 11**: Verify SDoH multipliers are applied to Synthea configurations.
