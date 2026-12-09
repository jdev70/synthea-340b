from django.contrib.gis.db import models
from apps.geography.models import BlockGroup, Tract, ZCTA, County
from apps.providers.models import Facility, Provider


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


# ── Payer / Insurance ─────────────────────────────────────────────────────────

class Payer(models.Model):
    """
    Insurance payer loaded from Synthea payers.csv.
    One row per payer (Medicare, Medicaid, commercial plans, No Insurance, etc.).
    """
    synthea_id       = models.CharField(max_length=100, unique=True)
    name             = models.CharField(max_length=255, db_index=True)
    ownership        = models.CharField(max_length=50, blank=True)   # GOVERNMENT / PRIVATE
    address          = models.CharField(max_length=255, blank=True)
    city             = models.CharField(max_length=100, blank=True)
    state            = models.CharField(max_length=2,   blank=True)
    zip_code         = models.CharField(max_length=10,  blank=True)
    phone            = models.CharField(max_length=30,  blank=True)

    # Aggregate financials from Synthea (dollar totals across all members)
    amount_covered   = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    amount_uncovered = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    revenue          = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)

    covered_encounters    = models.IntegerField(null=True, blank=True)
    uncovered_encounters  = models.IntegerField(null=True, blank=True)
    covered_medications   = models.IntegerField(null=True, blank=True)
    uncovered_medications = models.IntegerField(null=True, blank=True)
    covered_procedures    = models.IntegerField(null=True, blank=True)
    uncovered_procedures  = models.IntegerField(null=True, blank=True)
    covered_immunizations = models.IntegerField(null=True, blank=True)

    unique_customers = models.IntegerField(null=True, blank=True)
    qols_avg         = models.FloatField(null=True, blank=True, help_text="Quality of life score average")
    member_months    = models.IntegerField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["name"]),
            models.Index(fields=["ownership"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.ownership})"


class PayerTransition(models.Model):
    """
    Patient insurance coverage period loaded from payer_transitions.csv.
    Represents a single continuous insurance enrollment window.
    """
    patient          = models.ForeignKey(
        "SyntheticPatient", on_delete=models.CASCADE, related_name="payer_transitions"
    )
    payer            = models.ForeignKey(
        Payer, on_delete=models.SET_NULL, null=True, related_name="transitions"
    )
    secondary_payer  = models.ForeignKey(
        Payer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="secondary_transitions",
    )
    member_id        = models.CharField(max_length=100, blank=True)
    start_date       = models.DateField(db_index=True)
    end_date         = models.DateField(null=True, blank=True, db_index=True)
    plan_ownership   = models.CharField(max_length=50, blank=True)
    owner_name       = models.CharField(max_length=255, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["patient", "start_date"]),
            models.Index(fields=["payer", "start_date"]),
        ]

    def __str__(self):
        return f"{self.patient_id} → {self.payer} ({self.start_date}–{self.end_date})"


# ── Claims ────────────────────────────────────────────────────────────────────

class Claim(models.Model):
    """
    Insurance claim loaded from Synthea claims.csv.
    Represents one claim (visit/episode) filed against an insurer.
    """
    synthea_id         = models.CharField(max_length=100, unique=True, db_index=True)
    patient            = models.ForeignKey(
        "SyntheticPatient", on_delete=models.CASCADE, related_name="claims"
    )
    primary_insurance  = models.ForeignKey(
        Payer, on_delete=models.SET_NULL, null=True, blank=True, related_name="primary_claims"
    )
    secondary_insurance = models.ForeignKey(
        Payer, on_delete=models.SET_NULL, null=True, blank=True, related_name="secondary_claims"
    )
    current_illness_date = models.DateTimeField(null=True, blank=True)
    service_date         = models.DateTimeField(null=True, blank=True, db_index=True)
    status_primary   = models.CharField(max_length=20, blank=True)   # CLOSED / OPEN
    status_secondary = models.CharField(max_length=20, blank=True)
    status_p         = models.CharField(max_length=20, blank=True)
    outstanding_primary   = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    outstanding_secondary = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    outstanding_p         = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    # Up to 8 ICD-10/SNOMED diagnoses on the claim
    diagnosis1 = models.CharField(max_length=20, blank=True)
    diagnosis2 = models.CharField(max_length=20, blank=True)
    diagnosis3 = models.CharField(max_length=20, blank=True)
    diagnosis4 = models.CharField(max_length=20, blank=True)
    diagnosis5 = models.CharField(max_length=20, blank=True)
    diagnosis6 = models.CharField(max_length=20, blank=True)
    diagnosis7 = models.CharField(max_length=20, blank=True)
    diagnosis8 = models.CharField(max_length=20, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["patient", "service_date"]),
            models.Index(fields=["primary_insurance"]),
            models.Index(fields=["service_date"]),
        ]

    def __str__(self):
        return f"Claim {self.synthea_id}"


