# Grant County Full-Population Cohort Run

> **Large-cohort note:** At 66,295 patients the `claims.csv` (~100 MB) and
> `claims_transactions.csv` (~1.1 GB) files are too large for the Python
> row-by-row importer to handle efficiently. Use the two-phase import below —
> `--skip-claims` on the main import, then `import_claims_bulk` for the
> financial tables.

## Population Target

| Source | Figure |
|---|---|
| ACS 2024 5-Year `B01001_001E` (county-level) | **66,295** |
| ZCTA-level aggregation (zipcodes.csv rows) | 67,979 |

Use **`66,295`** — this is the canonical `TOT_POP` value written into
`synthea/src/main/resources/geography/demographics.csv` (GEOID `18053`) by
`export_synthea_demographics`. Passing this as `--population` tells Synthea to
generate a cohort that exactly mirrors Grant County's real headcount.

> ⚠️ Synthea's output includes deceased patients alongside the alive target,
> so the raw CSV row count will be higher than 66,295 — expect roughly
> **73,000–75,000** total rows. Runtime will be substantial; plan accordingly.

---

## Commands

Run all commands from `backend/` with the `.venv` activated:

```powershell
cd P:\Development\repos\Synthea-Enhanced\backend
```

### Step 1 — Pre-flight

Run once before simulation to patch Synthea's internal JSON modules from real
Grant County rates. Safe to re-run (idempotent).

```powershell
python manage.py tailor_synthea_geography
python manage.py apply_sdoh_risk      # patches diabetes, hypertension, obesity, smoking, depression modules
python manage.py apply_opioid_risk    # patches opioid_addiction.json from Grant County overdose death rate
```

### Step 2 — Full-Population Simulation

```powershell
python manage.py run_synthea_simulation --population 66295
```

Output CSVs are written to `synthea/output/grant_county/csv/`.

### Step 3 — Import patients, encounters, conditions, medications

Use `--skip-claims` to skip the two large financial CSVs; they are loaded
separately in Step 4.

```powershell
python manage.py import_synthea_output --skip-claims
```

### Step 4 — Bulk-load claims and claim transactions

Uses PostgreSQL native `COPY` + `INSERT … SELECT` — no Python row iteration.

```powershell
python manage.py import_claims_bulk
```

**Flags (optional):**

| Flag | Purpose |
|---|---|
| `--skip-transactions` | Load `claims.csv` only; skip `claims_transactions.csv` |
| `--clear` | Truncate existing claim rows before loading (safe to re-run) |
| `--csv-dir <path>` | Override CSV directory (default: `synthea/output/grant_county/csv`) |

### Step 5 — Re-score and Validate

```powershell
python manage.py apply_sdoh_risk      # re-run post-import to score the new patients
python manage.py apply_opioid_risk    # re-run post-import to score the new patients
python manage.py validate_cohort
```

---

## What Each Step Does

| Command | Purpose |
|---|---|
| `tailor_synthea_geography` | Rewrites Synthea's `zipcodes.csv`, `fipscodes.csv`, and `demographics.csv` to Grant County ZCTAs and real city/town names |
| `apply_sdoh_risk` (pre-sim) | Patches 5 Synthea JSON modules to scale disease prevalence to CDC PLACES Grant County rates |
| `apply_opioid_risk` (pre-sim) | Scales `opioid_addiction.json` transition probabilities using Grant County overdose death rate vs. national baseline |
| `run_synthea_simulation --population 66295` | Invokes the Synthea Java engine for Indiana / Grant County at full county headcount |
| `import_synthea_output --skip-claims` | Spatially resolves patients, assigns real addresses, imports Encounters/Conditions/Medications; skips the two large financial CSVs |
| `import_claims_bulk` | Stages `claims.csv` and `claims_transactions.csv` via PostgreSQL `COPY`, then resolves integer FKs with a single `INSERT … SELECT` per table — no Python row iteration |
| `apply_sdoh_risk` (post-import) | Computes SDOH composite risk scores (0–100) for all imported patients using ACS block-group indicators |
| `apply_opioid_risk` (post-import) | Computes opioid risk scores (0–100) for all imported patients using PLACES rates and clinical flags |
| `validate_cohort` | Checks demographics vs. ACS targets (±5 pp), spatial coverage, risk score distribution, and terminology linkage |

## Why claims / claim_transactions are handled separately

| Factor | Python `bulk_create` | PostgreSQL `COPY` + `INSERT … SELECT` |
|---|---|---|
| `claims.csv` size | ~100 MB / ~500k rows | Same file |
| `claims_transactions.csv` size | ~1.1 GB / ~10–20M rows | Same file |
| FK resolution | Row-by-row dict lookup in Python | Single SQL `JOIN` in Postgres |
| Estimated time (66k cohort) | Hours | Seconds–minutes |
| Can `COPY` directly? | N/A | No — FKs are Django integer PKs, not Synthea UUIDs; staging table bridges the gap |

---

## Reference

- County FIPS: `18053`
- ACS vintage: 2024 5-Year
- Census variable: `B01001_001E` (Total Population)
- Synthea demographics file: `synthea/src/main/resources/geography/demographics.csv` — row 4
- Population source committed by: `export_synthea_demographics`
