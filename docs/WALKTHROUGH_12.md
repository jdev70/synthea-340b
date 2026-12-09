# Phase 11: Continued SDoH Patches — Obesity, Smoking & Depression

Phase 11 extends the SDoH risk-patching pipeline to cover three additional CDC PLACES measures: Obesity, Current Smoking, and Depression. All five SDoH multipliers now run in a single `apply_sdoh_risk` invocation.

## What We Did

### 1. Extended `apply_sdoh_risk.py`

We refactored and expanded `backend/apps/synthea_engine/management/commands/apply_sdoh_risk.py` with three new patch methods, aligned to the same multiplier pattern established in Phase 8:

| Measure | CDC PLACES Key | Synthea Target File | Target Location |
|---|---|---|---|
| Diabetes | `DIABETES` | `metabolic_syndrome_disease.json` | `Non_Veteran_Diabetes_Prevalence` complex_transition |
| Hypertension | `BPHIGH` | `hypertension.json` | Racial/sex risk `value` fields |
| **Obesity** | `OBESITY` | `biometrics.yml` | `adult_weight_gain` range |
| **Smoking** | `CSMOKING` | `copd.json` | `Potential_COPD_Smoker` SES-stratified distributions |
| **Depression** | `DEPRESSION` | `encounter/depression_screening.json` | `PHQ-2` `distributed_transition` positive rate |

National baseline constants are now declared at the top of the file for transparency and future reuse:

```python
NATIONAL_DIABETES    = 0.088   # metabolic_syndrome_disease.json
NATIONAL_HTN         = 0.454   # hypertension.json
NATIONAL_OBESITY     = 0.315   # CDC/NCHS national adult obesity prevalence
NATIONAL_SMOKING     = 0.140   # COPD module designed around ~14%
NATIONAL_DEPRESSION  = 0.060   # depression_screening.json PHQ-2 baseline
```

### 2. Patch Details

#### Obesity → `biometrics.yml` (`adult_weight_gain`)

Synthea drives BMI through a weight-gain model in `biometrics.yml`. The `adult_weight_gain` range defines how many kilograms adults gain per year between ages 18–49. Scaling this range by the local obesity multiplier directly shifts the BMI distribution of all generated patients, causing more patients to cross the BMI ≥ 30 threshold that triggers the `Obesity` condition onset in `wellness_encounters.json`.

- Grant County obesity rate: **41.7%** vs. national baseline **31.5%** → **1.32×**
- Patched `[1.0, 2.0]` kg/yr → `[1.32, 2.65]` kg/yr

#### Smoking → `copd.json` (`Potential_COPD_Smoker`)

The `Potential_COPD_Smoker` state contains three SES-stratified `complex_transition` blocks (Low, Middle, High SES). Each block has disease-onset transitions (`Emphysema`, `Chronic_Bronchitis`) and a loop-back (`Potential_COPD_Smoker`). The patcher scales all disease-onset probabilities by the multiplier and rebalances the loop-back so each block still sums to 1.0.

- Grant County current-smoking rate: **19.7%** vs. national baseline **14.0%** → **1.41×**
- Example Low-SES block before: `{Emphysema: 0.008, Chronic_Bronchitis: 0.004, loop: 0.987}`
- Example Low-SES block after: `{Emphysema: 0.01126, Chronic_Bronchitis: 0.00563, loop: 0.98211}`

#### Depression → `encounter/depression_screening.json` (`PHQ-2`)

The `PHQ-2` state is the population-level entry point for depression screening. Its `distributed_transition` splits patients into `PHQ2 Positive` (historically 0.06 of screened adults) and `PHQ2 Negative`. A positive PHQ-2 triggers a full PHQ-9 assessment, which gates `Major depressive disorder` onset. Scaling the positive rate directly scales the proportion of patients who enter the depression diagnosis pathway.

- Grant County depression rate: **27.0%** vs. national baseline **6.0%** → **2.00× (capped)**
  - Grant County's exceptionally high depression burden (4.5× the national baseline) hits the 2.0× safety cap, preventing simulation instability.
- PHQ-2 positive rate: `0.0600` → `0.1200`

### 3. Run Output

```text
DIABETES     Grant County: 14.0%  Synthea baseline: 8.8%   -> Multiplier: 1.59x
BPHIGH       Grant County: 37.4%  Synthea baseline: 45.4%  -> Multiplier: 0.82x
OBESITY      Grant County: 41.7%  Synthea baseline: 31.5%  -> Multiplier: 1.32x
CSMOKING     Grant County: 19.7%  Synthea baseline: 14.0%  -> Multiplier: 1.41x
DEPRESSION   Grant County: 27.0%  Synthea baseline: 6.0%   -> Multiplier: 2.00x
DIABETES: patched metabolic_syndrome_disease.json (1.59x)
BPHIGH: patched hypertension.json (0.82x)
OBESITY: patched biometrics.yml adult_weight_gain [1.0,2.0] -> [1.32,2.65] (1.32x)
CSMOKING: patched copd.json Potential_COPD_Smoker transitions (1.41x)
DEPRESSION: patched depression_screening.json PHQ-2 positive rate 0.0600 -> 0.1200 (2.00x)
Successfully patched all 5 SDoH JSON modules.
```

## Grant County SDoH Snapshot

| Measure | Grant County | National Baseline | Multiplier | Direction |
|---|---|---|---|---|
| Diabetes | 14.0% | 8.8% | 1.59× | ↑ Higher burden |
| Hypertension | 37.4% | 45.4% | 0.82× | ↓ Lower burden |
| **Obesity** | **41.7%** | **31.5%** | **1.32×** | **↑ Higher burden** |
| **Smoking** | **19.7%** | **14.0%** | **1.41×** | **↑ Higher burden** |
| **Depression** | **27.0%** | **6.0%** | **2.00× (capped)** | **↑ Significantly higher burden** |
| Opioid Death Rate | 22.63/100k | 32.0/100k | 0.71× | ↓ Lower burden |

## Next Steps

With all five SDoH multipliers applied, the next action is to re-run the full simulation pipeline:

```powershell
# Apply all SDoH patches (idempotent — safe to re-run)
.\.venv\Scripts\python.exe backend\manage.py apply_sdoh_risk
.\.venv\Scripts\python.exe backend\manage.py apply_opioid_risk

# Re-generate synthetic patients
.\.venv\Scripts\python.exe backend\manage.py run_synthea_simulation

# Re-ingest and validate
.\.venv\Scripts\python.exe backend\manage.py import_synthea_output
```

After the next simulation run, validate that:
- Obesity-related condition counts have increased relative to the Phase 9 baseline
- COPD/smoking-related encounter counts have increased
- Depression-related encounter counts have increased (most noticeable shift due to 2.0× cap)

Future improvements:
- Multi-county SDoH patching: extend `apply_sdoh_risk` to accept a `--county` argument and loop over all 9 counties
- Add address-point snapping (OpenAddresses Indiana) for street-level patient placement
- Build the analytics app to compare synthetic aggregates against ACS and CDC PLACES ground truth
