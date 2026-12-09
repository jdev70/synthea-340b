import os
import json
from django.core.management.base import BaseCommand
from django.conf import settings
from django.db.models import Exists, OuterRef
from apps.healthstats.models import PlacesMeasure, PlacesDataValue
from apps.patients.models import SyntheticPatient, Condition, Medication, PatientRiskScore


# National baselines for relative-risk comparisons
NATIONAL_SMOKING_RATE    = 0.140   # 14% current smoking — CDC NCHS
NATIONAL_DEPRESSION_RATE = 0.060   # 6%  depression screening baseline
NATIONAL_OPIOID_RATE     = 0.00032 # ~32 per 100k overdose death rate — CDC 2022

# SNOMED CT codes that indicate opioid use disorder or opioid-related condition
OPIOID_CONDITION_CODES = {
    '5602001',    # Opioid abuse
    '75544000',   # Opioid dependence
    '145121000',  # Opioid-related disorder
    '231477003',  # Opioid dependence (alternate)
    '703848009',  # Opioid use disorder
    '1086471000', # Opioid use disorder, mild
    '1086491000', # Opioid use disorder, moderate
    '1086501000', # Opioid use disorder, severe
    '414730003',  # Overdose of opioid drug
    '55680006',   # Drug overdose
}

# RxNorm ingredient concept IDs for common opioid medications
# These cover the most prevalent opioids in Synthea modules
OPIOID_RX_CODES = {
    '1049502',  # 12 HR Oxycodone Hydrochloride
    '1049544',  # Oxycodone
    '1049574',  # Oxycodone / Acetaminophen
    '1049621',  # Hydrocodone / Acetaminophen
    '1049625',  # Hydrocodone Bitartrate
    '1049685',  # Morphine Sulfate
    '237594',   # Morphine
    '435',      # Morphine Sulfate (NDA)
    '892297',   # Methadone
    '993781',   # Buprenorphine / Naloxone
    '993800',   # Buprenorphine
    '1010600',  # Tramadol
    '2268010',  # Codeine
    '1666831',  # Fentanyl patch
    '4337',     # Fentanyl
    '41493',    # Naloxone
    '319864',   # Naltrexone
}


