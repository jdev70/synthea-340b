# Phase 4 Walkthrough: Marion Health Network

## Overview
We have successfully modeled and ingested the **Marion Health Network**, transforming a list of raw facility addresses and clinician directories into geospatial, Synthea-compatible data.

## Changes Made

1. **Provider Data Models (`apps.providers.models`)**
   - **`Facility`**: Represents a physical location (e.g., MGH Campus, Gas City Medical Office). Each facility has been geocoded to an exact PostGIS `PointField` and natively linked to its encompassing `County`, `Tract`, and `ZCTA` based on the geospatial foundations from Phase 1.
   - **`Provider`**: Represents individual clinicians (Doctors, PAs, APRNs) tied to their respective primary `Facility`.

2. **Ingestion Commands**
   - **`import_marion_health.py`**: Parsed the list of 30 core facilities, queried OpenStreetMap Nominatim for exact Longitude/Latitude coordinates, and stored them in Django. (Geoms that were missing from OpenStreetMap were manually patched using spatial proximity approximations).
   - **`import_marion_health_clinicians.py`**: Imported the 289 individual clinicians from the provided `marion_health_providers.csv` and mapped them to their local facilities (MGH Campus, Gas City, etc.) by analyzing their raw addresses.

3. **Synthea Exporter (`export_synthea_providers.py`)**
   - We created a script to dynamically dump the curated Django records into the strict CSV schemas required by the Synthea Engine.
   - The export generated `hospitals.csv` and `providers.csv` within the `data/raw/` directory.

## Validation Results
- **30 Facilities** and **289 Clinicians** are now loaded into the Django database.
- The exported `hospitals.csv` and `providers.csv` correctly contain the facility and provider UUIDs, geospatial coordinates (`lat`/`lon`), and required headers (`Id`, `name`, `address`, `city`, `state`, etc.).

> [!TIP]
> By formatting our own `hospitals.csv` and `providers.csv`, the Synthea Engine will intrinsically assign generated synthetic patients to these *exact* facilities during simulation runs based on physical proximity! We won't need complex post-processing to overwrite encounters; it happens natively!
