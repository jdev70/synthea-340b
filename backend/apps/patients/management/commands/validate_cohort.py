"""
validate_cohort -- Layer 8

Validates the synthetic patient cohort against real-world benchmarks from:
  - ACS 5-year 2024 demographics (block-group level, aggregated to Grant County)
  - CDC PLACES 2024 county-level health measures (Grant County FIPS 18053)
  - Internal data quality checks (geography linkage, encounter linkage, risk scores)

Pass/warn thresholds:
  - Demographics: synthetic share within +/-5 pp of ACS target -> PASS, else WARN
  - Clinical prevalence: synthetic prevalence within +/-8 pp of PLACES target -> PASS, else WARN
"""

from django.core.management.base import BaseCommand
from django.db.models import Avg, Count, Max, Min, Q, StdDev
from apps.patients.models import (
    Condition,
    Encounter,
    Medication,
    PatientRiskScore,
    SyntheticPatient,
)
from apps.demographics.models import ACSRawValue
from apps.healthstats.models import PlacesDataValue, PlacesMeasure

# -- Benchmark constants -----------------------------------------------------
GRANT_FIPS = '18053'
ACS_VINTAGE = 2024

# SNOMED CT codes for CDC PLACES conditions
# Diabetes (type 1 + type 2 + prediabetes)
DIABETES_CODES = {
    '44054006',   # Diabetes mellitus type 2
    '73211009',   # Diabetes mellitus
    '359642000',  # Diabetes mellitus type 2 in nonobese
    '8801005',    # Secondary diabetes
    '9859006',    # Impaired glucose tolerance (prediabetes proxy)
    '15777000',   # Prediabetes
}

# Hypertension
HTN_CODES = {
    '38341003',   # Hypertensive disorder
    '59621000',   # Essential hypertension
    '1201005',    # Benign essential hypertension
}

# Obesity
OBESITY_CODES = {
    '414916001',  # Obesity (BMI >=30)
    '238136002',  # Morbid obesity
    '408512008',  # Body mass index >= 30 kg/m2
}

# Smoking / COPD
SMOKING_CODES = {
    '449868002',          # Smokes tobacco daily
    '428041000124106',    # Occasional tobacco smoker
    '77176002',           # Smoker
    '56294008',           # Chronic obstructive pulmonary disease
    '13645005',           # Chronic obstructive airway disease
}

# Depression / poor mental health
DEPRESSION_CODES = {
    '370143000',  # Major depressive disorder
    '35489007',   # Depressive disorder
    '310496002',  # Mild depression
    '191616006',  # Recurrent depressive disorder
}

# Opioid use disorder / overdose
OPIOID_CONDITION_CODES = {
    '5602001',
    '75544000',
    '145121000',
    '231477003',
    '703848009',
    '1086471000',
    '1086491000',
    '1086501000',
    '414730003',
    '55680006',
}

# RxNorm codes for opioid medications
OPIOID_RX_CODES = {
    '1049502', '1049544', '1049574', '1049621', '1049625',
    '1049685', '237594', '435', '892297', '993781',
    '993800', '1010600', '2268010', '1666831', '4337',
    '41493', '319864',
}

# Threshold for PASS/WARN (percentage points)
DEMO_WARN_PP = 5.0
CLINICAL_WARN_PP = 8.0

HDR = "=" * 64


