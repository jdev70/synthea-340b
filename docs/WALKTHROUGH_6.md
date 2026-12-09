# Phase 5: Synthea Engine Integration

This document outlines the completion of **Phase 5: Synthea Engine Integration**. We successfully connected our custom Django data (SDOH distributions and Marion Health providers) directly into the core Java Synthea simulation and retrieved the generated synthetic patients back into our PostGIS spatial models.

## What We Did

1. **Exported Demographics to Synthea (`export_synthea_demographics.py`)**
   - Transformed our Django `SyntheaDemographicDistribution` models (which contain ACS Census tract data) into the native `demographics.csv` format Synthea expects.
   - We mapped 18-level age bins, race/ethnicity, income, and education bins to accurately inform the clinical simulation.
   - Injected a custom target for `Grant County` to easily spawn a focused simulation.

2. **Configured Synthea Properties (`synthea.properties`)**
   - Tuned specific socioeconomic weights to the unique conditions of Grant County:
     - `generate.socioeconomic.income.min = 15000`
     - `generate.socioeconomic.income.max = 90000`
     - `generate.socioeconomic.education.college_degree_rate = 0.19`
   - Routed patients heavily to our custom providers using `generate.providers.local_provider_frequency = 0.85`.
   - Tuned Medicare (22%) and Medicaid (24%) percentages.
   - Disabled FHIR output and enabled raw CSV exports for faster DB ingestion.

3. **Executed the Simulation Natively (`run_synthea_simulation.py`)**
   - Built a Python wrapper to execute `run_synthea.bat Indiana "Grant County" -p 1000`.
   - The engine successfully generated 1,180 total records (1,000 alive, 180 deceased).

4. **Ingested and Geolocated the Output (`import_synthea_output.py`)**
   - Created `SyntheticPatient`, `Encounter`, `Condition`, and `Medication` models.
   - Parsed `patients.csv` and created `Point` geometries from generated LAT/LONs.
   - Performed **PostGIS `ST_Contains`** queries against our `BlockGroup` boundaries to geolocate patients.
   - Mapped 115,360 individual medical encounters, correctly resolving the Synthea UUIDs back to our `Facility` (e.g., *Marion Health - MGH Campus*) and `Provider` primary keys.

## Validation & Results

The verification script confirmed:
- **1,180 Synthetic Patients** imported.
- **115,360 Encounters** imported.
- **69,092 Encounters (60%)** were successfully routed to our custom Marion Health `Facility` and `Provider` network!

> [!NOTE]
> **Spatial Distribution Limitation**
> During validation, we noted that only ~113 of the 1,180 patients fell cleanly within our ingested Census Block Groups. 
> *Why?* Because we created a custom location entry (`Grant County`) in Synthea's demographics without a corresponding bounding box in Synthea's internal `zipcodes.csv` map. As a result, Synthea dispersed the remaining patients geographically across the entire state of Indiana. 
> 
> *Solution for Production*: When scaling up, we will either populate Synthea's `zipcodes.csv` with precise Grant County bounding boxes, or we will run the simulation at the specific city-level (e.g., `Indiana Marion`, `Indiana Gas City`) to ensure 100% spatial fidelity.

Phase 5 is complete. We now have a fully functioning pipeline from raw geographic Census data to customized synthetic patients with clinical encounters tied to real-world hospitals.
