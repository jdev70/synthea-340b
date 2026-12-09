# Phase 4: Marion Health Network Implementation Plan

Synthea uses a list of providers/hospitals to route synthetic patients to care facilities based on geographic proximity. By configuring this layer first, we guarantee Synthea will natively assign generated patients to actual Marion Health locations.

## User Review Required

> [!IMPORTANT]  
> Please review the core facility list below. I've gathered these from Marion Health's online directory. Are there any critical locations missing, or any that should be excluded?
> 
> **Core Hospitals/ER:**
> - Marion Health – MGH Campus (441 N. Wabash Ave., Marion, IN)
> - Marion Health – East Campus (911 Marion Health Drive, Gas City, IN)
> 
> **Primary/Urgent Care:**
> - MGH Express Urgent Care (1130 N. Baldwin Ave., Marion, IN)
> - Marion Health Family Medicine Residency Clinic (1411 W. Bella Drive, Marion, IN)
> - Fairmount Medical Associates (157 W. 8th St., Fairmount, IN)
> - Gas City Medical Office (4781 Kay Bee Dr., Gas City, IN)
> - Additional clinics in Converse, North Marion, South Marion, and Swayzee.

## Open Questions

> [!WARNING]
> Do you want to generate a `providers.csv` directly from Django for the Synthea Engine to consume, or do you want Synthea to generate generic providers and we simply overwrite the generic encounters with Marion Health ones during post-processing? (I highly recommend exporting to `providers.csv` to feed *into* Synthea).

## Proposed Changes

---

### `apps.providers.models`

I will create models to store the curated provider network.

#### [NEW] `Facility`
- `name`: string
- `facility_type`: choices (Hospital, Urgent Care, Primary Care, etc.)
- `address`, `city`, `state`, `zip`
- `geom`: PointField (PostGIS explicit coordinates)
- ForeignKeys to `County`, `Tract`, and `ZCTA` (assigned geospatially)
- `service_lines`: JSON list (e.g., `["diabetes", "behavioral health", "cardiovascular"]`)

### `apps.providers.management.commands`

#### [NEW] `import_marion_health.py`
- A management command that acts as a hardcoded seed script (or loads a CSV) containing the Marion Health locations, their precise geocoded coordinates (Lat/Lng), and their associated service lines.
- It will automatically intersect the location's `Point` with the `apps.geography` layers to natively assign the `County`, `Tract`, and `ZCTA` fields without manual entry.

#### [NEW] `export_synthea_providers.py`
- A script to export the curated `Facility` models into the exact `providers.csv` schema expected by the Synthea Engine. This will be consumed in Phase 5.

## Verification Plan

### Automated Tests
- N/A

### Manual Verification
- Run `python manage.py import_marion_health`.
- Verify the Django database contains the facilities and that the geocoding successfully linked them to Grant County (or neighboring) geographies.
- Test `export_synthea_providers` and ensure the CSV format matches Synthea expectations.