class Command(BaseCommand):
    help = (
        "Patch Synthea opioid module with CDC overdose rates for Grant County, "
        "then compute per-patient opioid risk scores from PLACES data and clinical flags."
    )

    def handle(self, *args, **options):
        TARGET_FIPS = '18053'

        # ── 1. Fetch PLACES measures ─────────────────────────────────────────
        def get_rate(measure_id):
            measure = PlacesMeasure.objects.filter(measure_id=measure_id).first()  # type: ignore[attr-defined]
            if not measure:
                return None
            row = PlacesDataValue.objects.filter(  # type: ignore[attr-defined]
                geoid=TARGET_FIPS, measure=measure
            ).order_by('-vintage_year').first()
            return row.data_value if row else None

        opioid_rate    = get_rate('OPIOID_DEATH')
        smoking_rate   = get_rate('CSMOKING')
        depression_rate = get_rate('DEPRESSION')

        if opioid_rate is None:
            self.stderr.write("OPIOID_DEATH measure not found. Run import_cdc_opioid first.")
            return
        if smoking_rate is None or depression_rate is None:
            self.stderr.write("CSMOKING or DEPRESSION missing. Run import_cdc_places first.")
            return

        # ── 2. Patch Synthea opioid JSON module ──────────────────────────────
        multiplier = max(0.5, min(10.0, opioid_rate / NATIONAL_OPIOID_RATE))

        self.stdout.write(f"Grant County Opioid Rate: {opioid_rate * 100000:.2f} per 100k")
        self.stdout.write(f"Calculated Synthea Risk Multiplier: {multiplier:.2f}x")

        if abs(multiplier - 1.0) < 0.01:
            self.stdout.write("Multiplier is ~1.0, no patch necessary.")
        else:
            self._patch_opioid_module(multiplier)

        # ── 3. Per-patient opioid risk scores ────────────────────────────────
        self._score_patients(opioid_rate, smoking_rate, depression_rate)

    def _patch_opioid_module(self, multiplier: float):
        module_path = os.path.join(
            settings.BASE_DIR, '..', 'synthea', 'src', 'main', 'resources',
            'modules', 'opioid_addiction.json'
        )

        with open(module_path, 'r', encoding='utf-8') as f:
            module = json.load(f)

        def scale_transition(state_name, target_transition_name, fallback_transition_name):
            state = module['states'][state_name]
            transitions = state['distributed_transition']

            target_idx = fallback_idx = -1
            for i, t in enumerate(transitions):
                if t.get('transition') == target_transition_name:
                    target_idx = i
                elif t.get('transition') == fallback_transition_name:
                    fallback_idx = i

            if target_idx >= 0 and fallback_idx >= 0:
                old_val = transitions[target_idx]['distribution']
                new_val = min(0.99, old_val * multiplier)
                delta   = new_val - old_val
                fallback_val = transitions[fallback_idx]['distribution']
                new_fallback = max(0.01, fallback_val - delta)
                if new_fallback < 0.01:
                    new_fallback = 0.01
                    new_val = fallback_val + old_val - 0.01
                transitions[target_idx]['distribution']  = new_val
                transitions[fallback_idx]['distribution'] = new_fallback
                self.stdout.write(
                    f"Patched {state_name}: {target_transition_name} "
                    f"{old_val} -> {new_val:.5f}"
                )

        scale_transition('Directed_Use', 'End_Prescription_Towards_Misuse', 'Directed_Use')
        scale_transition('Misuse', 'Active_Addiction_Symptom_Onset', 'Misuse')
        scale_transition('Directed_Use_Overdose_Encounter', 'Death', 'End_Directed_Use_Overdose')
        scale_transition('Misuse_Overdose_Encounter', 'Death', 'End_Misuse_Overdose')
        scale_transition('Addiction_Overdose_Encounter', 'Death', 'Addiction_CarePlan_Selector')

        with open(module_path, 'w', encoding='utf-8') as f:
            json.dump(module, f, indent=2)

        self.stdout.write(self.style.SUCCESS("Successfully patched opioid_addiction.json"))  # type: ignore[attr-defined]

    def _score_patients(
        self,
        opioid_rate: float,
        smoking_rate: float,
        depression_rate: float,
    ):
        """
        Compute a 0–100 opioid risk score for every SyntheticPatient.

        Score components (each contributes up to 25 points):
          1. Area opioid death rate relative to national baseline (0–25)
          2. County smoking rate above national average (0 or 12.5)
             + County depression rate above national average (0 or 12.5)
          3. Patient has an opioid-related condition (0 or 25)
          4. Patient has an opioid prescription/medication (0 or 25)
        """
        self.stdout.write("Computing per-patient opioid risk scores...")

        smoking_above_avg    = smoking_rate    > NATIONAL_SMOKING_RATE
        depression_above_avg = depression_rate > NATIONAL_DEPRESSION_RATE

        # Area component: linear scale — national rate → 25 pts, 3× national → 75 pts
        area_pts = min(25.0, (opioid_rate / NATIONAL_OPIOID_RATE) * 25.0 / 3.0)

        # Flag component: up to 25 pts combined
        flag_pts = 0.0
        if smoking_above_avg:
            flag_pts += 12.5
        if depression_above_avg:
            flag_pts += 12.5

        # Annotate all patients with condition/rx flags in one pass
        has_opioid_condition = Condition.objects.filter(  # type: ignore[attr-defined]
            patient=OuterRef('pk'),
            code__in=OPIOID_CONDITION_CODES,
        )
        has_opioid_rx = Medication.objects.filter(  # type: ignore[attr-defined]
            patient=OuterRef('pk'),
            code__in=OPIOID_RX_CODES,
        )

        patients_qs = SyntheticPatient.objects.annotate(  # type: ignore[attr-defined]
            flag_condition=Exists(has_opioid_condition),
            flag_rx=Exists(has_opioid_rx),
        ).only('id')

        to_upsert: list[PatientRiskScore] = []

        for patient in patients_qs.iterator(chunk_size=500):
            clinical_pts = 0.0
            if patient.flag_condition:  # type: ignore[attr-defined]
                clinical_pts += 25.0
            if patient.flag_rx:  # type: ignore[attr-defined]
                clinical_pts += 25.0

            score = round(min(100.0, area_pts + flag_pts + clinical_pts), 2)

            to_upsert.append(PatientRiskScore(
                patient_id=patient.id,
                opioid_score=score,
                opioid_area_rate=round(opioid_rate * 100_000, 4),
                opioid_smoking_flag=smoking_above_avg,
                opioid_depression_flag=depression_above_avg,
                opioid_condition_flag=patient.flag_condition,  # type: ignore[attr-defined]
                opioid_rx_flag=patient.flag_rx,  # type: ignore[attr-defined]
            ))

        update_fields = [
            'opioid_score', 'opioid_area_rate', 'opioid_smoking_flag',
            'opioid_depression_flag', 'opioid_condition_flag', 'opioid_rx_flag',
            'updated_at',
        ]
        PatientRiskScore.objects.bulk_create(  # type: ignore[attr-defined]
            to_upsert,
            update_conflicts=True,
            unique_fields=['patient'],
            update_fields=update_fields,
            batch_size=500,
        )

        n_condition = sum(1 for p in to_upsert if p.opioid_condition_flag)
        n_rx        = sum(1 for p in to_upsert if p.opioid_rx_flag)
        self.stdout.write(self.style.SUCCESS(  # type: ignore[attr-defined]
            f"Opioid scores written for {len(to_upsert)} patients "
            f"({n_condition} with opioid condition, {n_rx} with opioid Rx)."
        ))
        self.stdout.write(
            f"  Area component:       {area_pts:.1f}/25 pts  "
            f"({opioid_rate * 100_000:.1f} per 100k)"
        )
        self.stdout.write(
            f"  Smoking flag:         {'YES' if smoking_above_avg else 'no'}  "
            f"({smoking_rate * 100:.1f}% vs {NATIONAL_SMOKING_RATE * 100:.1f}% national)"
        )
        self.stdout.write(
            f"  Depression flag:      {'YES' if depression_above_avg else 'no'}  "
            f"({depression_rate * 100:.1f}% vs {NATIONAL_DEPRESSION_RATE * 100:.1f}% national)"
        )
