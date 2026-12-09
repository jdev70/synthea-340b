The Problem
Synthea generates patients with synthetic lat/lon coordinates and sets CITY to whatever city name it computed from its internal zipcodes.csv — which your tailor_synthea_geography command currently forces to "Grant County" (the NAME field is replaced with the county name). That propagates straight into patients_syntheticpatient.city.

You want each patient to have:

A real street address (from OpenAddresses or TIGER/Line address data)
A real city name (one of the incorporated places in Grant County — Marion, Gas City, Fairmount, Jonesboro, etc.)
Assignment done proportionately by population across those cities
Why Synthea Can't Do This Itself
Synthea picks a ZCTA centroid + jitter for the coordinate, then reads NAME from zipcodes.csv as the city. It has no concept of real street addresses at all — the address it emits (ADDRESS column) is a completely fake string like "185 Fake St". Fixing this inside Synthea would require forking its Java source. The right place to fix it is post-import in Django.

The Two-Part Solution
Part 1 — Load a real address point dataset into a new AddressPoint model
You already have the infrastructure (Place model, PostGIS, TIGER/Line import machinery). You need one more model and one more import command.

Source options (ranked by fit):

Source	What you get	Notes
OpenAddresses Indiana	LON, LAT, NUMBER, STREET, CITY, POSTCODE as CSV	Free, CC0, ~1.5M IN records. Download us/in/ from openaddresses.io/data. Filter to Grant County FIPS or bounding box.
TIGER/Line 2024 Address Range-Feature (tl_2024_18_addrfeat.zip)	Street ranges, not individual points	Less precise — you'd have to interpolate midpoints from ranges. Inferior to OpenAddresses for this use case.
TIGER/Line Feature Names + Edges	Road centerlines	You'd have to synthesize point-on-line. Not recommended.
Recommendation: OpenAddresses Indiana county extract. It gives you one row per structure, already geocoded, with real city names.

Part 2 — Implement the population-proportionate city assignment
The logic is:

Load all Place (TIGER/Line places) that intersect Grant County from the DB — these are your incorporated cities/towns.
For each place, get its ACS population from SyntheaDemographicDistribution (by geoid intersection) or fall back to aland as a proxy.
Build a weighted random sampler over places.
For each patient, pick a place, then pick a random AddressPoint within that place's polygon.
Concrete Implementation Plan
Step 1 — New AddressPoint model in geography/models.py
class AddressPoint(models.Model):
    number = models.CharField(max_length=20)
    street = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    postcode = models.CharField(max_length=20)
    geom = models.PointField(srid=4326, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["city"])]

No vintage_year, no GeoDataset FK — it's a physical address, not a Census boundary vintage.

Step 2 — New management command load_address_points.py
Downloads the OpenAddresses Indiana county-level CSV (or reads a local file), filters to Grant County bounding box, bulk-inserts into AddressPoint.

Step 3 — Modify import_synthea_output.py
Replace the placeholder hook at lines 45–51 with real logic:

# After resolving `bg` / `county` / `tract` / `zcta` for the patient:

real_addr = self.pick_address(geom)
if real_addr:
    row['ADDRESS'] = f"{real_addr.number} {real_addr.street}"
    row['CITY'] = real_addr.city
    row['ZIP'] = real_addr.postcode
    geom = real_addr.geom

Where pick_address is a method that:

Finds the Place (city polygon) that contains the patient's Synthea-assigned point.
If none, picks a Place by population weight.
Returns a random AddressPoint within that Place.