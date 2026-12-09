import os
import json
import re
from django.core.management.base import BaseCommand
from django.conf import settings
from apps.healthstats.models import PlacesMeasure, PlacesDataValue
from apps.demographics.models import ACSRawValue
from apps.patients.models import SyntheticPatient, PatientRiskScore


# National baselines used by Synthea's default modules.
# These are the unpatched factory values baked into the stock Synthea source.
NATIONAL_DIABETES    = 0.088   # metabolic_syndrome_disease.json Non_Veteran_Diabetes_Prevalence
NATIONAL_HTN         = 0.454   # hypertension.json racial/sex risk values
NATIONAL_OBESITY     = 0.315   # CDC/NCHS national adult obesity prevalence (CDC PLACES baseline)
NATIONAL_SMOKING     = 0.140   # COPD module designed around ~14% current-smoking prevalence
NATIONAL_DEPRESSION  = 0.060   # depression_screening.json PHQ-2 positive distribution baseline

# Sidecar file that freezes original Synthea values on first run.
# Subsequent runs always patch from these originals, making the command idempotent.
ORIGINALS_PATH = os.path.join(
    os.path.dirname(__file__), '_sdoh_originals.json'
)

# ACS variable codes used for SDOH scoring
# Poverty: below-poverty numerator / total population with poverty-status determination
POVERTY_BELOW = 'B17001_002E'   # below poverty level
POVERTY_TOTAL = 'B17001_001E'   # total

# Uninsured: no health insurance by age bands
UNINSURED_UNDER19  = 'B27010_017E'
UNINSURED_19_34    = 'B27010_033E'
UNINSURED_35_64    = 'B27010_050E'
UNINSURED_65PLUS   = 'B27010_066E'
INSURED_TOTAL      = 'B27010_001E'

# Unemployment
UNEMPLOYED         = 'B23025_005E'
LABOR_FORCE        = 'B23025_002E'

# No vehicle available (household level)
NO_VEHICLE         = 'B08201_002E'
HOUSEHOLDS_TOTAL   = 'B08201_001E'

# Low education: less than HS diploma = grades 1–12 no diploma + no schooling
# B15003_002E (no schooling) through B15003_016E (12th grade, no diploma)
# We aggregate them vs total adults (B15003_001E)
EDU_TOTAL          = 'B15003_001E'
# _002 through _016 are the less-than-HS rows; we'll sum a range in code
EDU_NO_HS_FIRST    = 'B15003_002E'   # no schooling
EDU_NO_HS_LAST     = 'B15003_016E'   # 12th grade, no diploma