class ClaimTransaction(models.Model):
    """
    Line-item charges, payments, and adjustments loaded from claims_transactions.csv.
    Multiple rows per claim — one per charge/payment/adjustment line.
    """
    TRANSACTION_TYPES = [
        ("CHARGE",     "Charge"),
        ("PAYMENT",    "Payment"),
        ("ADJUSTMENT", "Adjustment"),
        ("TRANSFER",   "Transfer"),
    ]

    synthea_id    = models.CharField(max_length=100, unique=True, db_index=True)
    claim         = models.ForeignKey(
        Claim, on_delete=models.CASCADE, related_name="transactions"
    )
    patient       = models.ForeignKey(
        "SyntheticPatient", on_delete=models.CASCADE, related_name="claim_transactions"
    )
    charge_id     = models.IntegerField(null=True, blank=True)
    transaction_type = models.CharField(max_length=20, choices=TRANSACTION_TYPES, db_index=True)
    amount        = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    method        = models.CharField(max_length=50, blank=True)
    from_date     = models.DateTimeField(null=True, blank=True, db_index=True)
    to_date       = models.DateTimeField(null=True, blank=True)
    procedure_code = models.CharField(max_length=20, blank=True, db_index=True)
    units         = models.IntegerField(null=True, blank=True)
    unit_amount   = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    notes         = models.CharField(max_length=500, blank=True)
    payments      = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    adjustments   = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    transfers     = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    outstanding   = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    patient_insurance = models.ForeignKey(
        Payer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="claim_transactions",
    )

    class Meta:
        indexes = [
            models.Index(fields=["claim"]),
            models.Index(fields=["patient", "from_date"]),
            models.Index(fields=["transaction_type"]),
            models.Index(fields=["procedure_code"]),
        ]

    def __str__(self):
        return f"Txn {self.synthea_id} ({self.transaction_type} ${self.amount})"


# ── Patient ───────────────────────────────────────────────────────────────────

class SyntheticPatient(TimeStampedModel):
    synthea_id = models.CharField(max_length=100, unique=True)
    first_name = models.CharField(max_length=255)
    last_name  = models.CharField(max_length=255)
    birth_date = models.DateField()
    death_date = models.DateField(null=True, blank=True)
    gender     = models.CharField(max_length=1)
    race       = models.CharField(max_length=100)
    ethnicity  = models.CharField(max_length=100)

    address  = models.CharField(max_length=255, blank=True)
    city     = models.CharField(max_length=100, blank=True)
    state    = models.CharField(max_length=100, blank=True)
    zip_code = models.CharField(max_length=20,  blank=True)

    geom = models.PointField(srid=4326, null=True, blank=True)

    # Geography ties
    county      = models.ForeignKey(County,     on_delete=models.SET_NULL, null=True, blank=True)
    tract       = models.ForeignKey(Tract,      on_delete=models.SET_NULL, null=True, blank=True)
    block_group = models.ForeignKey(BlockGroup, on_delete=models.SET_NULL, null=True, blank=True)
    zcta        = models.ForeignKey(ZCTA,       on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["county"]),
            models.Index(fields=["city"]),
            models.Index(fields=["zip_code"]),
            models.Index(fields=["gender"]),
            models.Index(fields=["race"]),
            models.Index(fields=["birth_date"]),
            models.Index(fields=["death_date"]),
            models.Index(fields=["block_group"]),
        ]

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.synthea_id})"