class Command(BaseCommand):
    help = (
        "Validate the synthetic cohort against ACS demographics and CDC PLACES "
        "health benchmarks for Grant County (FIPS 18053)."
    )

    # -- helpers -------------------------------------------------------------

    def _sec(self, title):
        pad = 64 - len(title) - 5
        self.stdout.write(f"\n--- {title} " + "-" * max(pad, 0))

    def _check_demo(self, label, synthetic_pct, target_pct):
        diff = synthetic_pct - target_pct
        status = "PASS" if abs(diff) <= DEMO_WARN_PP else "WARN"
        style = self.style.SUCCESS if status == "PASS" else self.style.WARNING
        self.stdout.write(style(
            f"  {status}  {label:<35}  synth={synthetic_pct:5.1f}%  "
            f"ACS={target_pct:5.1f}%  delta={diff:+.1f} pp"
        ))

    def _check_clinical(self, label, synth_n, total, places_pct):
        if total == 0:
            return
        synth_pct = synth_n / total * 100.0
        diff = synth_pct - places_pct
        status = "PASS" if abs(diff) <= CLINICAL_WARN_PP else "WARN"
        style = self.style.SUCCESS if status == "PASS" else self.style.WARNING
        self.stdout.write(style(
            f"  {status}  {label:<35}  synth={synth_pct:5.1f}%  "
            f"PLACES={places_pct:5.1f}%  delta={diff:+.1f} pp"
        ))

    def _places_rate(self, measure_id):
        """Return Grant County PLACES prevalence as a percentage (0-100 scale)."""
        measure = PlacesMeasure.objects.filter(measure_id=measure_id).first()
        if not measure:
            return None
        row = (
            PlacesDataValue.objects
            .filter(geoid=GRANT_FIPS, measure=measure)
            .order_by('-vintage_year')
            .first()
        )
        if row is None or row.data_value is None:
            return None
        # data_value stored as 0-1 float (import_cdc_places divides by 100)
        return row.data_value * 100.0

    def _acs_grant_aggregate(self):
        """
        Sum ACSRawValue rows for all Grant County block groups (geoid starts with
        '18053') into a single {variable_code: total} dict.
        """
        rows = (
            ACSRawValue.objects
            .filter(vintage_year=ACS_VINTAGE, geoid__startswith=GRANT_FIPS)
            .select_related('variable')
        )
        agg: dict[str, float] = {}
        for rv in rows:
            code = rv.variable.variable_code
            agg[code] = agg.get(code, 0.0) + (rv.estimate or 0.0)
        return agg

    # -- sections ------------------------------------------------------------

    def _section_cohort_basics(self, total):
        self._sec("Cohort Basics")
        alive = SyntheticPatient.objects.filter(death_date__isnull=True).count()
        deceased = total - alive
        in_grant = SyntheticPatient.objects.filter(county__geoid=GRANT_FIPS).count()
        with_bg = SyntheticPatient.objects.filter(block_group__isnull=False).count()
        with_zcta = SyntheticPatient.objects.filter(zcta__isnull=False).count()

        self.stdout.write(f"  Total patients:        {total:>7,}")
        self.stdout.write(f"  Alive:                 {alive:>7,}  ({alive/total*100:.1f}%)")
        self.stdout.write(f"  Deceased:              {deceased:>7,}  ({deceased/total*100:.1f}%)")
        self.stdout.write(f"  In Grant County:       {in_grant:>7,}  ({in_grant/total*100:.1f}%)")
        self.stdout.write(f"  With block group:      {with_bg:>7,}  ({with_bg/total*100:.1f}%)")
        self.stdout.write(f"  With ZCTA:             {with_zcta:>7,}  ({with_zcta/total*100:.1f}%)")

        if with_bg / total < 0.95:
            self.stdout.write(self.style.WARNING(
                "  WARN  <95% of patients have a block group -- spatial join may be incomplete"
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"  PASS  Block group coverage >= 95% ({with_bg/total*100:.1f}%)"
            ))

    def _section_city_distribution(self, total):
        self._sec("City Distribution")
        rows = (
            SyntheticPatient.objects
            .values('city')
            .annotate(n=Count('id'))
            .order_by('-n')
        )
        for row in rows:
            city = row['city'] or '(none)'
            self.stdout.write(f"  {city:<25}  {row['n']:>5,}  ({row['n']/total*100:.1f}%)")

    def _section_demographics(self, total, acs):
        self._sec("Demographics vs ACS")
        self.stdout.write(f"  (PASS = within +/-{DEMO_WARN_PP:.0f} pp of ACS 5yr 2024 target)")

        # Gender
        male_n   = SyntheticPatient.objects.filter(gender='M').count()
        female_n = SyntheticPatient.objects.filter(gender='F').count()

        pop_total = acs.get('B01001_001E', 0)
        if pop_total > 0:
            self._check_demo("Male",   male_n / total * 100.0,   acs.get('B01001_002E', 0) / pop_total * 100.0)
            self._check_demo("Female", female_n / total * 100.0, acs.get('B01001_026E', 0) / pop_total * 100.0)
        else:
            self.stdout.write("  (gender skipped -- no ACS B01001 data for Grant County)")

        # Race
        race_total = acs.get('B02001_001E', 0)
        if race_total > 0:
            race_map = {
                'white':  'B02001_002E',
                'black':  'B02001_003E',
                'native': 'B02001_004E',
                'asian':  'B02001_005E',
                'other':  'B02001_007E',
            }
            for race_val, acs_code in race_map.items():
                synth_n = SyntheticPatient.objects.filter(race__iexact=race_val).count()
                acs_pct = acs.get(acs_code, 0) / race_total * 100.0
                self._check_demo(f"Race: {race_val}", synth_n / total * 100.0, acs_pct)

        # Ethnicity
        eth_total = acs.get('B03002_001E', 0)
        if eth_total > 0:
            hisp_n = SyntheticPatient.objects.filter(ethnicity__iexact='hispanic').count()
            acs_hisp_pct = acs.get('B03002_012E', 0) / eth_total * 100.0
            self._check_demo("Hispanic/Latino", hisp_n / total * 100.0, acs_hisp_pct)

    def _section_clinical(self, total):
        self._sec("Clinical Prevalence vs CDC PLACES")
        self.stdout.write(f"  (PASS = within +/-{CLINICAL_WARN_PP:.0f} pp of PLACES 2024 county target)")

        checks = [
            ("Diabetes",        DIABETES_CODES,   'DIABETES'),
            ("Hypertension",    HTN_CODES,         'BPHIGH'),
            ("Obesity",         OBESITY_CODES,     'OBESITY'),
            ("Current Smoking", SMOKING_CODES,     'CSMOKING'),
            ("Depression",      DEPRESSION_CODES,  'DEPRESSION'),
        ]

        for label, codes, measure_id in checks:
            places_pct = self._places_rate(measure_id)
            q = Q()
            for c in codes:
                q |= Q(code=c)
            # Active conditions only (stop_date is null = still active)
            pat_count = (
                Condition.objects
                .filter(q, stop_date__isnull=True)
                .values('patient_id')
                .distinct()
                .count()
            )
            if places_pct is not None:
                self._check_clinical(label, pat_count, total, places_pct)
            else:
                self.stdout.write(
                    f"  ----  {label:<35}  synth={pat_count/total*100:.1f}%  "
                    f"(no PLACES benchmark)"
                )

    def _section_opioid(self, total):
        self._sec("Opioid Clinical Flags")

        opioid_q = Q()
        for c in OPIOID_CONDITION_CODES:
            opioid_q |= Q(code=c)
        cond_n = Condition.objects.filter(opioid_q).values('patient_id').distinct().count()

        rx_q = Q()
        for c in OPIOID_RX_CODES:
            rx_q |= Q(code=c)
        rx_n = Medication.objects.filter(rx_q).values('patient_id').distinct().count()

        either_n = (
            SyntheticPatient.objects
            .filter(
                Q(conditions__code__in=OPIOID_CONDITION_CODES)
                | Q(medications__code__in=OPIOID_RX_CODES)
            )
            .distinct()
            .count()
        )

        self.stdout.write(f"  With opioid condition code:   {cond_n:>5,}  ({cond_n/total*100:.1f}%)")
        self.stdout.write(f"  With opioid Rx code:          {rx_n:>5,}  ({rx_n/total*100:.1f}%)")
        self.stdout.write(f"  With either:                  {either_n:>5,}  ({either_n/total*100:.1f}%)")

        opioid_rate = self._places_rate('OPIOID_DEATH')
        if opioid_rate is not None:
            self.stdout.write(f"  Grant County opioid death rate (PLACES): {opioid_rate:.2f}%/yr")

    def _section_risk_scores(self, total):
        self._sec("Risk Score Distribution")
        score_count = PatientRiskScore.objects.count()
        self.stdout.write(f"  PatientRiskScore rows:   {score_count:,}  (expected {total:,})")
        if score_count != total:
            self.stdout.write(self.style.WARNING(
                f"  WARN  Score count ({score_count:,}) != patient count ({total:,})"
            ))
        else:
            self.stdout.write(self.style.SUCCESS("  PASS  All patients have a risk score"))

        if score_count == 0:
            return

        s = PatientRiskScore.objects.aggregate(
            sdoh_min=Min('sdoh_score'),
            sdoh_max=Max('sdoh_score'),
            sdoh_avg=Avg('sdoh_score'),
            sdoh_std=StdDev('sdoh_score'),
            opioid_min=Min('opioid_score'),
            opioid_max=Max('opioid_score'),
            opioid_avg=Avg('opioid_score'),
            opioid_std=StdDev('opioid_score'),
        )

        self.stdout.write(
            f"\n  SDOH score    min={s['sdoh_min']:.1f}  max={s['sdoh_max']:.1f}  "
            f"mean={s['sdoh_avg']:.1f}  std={s['sdoh_std']:.1f}"
        )
        self.stdout.write(
            f"  Opioid score  min={s['opioid_min']:.1f}  max={s['opioid_max']:.1f}  "
            f"mean={s['opioid_avg']:.1f}  std={s['opioid_std']:.1f}"
        )

        high_sdoh   = PatientRiskScore.objects.filter(sdoh_score__gte=50).count()
        high_opioid = PatientRiskScore.objects.filter(opioid_score__gte=50).count()
        self.stdout.write(f"\n  SDOH >= 50 (high risk):    {high_sdoh:,}  ({high_sdoh/total*100:.1f}%)")
        self.stdout.write(f"  Opioid >= 50 (high risk):  {high_opioid:,}  ({high_opioid/total*100:.1f}%)")

    def _section_encounters(self, total):
        self._sec("Encounter Quality")
        total_enc   = Encounter.objects.count()
        linked_fac  = Encounter.objects.filter(facility__isnull=False).count()
        linked_prov = Encounter.objects.filter(provider__isnull=False).count()
        avg_enc = total_enc / total if total else 0

        self.stdout.write(f"  Total encounters:             {total_enc:>9,}")
        self.stdout.write(f"  Avg encounters/patient:       {avg_enc:>9.1f}")
        self.stdout.write(f"  Linked to Marion facility:    {linked_fac:>9,}  ({linked_fac/total_enc*100:.1f}%)")
        self.stdout.write(f"  Linked to provider:           {linked_prov:>9,}  ({linked_prov/total_enc*100:.1f}%)")

        self.stdout.write("\n  Encounter class breakdown:")
        for row in (
            Encounter.objects
            .values('encounter_class')
            .annotate(n=Count('id'))
            .order_by('-n')
        ):
            cls = row['encounter_class'] or '(none)'
            self.stdout.write(f"    {cls:<35}  {row['n']:>8,}  ({row['n']/total_enc*100:.1f}%)")

    def _section_sdoh_encounter_reasons(self):
        self._sec("SDoH Encounter Reasons")
        sdoh = {
            'Obesity':      ['obes'],
            'Depression':   ['depress'],
            'COPD/Smoking': ['emphysema', 'chronic obstructive', 'copd'],
            'Diabetes':     ['diabetes', 'prediabetes'],
            'Hypertension': ['hypertension', 'hypertensive'],
            'Opioid':       ['opioid', 'overdose', 'addiction', 'detoxif'],
        }
        for label, keywords in sdoh.items():
            flt = Q()
            for kw in keywords:
                flt |= Q(reason_description__icontains=kw)
            count = (
                Encounter.objects
                .filter(reason_description__isnull=False)
                .filter(flt)
                .count()
            )
            self.stdout.write(f"  {label:<20}  {count:>8,} encounters")

    def _section_top_conditions(self):
        self._sec("Top Conditions")
        total_cond = Condition.objects.count()
        self.stdout.write(f"  Total condition rows: {total_cond:,}")
        for row in (
            Condition.objects
            .values('description')
            .annotate(n=Count('id'))
            .order_by('-n')[:15]
        ):
            self.stdout.write(f"  {row['description']:<55}  {row['n']:>7,}")

    def _section_top_medications(self):
        self._sec("Top Medications")
        total_meds = Medication.objects.count()
        self.stdout.write(f"  Total medication rows: {total_meds:,}")
        for row in (
            Medication.objects
            .values('description')
            .annotate(n=Count('id'))
            .order_by('-n')[:10]
        ):
            self.stdout.write(f"  {row['description']:<55}  {row['n']:>7,}")

    # -- main entry point ----------------------------------------------------

    def handle(self, *args, **options):
        total = SyntheticPatient.objects.count()
        if total == 0:
            self.stderr.write("No patients found. Run import_synthea_output first.")
            return

        self.stdout.write("\n" + HDR)
        self.stdout.write("  Layer 8 -- Cohort Validation")
        self.stdout.write("  Grant County (FIPS 18053) Synthetic Population")
        self.stdout.write(HDR)

        acs = self._acs_grant_aggregate()

        self._section_cohort_basics(total)
        self._section_city_distribution(total)
        self._section_demographics(total, acs)
        self._section_clinical(total)
        self._section_opioid(total)
        self._section_risk_scores(total)
        self._section_encounters(total)
        self._section_sdoh_encounter_reasons()
        self._section_top_conditions()
        self._section_top_medications()

        self.stdout.write(self.style.SUCCESS("\n" + HDR))
        self.stdout.write(self.style.SUCCESS("  Validation complete."))
        self.stdout.write(self.style.SUCCESS(HDR + "\n"))