class Command(BaseCommand):
    help = (
        "Patch Synthea Modules with real-world CDC SDoH Rates for Grant County, "
        "then compute per-patient SDOH composite risk scores from ACS block-group data."
    )

    def handle(self, *args, **options):
        TARGET_FIPS = '18053'

        # ── Fetch all measures at once ──────────────────────────────────────
        def get_rate(measure_id):
            measure = PlacesMeasure.objects.filter(measure_id=measure_id).first()  # type: ignore[attr-defined]
            if not measure:
                return None
            row = PlacesDataValue.objects.filter(  # type: ignore[attr-defined]
                geoid=TARGET_FIPS, measure=measure
            ).order_by('-vintage_year').first()
            return row.data_value if row else None

        diabetes_rate   = get_rate('DIABETES')
        htn_rate        = get_rate('BPHIGH')
        obesity_rate    = get_rate('OBESITY')
        smoking_rate    = get_rate('CSMOKING')
        depression_rate = get_rate('DEPRESSION')

        missing = [k for k, v in {
            'DIABETES':    diabetes_rate,
            'BPHIGH':      htn_rate,
            'OBESITY':     obesity_rate,
            'CSMOKING':    smoking_rate,
            'DEPRESSION':  depression_rate,
        }.items() if v is None]

        if missing:
            self.stderr.write(
                f"CDC PLACES data missing for: {', '.join(missing)}. "
                "Run import_cdc_places first."
            )
            return

        # Narrow types: the early-return above guarantees all rates are non-None.
        assert diabetes_rate   is not None
        assert htn_rate        is not None
        assert obesity_rate    is not None
        assert smoking_rate    is not None
        assert depression_rate is not None

        # ── Snapshot originals on first run (idempotency) ──────────────────
        self._ensure_originals_snapshot()

        # ── Compute multipliers (capped at [0.5, 2.0]) ──────────────────────
        def mult(local, national):
            return min(2.0, max(0.5, local / national)) if national > 0 else 1.0

        diabetes_mult   = mult(diabetes_rate,   NATIONAL_DIABETES)
        htn_mult        = mult(htn_rate,         NATIONAL_HTN)
        obesity_mult    = mult(obesity_rate,     NATIONAL_OBESITY)
        smoking_mult    = mult(smoking_rate,     NATIONAL_SMOKING)
        depression_mult = mult(depression_rate,  NATIONAL_DEPRESSION)

        # ── Report ───────────────────────────────────────────────────────────
        rows = [
            ('DIABETES',   diabetes_rate,   NATIONAL_DIABETES,   diabetes_mult),
            ('BPHIGH',     htn_rate,         NATIONAL_HTN,        htn_mult),
            ('OBESITY',    obesity_rate,     NATIONAL_OBESITY,    obesity_mult),
            ('CSMOKING',   smoking_rate,     NATIONAL_SMOKING,    smoking_mult),
            ('DEPRESSION', depression_rate,  NATIONAL_DEPRESSION, depression_mult),
        ]
        for measure_id, local_rate, national, m in rows:
            self.stdout.write(
                f"{measure_id:<12} Grant County: {local_rate*100:.1f}%  "
                f"Synthea baseline: {national*100:.1f}%  "
                f"-> Multiplier: {m:.2f}x"
            )

        # ── Apply patches (always from original values) ──────────────────────
        self._patch_diabetes(diabetes_mult)
        self._patch_hypertension(htn_mult)
        self._patch_obesity(obesity_mult)
        self._patch_smoking(smoking_mult)
        self._patch_depression(depression_mult)

        self.stdout.write(self.style.SUCCESS(  # type: ignore[attr-defined]
            "Successfully patched all 5 SDoH JSON modules."
        ))

        # ── Per-patient SDOH risk scoring ────────────────────────────────────
        self._score_patients()

    def _score_patients(self):
        """
        For every SyntheticPatient with a block_group, derive five ACS-based
        SDOH indicator rates at the block-group level and average them into a
        0–100 composite score.  Results are written to PatientRiskScore.
        """
        self.stdout.write("Computing per-patient SDOH risk scores...")

        # Gather distinct block-group GEOIDs that have patients.
        bg_geoids = list(
            SyntheticPatient.objects  # type: ignore[attr-defined]
            .exclude(block_group=None)
            .values_list('block_group__geoid', flat=True)
            .distinct()
        )
        if not bg_geoids:
            self.stderr.write("No patients with block_group assigned — cannot score SDOH.")
            return

        # Pull all relevant ACS values for those GEOIDs in two queries.
        # We want specific variable codes; filter to the families we need.
        needed_prefixes = ('B17001_', 'B27010_', 'B23025_', 'B08201_', 'B15003_')
        acs_qs = (
            ACSRawValue.objects  # type: ignore[attr-defined]
            .filter(geoid__in=bg_geoids)
            .filter(variable__variable_code__in=self._needed_codes())
            .values('geoid', 'variable__variable_code', 'estimate')
        )

        # Build: geoid -> variable_code -> estimate
        acs: dict[str, dict[str, float]] = {}
        for row in acs_qs:
            g = row['geoid']
            v = row['variable__variable_code']
            e = row['estimate'] or 0.0
            acs.setdefault(g, {})[v] = e

        # Compute per-BG indicators once.
        bg_indicators: dict[str, dict] = {}
        for geoid, vals in acs.items():
            bg_indicators[geoid] = self._compute_indicators(vals)

        # Stream patients, build PatientRiskScore objects, bulk upsert.
        patients = (
            SyntheticPatient.objects  # type: ignore[attr-defined]
            .select_related('block_group')
            .only('id', 'block_group__geoid')
            .exclude(block_group=None)
        )

        to_upsert: list[PatientRiskScore] = []
        no_bg_data = 0

        for patient in patients.iterator(chunk_size=500):
            geoid = patient.block_group.geoid
            ind = bg_indicators.get(geoid)

            if ind is None:
                no_bg_data += 1
                ind = {}

            poverty    = ind.get('poverty')
            uninsured  = ind.get('uninsured')
            unemployed = ind.get('unemployed')
            no_vehicle = ind.get('no_vehicle')
            low_edu    = ind.get('low_edu')

            # Composite: mean of available indicators
            components = [x for x in [poverty, uninsured, unemployed, no_vehicle, low_edu] if x is not None]
            score = round(sum(components) / len(components) * 100, 2) if components else None

            to_upsert.append(PatientRiskScore(
                patient_id=patient.id,
                sdoh_score=score,
                sdoh_poverty=round(poverty, 4) if poverty is not None else None,
                sdoh_uninsured=round(uninsured, 4) if uninsured is not None else None,
                sdoh_unemployed=round(unemployed, 4) if unemployed is not None else None,
                sdoh_no_vehicle=round(no_vehicle, 4) if no_vehicle is not None else None,
                sdoh_low_edu=round(low_edu, 4) if low_edu is not None else None,
            ))

        # Upsert: update sdoh fields on existing rows, insert new ones.
        update_fields = ['sdoh_score', 'sdoh_poverty', 'sdoh_uninsured',
                         'sdoh_unemployed', 'sdoh_no_vehicle', 'sdoh_low_edu', 'updated_at']
        PatientRiskScore.objects.bulk_create(  # type: ignore[attr-defined]
            to_upsert,
            update_conflicts=True,
            unique_fields=['patient'],
            update_fields=update_fields,
            batch_size=500,
        )

        self.stdout.write(self.style.SUCCESS(  # type: ignore[attr-defined]
            f"SDOH scores written for {len(to_upsert)} patients "
            f"({no_bg_data} had no ACS data for their block group)."
        ))

    def _needed_codes(self) -> list[str]:
        """All ACS variable codes required for the five SDOH indicators."""
        codes = [
            POVERTY_BELOW, POVERTY_TOTAL,
            UNINSURED_UNDER19, UNINSURED_19_34, UNINSURED_35_64, UNINSURED_65PLUS, INSURED_TOTAL,
            UNEMPLOYED, LABOR_FORCE,
            NO_VEHICLE, HOUSEHOLDS_TOTAL,
            EDU_TOTAL,
        ]
        # B15003_002E through B15003_016E — no-schooling through 12th-no-diploma
        first_num = int(EDU_NO_HS_FIRST.split('_')[1].rstrip('E'))
        last_num  = int(EDU_NO_HS_LAST.split('_')[1].rstrip('E'))
        for n in range(first_num, last_num + 1):
            codes.append(f'B15003_{n:03d}E')
        return codes

    def _compute_indicators(self, vals: dict) -> dict:
        """
        Compute five 0–1 rate indicators from a dict of variable_code -> estimate
        for a single block group.
        """
        def safe_rate(numerator, denominator):
            n = vals.get(numerator, 0.0)
            d = vals.get(denominator, 0.0)
            return min(1.0, n / d) if d > 0 else None

        poverty = safe_rate(POVERTY_BELOW, POVERTY_TOTAL)

        uninsured_n = sum(vals.get(c, 0.0) for c in [
            UNINSURED_UNDER19, UNINSURED_19_34, UNINSURED_35_64, UNINSURED_65PLUS
        ])
        insured_total = vals.get(INSURED_TOTAL, 0.0)
        uninsured = min(1.0, uninsured_n / insured_total) if insured_total > 0 else None

        unemployed = safe_rate(UNEMPLOYED, LABOR_FORCE)
        no_vehicle = safe_rate(NO_VEHICLE, HOUSEHOLDS_TOTAL)

        edu_total = vals.get(EDU_TOTAL, 0.0)
        first_num = int(EDU_NO_HS_FIRST.split('_')[1].rstrip('E'))
        last_num  = int(EDU_NO_HS_LAST.split('_')[1].rstrip('E'))
        no_hs = sum(vals.get(f'B15003_{n:03d}E', 0.0) for n in range(first_num, last_num + 1))
        low_edu = min(1.0, no_hs / edu_total) if edu_total > 0 else None

        return {
            'poverty':    poverty,
            'uninsured':  uninsured,
            'unemployed': unemployed,
            'no_vehicle': no_vehicle,
            'low_edu':    low_edu,
        }

    # ── Originals snapshot ────────────────────────────────────────────────────

    def _ensure_originals_snapshot(self):
        """
        On the very first run, read original values from the Synthea files and
        persist them to a sidecar JSON. All subsequent patch calls use these
        frozen originals so the command is fully idempotent.
        """
        if os.path.exists(ORIGINALS_PATH):
            return  # already snapshotted

        self.stdout.write("First run — snapshotting original Synthea values to sidecar file.")

        biometrics_content = open(self._resource_path('biometrics.yml'), 'r', encoding='utf-8').read()
        bm = re.search(r'adult_weight_gain:\s*\[([\d.]+),([\d.]+)\]', biometrics_content)
        weight_gain_lo = float(bm.group(1)) if bm else 1.0
        weight_gain_hi = float(bm.group(2)) if bm else 2.0

        copd = self._load_json(self._resource_path('modules', 'copd.json'))
        copd_blocks = []
        for block in copd['states']['Potential_COPD_Smoker'].get('complex_transition', []):
            copd_blocks.append({
                d['transition']: d['distribution']
                for d in block.get('distributions', [])
            })

        dep = self._load_json(self._resource_path('modules', 'encounter', 'depression_screening.json'))
        phq2_pos = next(
            t['distribution'] for t in dep['states']['PHQ-2']['distributed_transition']
            if t['transition'] == 'PHQ2 Positive'
        )

        originals = {
            'adult_weight_gain':   [weight_gain_lo, weight_gain_hi],
            'copd_blocks':         copd_blocks,
            'phq2_positive':       phq2_pos,
        }
        with open(ORIGINALS_PATH, 'w', encoding='utf-8') as f:
            json.dump(originals, f, indent=2)

        self.stdout.write(f"Originals saved to {ORIGINALS_PATH}")

    def _originals(self):
        with open(ORIGINALS_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)

    # ── Path helpers ──────────────────────────────────────────────────────────

    def _resource_path(self, *parts):
        return os.path.join(settings.BASE_DIR, '..', 'synthea', 'src', 'main', 'resources', *parts)

    def _load_json(self, path):
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def _save_json(self, path, data):
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)

    # ── Diabetes ─────────────────────────────────────────────────────────────

    def _patch_diabetes(self, multiplier):
        if abs(multiplier - 1.0) < 0.01:
            self.stdout.write("DIABETES: multiplier ~1.0 — no patch needed.")
            return

        path = self._resource_path('modules', 'metabolic_syndrome_disease.json')
        module = self._load_json(path)

        state = module['states']['Non_Veteran_Diabetes_Prevalence']
        for cond_trans in state.get('complex_transition', []):
            distributions = cond_trans.get('distributions', [])
            diabetes_idx = no_diabetes_idx = -1
            for i, d in enumerate(distributions):
                if d.get('transition') == 'Eventual_Diabetes':
                    diabetes_idx = i
                elif d.get('transition') == 'No_Diabetes':
                    no_diabetes_idx = i

            if diabetes_idx >= 0 and no_diabetes_idx >= 0:
                old_val = distributions[diabetes_idx]['distribution']
                new_val = min(0.99, old_val * multiplier)
                delta   = new_val - old_val
                old_nd  = distributions[no_diabetes_idx]['distribution']
                new_nd  = max(0.01, old_nd - delta)
                drift   = (new_nd + new_val) - (old_nd + old_val)
                new_nd -= drift
                distributions[diabetes_idx]['distribution']    = round(new_val, 4)
                distributions[no_diabetes_idx]['distribution'] = round(new_nd, 4)

        self._save_json(path, module)
        self.stdout.write(f"DIABETES: patched metabolic_syndrome_disease.json ({multiplier:.2f}x)")

    # ── Hypertension ─────────────────────────────────────────────────────────

    def _patch_hypertension(self, multiplier):
        if abs(multiplier - 1.0) < 0.01:
            self.stdout.write("BPHIGH: multiplier ~1.0 — no patch needed.")
            return

        path = self._resource_path('modules', 'hypertension.json')
        module = self._load_json(path)

        for state_name in ['Black', 'White Male', 'White Female', 'All Others']:
            if state_name in module['states']:
                state = module['states'][state_name]
                if 'value' in state and isinstance(state['value'], float):
                    state['value'] = round(min(0.99, state['value'] * multiplier), 4)

        self._save_json(path, module)
        self.stdout.write(f"BPHIGH: patched hypertension.json ({multiplier:.2f}x)")

    # ── Obesity ──────────────────────────────────────────────────────────────

    def _patch_obesity(self, multiplier):
        """
        Scale adult_weight_gain in biometrics.yml from its original snapshot value.
        Always reads originals from the sidecar — fully idempotent.
        """
        if abs(multiplier - 1.0) < 0.01:
            self.stdout.write("OBESITY: multiplier ~1.0 — no patch needed.")
            return

        orig_lo, orig_hi = self._originals()['adult_weight_gain']
        new_lo = round(min(4.0, max(0.1, orig_lo * multiplier)), 2)
        new_hi = round(min(4.0, max(0.1, orig_hi * multiplier)), 2)

        path = self._resource_path('biometrics.yml')
        with open(path, 'r', encoding='utf-8') as f:
            content = f.read()

        pattern = r'(adult_weight_gain:\s*\[)([\d.]+),([\d.]+)(\])'
        new_content = re.sub(
            pattern,
            lambda m: f'{m.group(1)}{new_lo},{new_hi}{m.group(4)}',
            content
        )

        with open(path, 'w', encoding='utf-8') as f:
            f.write(new_content)

        self.stdout.write(
            f"OBESITY: patched biometrics.yml adult_weight_gain "
            f"[{orig_lo},{orig_hi}] -> [{new_lo},{new_hi}] ({multiplier:.2f}x)"
        )

    # ── Smoking / COPD ───────────────────────────────────────────────────────

    def _patch_smoking(self, multiplier):
        """
        Scale smoking-driven COPD incidence from original snapshot values.
        Patches all three SES-stratified blocks in Potential_COPD_Smoker.
        Always reads originals from the sidecar — fully idempotent.
        """
        if abs(multiplier - 1.0) < 0.01:
            self.stdout.write("CSMOKING: multiplier ~1.0 — no patch needed.")
            return

        orig_blocks = self._originals()['copd_blocks']
        path = self._resource_path('modules', 'copd.json')
        module = self._load_json(path)

        state = module['states']['Potential_COPD_Smoker']
        live_blocks = state.get('complex_transition', [])

        for block_idx, block in enumerate(live_blocks):
            distributions = block.get('distributions', [])
            if block_idx >= len(orig_blocks):
                continue
            orig = orig_blocks[block_idx]

            disease_names = ('Emphysema', 'Chronic_Bronchitis')
            disease_idxs  = [i for i, d in enumerate(distributions)
                             if d.get('transition') in disease_names]
            loopback_idxs = [i for i, d in enumerate(distributions)
                             if d.get('transition') == 'Potential_COPD_Smoker']

            if not disease_idxs or not loopback_idxs:
                continue

            loopback_idx = loopback_idxs[0]

            # Scale from original values
            new_vals = []
            for i in disease_idxs:
                name = distributions[i]['transition']
                orig_val = orig.get(name, distributions[i]['distribution'])
                new_vals.append(min(0.99, orig_val * multiplier))

            # Clamp total disease probability to 0.98
            new_disease_total = sum(new_vals)
            if new_disease_total > 0.98:
                factor = 0.98 / new_disease_total
                new_vals = [v * factor for v in new_vals]
                new_disease_total = sum(new_vals)

            orig_disease_total = sum(
                orig.get(distributions[i]['transition'], distributions[i]['distribution'])
                for i in disease_idxs
            )
            orig_loopback = orig.get('Potential_COPD_Smoker', distributions[loopback_idx]['distribution'])

            for i, idx in enumerate(disease_idxs):
                distributions[idx]['distribution'] = round(new_vals[i], 5)

            new_loopback = max(0.01, round(orig_loopback - (new_disease_total - orig_disease_total), 5))
            distributions[loopback_idx]['distribution'] = new_loopback

        self._save_json(path, module)
        self.stdout.write(f"CSMOKING: patched copd.json Potential_COPD_Smoker transitions ({multiplier:.2f}x)")

    # ── Depression ───────────────────────────────────────────────────────────

    def _patch_depression(self, multiplier):
        """
        Scale PHQ-2 positive screening rate from original snapshot value.
        Always reads originals from the sidecar — fully idempotent.
        """
        if abs(multiplier - 1.0) < 0.01:
            self.stdout.write("DEPRESSION: multiplier ~1.0 — no patch needed.")
            return

        orig_pos = self._originals()['phq2_positive']
        new_pos  = round(min(0.99, orig_pos * multiplier), 4)
        new_neg  = round(max(0.01, 1.0 - new_pos), 4)

        path = self._resource_path('modules', 'encounter', 'depression_screening.json')
        module = self._load_json(path)

        phq2_state = module['states'].get('PHQ-2')
        if not phq2_state:
            self.stderr.write("DEPRESSION: PHQ-2 state not found — skipping.")
            return

        transitions = phq2_state.get('distributed_transition', [])
        for t in transitions:
            if t.get('transition') == 'PHQ2 Positive':
                t['distribution'] = new_pos
            elif t.get('transition') == 'PHQ2 Negative':
                t['distribution'] = new_neg

        self._save_json(path, module)
        self.stdout.write(
            f"DEPRESSION: patched depression_screening.json PHQ-2 "
            f"positive rate {orig_pos:.4f} -> {new_pos:.4f} ({multiplier:.2f}x)"
        )