class Encounter(TimeStampedModel):
    synthea_id = models.CharField(max_length=100, unique=True)
    patient    = models.ForeignKey(SyntheticPatient, on_delete=models.CASCADE, related_name="encounters")
    start_time = models.DateTimeField()
    stop_time  = models.DateTimeField(null=True, blank=True)

    facility = models.ForeignKey(Facility, on_delete=models.SET_NULL, null=True, blank=True)
    provider = models.ForeignKey(Provider, on_delete=models.SET_NULL, null=True, blank=True)
    payer    = models.ForeignKey(Payer,    on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="encounters")

    encounter_class   = models.CharField(max_length=100)
    code              = models.CharField(max_length=100)
    description       = models.CharField(max_length=500)
    reason_code       = models.CharField(max_length=100, blank=True)
    reason_description = models.CharField(max_length=500, blank=True)

    # Financial fields from encounters.csv
    base_encounter_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                              help_text="Base cost before adjustments")
    total_claim_cost    = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                              help_text="Total billed claim cost")
    payer_coverage      = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                              help_text="Amount covered by payer")

    class Meta:
        indexes = [
            models.Index(fields=["patient"]),
            models.Index(fields=["facility"]),
            models.Index(fields=["payer"]),
            models.Index(fields=["encounter_class"]),
            models.Index(fields=["start_time"]),
            models.Index(fields=["code"]),
        ]

    def __str__(self):
        return f"{self.encounter_class} - {self.description}"


class Condition(TimeStampedModel):
    patient   = models.ForeignKey(SyntheticPatient, on_delete=models.CASCADE, related_name="conditions")
    encounter = models.ForeignKey(Encounter, on_delete=models.SET_NULL, null=True, blank=True)
    start_date = models.DateField()
    stop_date  = models.DateField(null=True, blank=True)
    code        = models.CharField(max_length=100)
    description = models.CharField(max_length=500)

    class Meta:
        indexes = [
            models.Index(fields=["patient"]),
            models.Index(fields=["code"]),
            models.Index(fields=["stop_date"]),
            models.Index(fields=["patient", "code"]),
        ]

    def __str__(self):
        return self.description


class Medication(TimeStampedModel):
    patient    = models.ForeignKey(SyntheticPatient, on_delete=models.CASCADE, related_name="medications")
    encounter  = models.ForeignKey(Encounter, on_delete=models.SET_NULL, null=True, blank=True)
    payer      = models.ForeignKey(Payer, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="medications")
    start_time = models.DateTimeField()
    stop_time  = models.DateTimeField(null=True, blank=True)
    code        = models.CharField(max_length=100)
    description = models.CharField(max_length=500)
    reason_code        = models.CharField(max_length=100, blank=True)
    reason_description = models.CharField(max_length=500, blank=True)

    # Cost fields from medications.csv (TOTALCOST, PAYER_COVERAGE where available)
    total_cost     = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    payer_coverage = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["patient"]),
            models.Index(fields=["code"]),
            models.Index(fields=["payer"]),
            models.Index(fields=["patient", "code"]),
        ]

    def __str__(self):
        return self.description


