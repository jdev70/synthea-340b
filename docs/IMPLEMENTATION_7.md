# Phase 8: Incorporating Local Health Measures & Perfecting Spatial Mapping

This phase focuses on utilizing the CDC PLACES dataset to scale the Synthea engine's baseline disease prevalence for Diabetes and Hypertension to match Grant County's real-world rates. We will also implement a PostGIS geometry fallback to guarantee 100% of generated synthetic patients are snapped to valid local block groups.

## User Review Required
> [!IMPORTANT]
> **Synthea Modification Target**: We are targeting **Diabetes** and **Hypertension** first as they are highly prevalent and directly impact the *Metabolic Syndrome* and *Cardiovascular* modules. 
> 
> **Smoking/Obesity**: Synthea assigns Smoking and Obesity based on general SDoH age brackets rather than singular percentage transitions. I recommend starting with Diabetes and Hypertension patching to prove out the SDoH risk multiplier, then expanding to Smoking/Obesity if desired. Does this approach work for you?

## Open Questions
> [!TIP]
> Synthea's default hypertension rate is around 45% for adults, and diabetes is ~9%. When we query the CDC PLACES data for Grant County, we will generate a multiplier (e.g. 1.2x if Grant County is higher than the national baseline). We will cap this multiplier at a reasonable limit (e.g., 2.0x) so that the simulation engine doesn't break due to 100% disease prevalence probabilities. Are you comfortable with a 2.0x cap on these multipliers?

## Proposed Changes

---

### Spatial Import Enhancements & Real-World Address Snapping

To ensure 100% spatial fidelity and prepare the dataset for Mapbox GL visualization, we will dramatically enhance how patient locations are assigned. Synthea natively generates random coordinates and fake string addresses ("123 Main St") which often place patients in lakes, forests, or non-residential zones.

**Our New Approach:**
1. **Snap to Nearest Block Group:** If a patient's generated coordinate falls slightly outside the exact county polygon boundary (due to ZIP code bounding box overlap), we will snap them to the closest valid Block Group inside their assigned county using PostGIS `Distance` calculations.
2. **Real-World Address Assignment:** We will create a mechanism to assign patients to *actual physical addresses*. We will provision a new `AddressPoint` geographic model. In a later phase, we can load a public address dataset (e.g., OpenAddresses or Indiana Geographic Information Office) into this model. During patient ingestion, we will query for a random real `AddressPoint` inside the patient's `BlockGroup` and overwrite their coordinate and street string.

#### [MODIFY] [import_synthea_output.py](file:///p:/Development/repos/Synthea-Enhanced/backend/apps/patients/management/commands/import_synthea_output.py)
- Update the `BlockGroup` matching query.
- If `geom__contains` returns `None`, fallback to `BlockGroup.objects.filter(county__name=assigned_county).annotate(distance=Distance('geom', patient_geom)).order_by('distance').first()`.
- Add a placeholder/utility function for Address Point assignment that we can wire up once the address point database is seeded.

---

### Local Health Risk Scaling

We will create a new management command similar to the Opioid patcher, which extracts Grant County CDC PLACES metrics and directly patches the core Synthea JSON state machine modules before simulation generation.

#### [NEW] [apply_sdoh_risk.py](file:///p:/Development/repos/Synthea-Enhanced/backend/apps/synthea_engine/management/commands/apply_sdoh_risk.py)
- Query `PlacesDataValue` for Grant County (`18053`) for `DIABETES` and `BPHIGH` measures.
- Calculate risk multipliers against Synthea's national baselines (Diabetes: ~8.8%, Hypertension: ~45.4%).
- Load `metabolic_syndrome_disease.json` and scale `Eventual_Diabetes` transition distributions across all races.
- Load `hypertension.json` and scale the `p_hypertension` variable distributions across all races.
- Save the patched JSON files.

## Verification Plan

### Automated Verification
- We will run the newly created `apply_sdoh_risk.py` script and verify that the JSON files were patched and the transition percentages increased according to the local CDC data.
- We will run `verify_spatial.py` after the next simulation ingest and confirm that the "Successfully matched Block Group" metric has hit **100.0%**.
