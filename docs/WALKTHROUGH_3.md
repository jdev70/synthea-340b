# CDC PLACES Implementation Walkthrough

The **Phase 3: Health Statistics** ingestion pipeline is now fully implemented and successfully tested. We are now importing 2024 CDC PLACES data into the database to serve as a baseline for health condition prevalences in the simulated geographies.

## What was Changed

1. **Models Added (`apps.healthstats.models`)**
   - **`PlacesMeasure`**: Defines the specific CDC PLACES metric being tracked (e.g., `DIABETES`, `OBESITY`, `DEPRESSION`, `CSMOKING`).
   - **`PlacesDataValue`**: Stores the raw percentage prevalence for a specific geography (`geoid`), including the upper and lower margin-of-error bounds (confidence limits).

2. **Ingestion Commands (`import_cdc_places` & `import_cdc_opioid`)**
   - We created `import_cdc_places.py` to seamlessly connect to the CDC Socrata APIs for the **2024 PLACES releases**.
   - We also created `import_cdc_opioid.py` to fetch Provisional Drug Overdose Death Counts from the CDC VSRR dataset, and convert them to an overdose death rate.
   - It iterates through our target geographies (the 9 local Indiana counties, 114 tracts, and 108 ZCTAs) and pulls all relevant statistics.
   - We explicitly query for the "Crude Prevalence" (`CrdPrv`) data types to get raw, unadjusted real-world population rates.
   - For ZCTAs, which do not strictly adhere to state boundaries in the CDC APIs, we implemented a targeted SoQL query to explicitly fetch only the 108 ZCTAs relevant to the 9 target counties.

## Validation Results

- Both data models were migrated into your local database.
- The `import_cdc_places` job successfully polled the 3 required Socrata datasets (`County`, `Tract`, `ZCTA`).
- The `import_cdc_opioid` job successfully ingested and computed Overdose Death Rates for all target geographies.
- **All specified Priority Measures** were mapped correctly:
  - Diabetes
  - High Blood Pressure
  - Obesity
  - Current Smoking
  - Depression
  - Poor Mental Health
  - Poor Physical Health
  - Lack of Health Insurance
  - Routine Checkup
  - Overdose Death Rate (Opioid/Drug-related)

> [!TIP]
> This health statistical data will be immensely useful for adjusting the baseline `SyntheaDemographicDistribution` attributes or explicitly overriding module transition probabilities (like adjusting the base chance of developing Diabetes to perfectly match the local Indiana county's prevalence).

## Next Steps

With both Demographics (Phase 2) and Health Statistics (Phase 3) fully ingested, the database now has a robust representation of real-world local populations! The next phase is to use this data to bootstrap or configure the **Synthea Engine**.