class PatientRiskScore(TimeStampedModel):
    """
    Composite risk scores derived from ACS block-group demographics (SDOH)
    and CDC PLACES health measures (opioid).  One row per patient; re-running
    either risk command replaces the row via update_or_create.

    Scores are expressed on a 0–100 scale (higher = higher risk) and as
    a raw 0–1 float for programmatic use.
    """
    patient = models.OneToOneField(
        SyntheticPatient,
        on_delete=models.CASCADE,
        related_name="risk_score",
    )

    # ── SDOH score ────────────────────────────────────────────────────────────
    sdoh_score     = models.FloatField(null=True, blank=True, help_text="0–100 composite SDOH risk score")
    sdoh_poverty   = models.FloatField(null=True, blank=True, help_text="Block-group poverty rate 0–1")
    sdoh_uninsured = models.FloatField(null=True, blank=True, help_text="Block-group uninsured rate 0–1")
    sdoh_unemployed = models.FloatField(null=True, blank=True, help_text="Block-group unemployment rate 0–1")
    sdoh_no_vehicle = models.FloatField(null=True, blank=True, help_text="Block-group no-vehicle household rate 0–1")
    sdoh_low_edu    = models.FloatField(null=True, blank=True, help_text="Block-group less-than-HS-diploma rate 0–1")

    # ── Opioid score ──────────────────────────────────────────────────────────
    opioid_score           = models.FloatField(null=True, blank=True, help_text="0–100 opioid risk score")
    opioid_area_rate       = models.FloatField(null=True, blank=True, help_text="County opioid death rate per 100k")
    opioid_smoking_flag    = models.BooleanField(null=True, blank=True, help_text="County smoking rate above national average")
    opioid_depression_flag = models.BooleanField(null=True, blank=True, help_text="County depression rate above national average")
    opioid_condition_flag  = models.BooleanField(null=True, blank=True, help_text="Patient has opioid-related condition")
    opioid_rx_flag         = models.BooleanField(null=True, blank=True, help_text="Patient has opioid prescription/medication")

    def __str__(self):
        return f"RiskScore({self.patient.synthea_id}) sdoh={self.sdoh_score} opioid={self.opioid_score}"


# ── Clinical / Ancillary (imported via import_clinical_bulk) ──────────────────

class Allergy(models.Model):
    """
    Allergies loaded from Synthea allergies.csv.
    """
    patient   = models.ForeignKey(SyntheticPatient, on_delete=models.CASCADE, related_name="allergies")
    encounter = models.ForeignKey(Encounter, on_delete=models.SET_NULL, null=True, blank=True)
    start_date = models.DateField()
    stop_date  = models.DateField(null=True, blank=True)
    code        = models.CharField(max_length=50)
    system      = models.CharField(max_length=50, blank=True)
    description = models.CharField(max_length=500, blank=True)
    allergy_type    = models.CharField(max_length=50, blank=True)
    category        = models.CharField(max_length=50, blank=True)
    reaction1       = models.CharField(max_length=50, blank=True)
    description1    = models.CharField(max_length=500, blank=True)
    severity1       = models.CharField(max_length=50, blank=True)
    reaction2       = models.CharField(max_length=50, blank=True)
    description2    = models.CharField(max_length=500, blank=True)
    severity2       = models.CharField(max_length=50, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["patient"]),
            models.Index(fields=["code"]),
        ]

    def __str__(self):
        return f"Allergy {self.code} — {self.patient_id}"


class CarePlan(models.Model):
    """
    Care plans loaded from Synthea careplans.csv.
    """
    synthea_id  = models.CharField(max_length=100, unique=True)
    patient     = models.ForeignKey(SyntheticPatient, on_delete=models.CASCADE, related_name="careplans")
    encounter   = models.ForeignKey(Encounter, on_delete=models.SET_NULL, null=True, blank=True)
    start_date  = models.DateField()
    stop_date   = models.DateField(null=True, blank=True)
    code            = models.CharField(max_length=50)
    description     = models.CharField(max_length=500, blank=True)
    reason_code     = models.CharField(max_length=50, blank=True)
    reason_description = models.CharField(max_length=500, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["patient"]),
            models.Index(fields=["code"]),
        ]

    def __str__(self):
        return f"CarePlan {self.synthea_id}"


class Device(models.Model):
    """
    Devices loaded from Synthea devices.csv.
    """
    patient   = models.ForeignKey(SyntheticPatient, on_delete=models.CASCADE, related_name="devices")
    encounter = models.ForeignKey(Encounter, on_delete=models.SET_NULL, null=True, blank=True)
    start_time = models.DateTimeField()
    stop_time  = models.DateTimeField(null=True, blank=True)
    code        = models.CharField(max_length=50)
    description = models.CharField(max_length=500, blank=True)
    udi         = models.CharField(max_length=500, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["patient"]),
            models.Index(fields=["code"]),
        ]

    def __str__(self):
        return f"Device {self.code} — {self.patient_id}"


class Immunization(models.Model):
    """
    Immunizations loaded from Synthea immunizations.csv.
    """
    patient   = models.ForeignKey(SyntheticPatient, on_delete=models.CASCADE, related_name="immunizations")
    encounter = models.ForeignKey(Encounter, on_delete=models.SET_NULL, null=True, blank=True)
    date      = models.DateTimeField()
    code        = models.CharField(max_length=50)
    description = models.CharField(max_length=500, blank=True)
    base_cost   = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["patient"]),
            models.Index(fields=["code"]),
            models.Index(fields=["date"]),
        ]

    def __str__(self):
        return f"Immunization {self.code} — {self.patient_id}"


class Supply(models.Model):
    """
    Supplies loaded from Synthea supplies.csv.
    """
    patient   = models.ForeignKey(SyntheticPatient, on_delete=models.CASCADE, related_name="supplies")
    encounter = models.ForeignKey(Encounter, on_delete=models.SET_NULL, null=True, blank=True)
    date      = models.DateField()
    code        = models.CharField(max_length=50)
    description = models.CharField(max_length=500, blank=True)
    quantity    = models.IntegerField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["patient"]),
            models.Index(fields=["code"]),
        ]

    def __str__(self):
        return f"Supply {self.code} — {self.patient_id}"


class ImagingStudy(models.Model):
    """
    Imaging studies loaded from Synthea imaging_studies.csv.
    """
    synthea_id  = models.CharField(max_length=100, unique=True)
    patient     = models.ForeignKey(SyntheticPatient, on_delete=models.CASCADE, related_name="imaging_studies")
    encounter   = models.ForeignKey(Encounter, on_delete=models.SET_NULL, null=True, blank=True)
    date        = models.DateTimeField()
    series_uid              = models.CharField(max_length=100, blank=True)
    bodysite_code           = models.CharField(max_length=50, blank=True)
    bodysite_description    = models.CharField(max_length=500, blank=True)
    modality_code           = models.CharField(max_length=50, blank=True)
    modality_description    = models.CharField(max_length=500, blank=True)
    instance_uid            = models.CharField(max_length=100, blank=True)
    sop_code                = models.CharField(max_length=100, blank=True)
    sop_description         = models.CharField(max_length=500, blank=True)
    procedure_code          = models.CharField(max_length=50, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["patient"]),
            models.Index(fields=["date"]),
            models.Index(fields=["modality_code"]),
        ]

    def __str__(self):
        return f"ImagingStudy {self.synthea_id}"


class Observation(models.Model):
    """
    Clinical observations loaded from Synthea observations.csv.
    Includes vitals, lab results, social history, etc.
    """
    patient   = models.ForeignKey(SyntheticPatient, on_delete=models.CASCADE, related_name="observations")
    encounter = models.ForeignKey(Encounter, on_delete=models.SET_NULL, null=True, blank=True)
    date      = models.DateTimeField()
    category    = models.CharField(max_length=100, blank=True)
    code        = models.CharField(max_length=50)
    description = models.CharField(max_length=500, blank=True)
    value       = models.TextField(blank=True)
    units       = models.CharField(max_length=50, blank=True)
    obs_type    = models.CharField(max_length=50, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["patient"]),
            models.Index(fields=["code"]),
            models.Index(fields=["date"]),
            models.Index(fields=["category"]),
        ]

    def __str__(self):
        return f"Observation {self.code} — {self.patient_id}"
