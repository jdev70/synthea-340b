"""
Migration 0004: Add Payer, PayerTransition, Claim, ClaimTransaction models;
add payer FK + financial cost columns to Encounter and Medication;
add performance indexes to SyntheticPatient, Encounter, Condition, Medication.
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("patients", "0003_drop_synthea_id_from_condition_medication"),
    ]

    operations = [
        # ── 1. Payer ──────────────────────────────────────────────────────────
        migrations.CreateModel(
            name="Payer",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("synthea_id",          models.CharField(max_length=100, unique=True)),
                ("name",                models.CharField(max_length=255, db_index=True)),
                ("ownership",           models.CharField(max_length=50,  blank=True)),
                ("address",             models.CharField(max_length=255, blank=True)),
                ("city",                models.CharField(max_length=100, blank=True)),
                ("state",               models.CharField(max_length=2,   blank=True)),
                ("zip_code",            models.CharField(max_length=10,  blank=True)),
                ("phone",               models.CharField(max_length=30,  blank=True)),
                ("amount_covered",      models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)),
                ("amount_uncovered",    models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)),
                ("revenue",             models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)),
                ("covered_encounters",   models.IntegerField(null=True, blank=True)),
                ("uncovered_encounters", models.IntegerField(null=True, blank=True)),
                ("covered_medications",  models.IntegerField(null=True, blank=True)),
                ("uncovered_medications",models.IntegerField(null=True, blank=True)),
                ("covered_procedures",   models.IntegerField(null=True, blank=True)),
                ("uncovered_procedures", models.IntegerField(null=True, blank=True)),
                ("covered_immunizations",models.IntegerField(null=True, blank=True)),
                ("unique_customers",     models.IntegerField(null=True, blank=True)),
                ("qols_avg",             models.FloatField(null=True, blank=True, help_text="Quality of life score average")),
                ("member_months",        models.IntegerField(null=True, blank=True)),
            ],
        ),
        migrations.AddIndex(
            model_name="payer",
            index=models.Index(fields=["name"],      name="patients_payer_name_idx"),
        ),
        migrations.AddIndex(
            model_name="payer",
            index=models.Index(fields=["ownership"], name="patients_payer_ownership_idx"),
        ),

        # ── 2. PayerTransition ────────────────────────────────────────────────
        migrations.CreateModel(
            name="PayerTransition",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("member_id",      models.CharField(max_length=100, blank=True)),
                ("start_date",     models.DateField(db_index=True)),
                ("end_date",       models.DateField(null=True, blank=True, db_index=True)),
                ("plan_ownership", models.CharField(max_length=50,  blank=True)),
                ("owner_name",     models.CharField(max_length=255, blank=True)),
                ("patient", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="payer_transitions",
                    to="patients.syntheticpatient",
                )),
                ("payer", models.ForeignKey(
                    on_delete=django.db.models.deletion.SET_NULL,
                    null=True,
                    related_name="transitions",
                    to="patients.payer",
                )),
                ("secondary_payer", models.ForeignKey(
                    on_delete=django.db.models.deletion.SET_NULL,
                    null=True, blank=True,
                    related_name="secondary_transitions",
                    to="patients.payer",
                )),
            ],
        ),
        migrations.AddIndex(
            model_name="payertransition",
            index=models.Index(fields=["patient", "start_date"], name="patients_pt_patient_start_idx"),
        ),
        migrations.AddIndex(
            model_name="payertransition",
            index=models.Index(fields=["payer", "start_date"],   name="patients_pt_payer_start_idx"),
        ),

        # ── 3. Claim ──────────────────────────────────────────────────────────
        migrations.CreateModel(
            name="Claim",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("synthea_id",           models.CharField(max_length=100, unique=True, db_index=True)),
                ("current_illness_date", models.DateTimeField(null=True, blank=True)),
                ("service_date",         models.DateTimeField(null=True, blank=True, db_index=True)),
                ("status_primary",       models.CharField(max_length=20, blank=True)),
                ("status_secondary",     models.CharField(max_length=20, blank=True)),
                ("status_p",             models.CharField(max_length=20, blank=True)),
                ("outstanding_primary",   models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)),
                ("outstanding_secondary", models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)),
                ("outstanding_p",         models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)),
                ("diagnosis1", models.CharField(max_length=20, blank=True)),
                ("diagnosis2", models.CharField(max_length=20, blank=True)),
                ("diagnosis3", models.CharField(max_length=20, blank=True)),
                ("diagnosis4", models.CharField(max_length=20, blank=True)),
                ("diagnosis5", models.CharField(max_length=20, blank=True)),
                ("diagnosis6", models.CharField(max_length=20, blank=True)),
                ("diagnosis7", models.CharField(max_length=20, blank=True)),
                ("diagnosis8", models.CharField(max_length=20, blank=True)),
                ("patient", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="claims",
                    to="patients.syntheticpatient",
                )),
                ("primary_insurance", models.ForeignKey(
                    on_delete=django.db.models.deletion.SET_NULL,
                    null=True, blank=True,
                    related_name="primary_claims",
                    to="patients.payer",
                )),
                ("secondary_insurance", models.ForeignKey(
                    on_delete=django.db.models.deletion.SET_NULL,
                    null=True, blank=True,
                    related_name="secondary_claims",
                    to="patients.payer",
                )),
            ],
        ),
        migrations.AddIndex(
            model_name="claim",
            index=models.Index(fields=["patient", "service_date"], name="patients_claim_patient_svc_idx"),
        ),
        migrations.AddIndex(
            model_name="claim",
            index=models.Index(fields=["primary_insurance"],       name="patients_claim_primary_ins_idx"),
        ),
        migrations.AddIndex(
            model_name="claim",
            index=models.Index(fields=["service_date"],            name="patients_claim_svc_date_idx"),
        ),

        # ── 4. ClaimTransaction ───────────────────────────────────────────────
        migrations.CreateModel(
            name="ClaimTransaction",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("synthea_id",       models.CharField(max_length=100, unique=True, db_index=True)),
                ("charge_id",        models.IntegerField(null=True, blank=True)),
                ("transaction_type", models.CharField(max_length=20, db_index=True, choices=[
                    ("CHARGE","Charge"),("PAYMENT","Payment"),
                    ("ADJUSTMENT","Adjustment"),("TRANSFER","Transfer"),
                ])),
                ("amount",        models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)),
                ("method",        models.CharField(max_length=50, blank=True)),
                ("from_date",     models.DateTimeField(null=True, blank=True, db_index=True)),
                ("to_date",       models.DateTimeField(null=True, blank=True)),
                ("procedure_code",models.CharField(max_length=20, blank=True, db_index=True)),
                ("units",         models.IntegerField(null=True, blank=True)),
                ("unit_amount",   models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)),
                ("notes",         models.CharField(max_length=500, blank=True)),
                ("payments",      models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)),
                ("adjustments",   models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)),
                ("transfers",     models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)),
                ("outstanding",   models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)),
                ("claim", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="transactions",
                    to="patients.claim",
                )),
                ("patient", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="claim_transactions",
                    to="patients.syntheticpatient",
                )),
                ("patient_insurance", models.ForeignKey(
                    on_delete=django.db.models.deletion.SET_NULL,
                    null=True, blank=True,
                    related_name="claim_transactions",
                    to="patients.payer",
                )),
            ],
        ),
        migrations.AddIndex(
            model_name="claimtransaction",
            index=models.Index(fields=["claim"],                   name="patients_ctxn_claim_idx"),
        ),
        migrations.AddIndex(
            model_name="claimtransaction",
            index=models.Index(fields=["patient", "from_date"],    name="patients_ctxn_patient_date_idx"),
        ),
        migrations.AddIndex(
            model_name="claimtransaction",
            index=models.Index(fields=["transaction_type"],        name="patients_ctxn_type_idx"),
        ),
        migrations.AddIndex(
            model_name="claimtransaction",
            index=models.Index(fields=["procedure_code"],          name="patients_ctxn_proc_idx"),
        ),

        # ── 5. Encounter: add payer FK + 3 cost columns ───────────────────────
        migrations.AddField(
            model_name="encounter",
            name="payer",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="encounters",
                to="patients.payer",
            ),
        ),
        migrations.AddField(
            model_name="encounter",
            name="base_encounter_cost",
            field=models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                      help_text="Base cost before adjustments"),
        ),
        migrations.AddField(
            model_name="encounter",
            name="total_claim_cost",
            field=models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                      help_text="Total billed claim cost"),
        ),
        migrations.AddField(
            model_name="encounter",
            name="payer_coverage",
            field=models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                      help_text="Amount covered by payer"),
        ),

        # ── 6. Medication: add payer FK + 2 cost columns ──────────────────────
        migrations.AddField(
            model_name="medication",
            name="payer",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="medications",
                to="patients.payer",
            ),
        ),
        migrations.AddField(
            model_name="medication",
            name="total_cost",
            field=models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True),
        ),
        migrations.AddField(
            model_name="medication",
            name="payer_coverage",
            field=models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True),
        ),

        # ── 7. Performance indexes on existing models ─────────────────────────
        # SyntheticPatient
        migrations.AddIndex(
            model_name="syntheticpatient",
            index=models.Index(fields=["county"],      name="patients_sp_county_idx"),
        ),
        migrations.AddIndex(
            model_name="syntheticpatient",
            index=models.Index(fields=["city"],        name="patients_sp_city_idx"),
        ),
        migrations.AddIndex(
            model_name="syntheticpatient",
            index=models.Index(fields=["zip_code"],    name="patients_sp_zip_idx"),
        ),
        migrations.AddIndex(
            model_name="syntheticpatient",
            index=models.Index(fields=["gender"],      name="patients_sp_gender_idx"),
        ),
        migrations.AddIndex(
            model_name="syntheticpatient",
            index=models.Index(fields=["race"],        name="patients_sp_race_idx"),
        ),
        migrations.AddIndex(
            model_name="syntheticpatient",
            index=models.Index(fields=["birth_date"],  name="patients_sp_birth_idx"),
        ),
        migrations.AddIndex(
            model_name="syntheticpatient",
            index=models.Index(fields=["death_date"],  name="patients_sp_death_idx"),
        ),
        migrations.AddIndex(
            model_name="syntheticpatient",
            index=models.Index(fields=["block_group"], name="patients_sp_bg_idx"),
        ),
        # Encounter
        migrations.AddIndex(
            model_name="encounter",
            index=models.Index(fields=["patient"],         name="patients_enc_patient_idx"),
        ),
        migrations.AddIndex(
            model_name="encounter",
            index=models.Index(fields=["facility"],        name="patients_enc_facility_idx"),
        ),
        migrations.AddIndex(
            model_name="encounter",
            index=models.Index(fields=["payer"],           name="patients_enc_payer_idx"),
        ),
        migrations.AddIndex(
            model_name="encounter",
            index=models.Index(fields=["encounter_class"], name="patients_enc_class_idx"),
        ),
        migrations.AddIndex(
            model_name="encounter",
            index=models.Index(fields=["start_time"],      name="patients_enc_start_idx"),
        ),
        migrations.AddIndex(
            model_name="encounter",
            index=models.Index(fields=["code"],            name="patients_enc_code_idx"),
        ),
        # Condition
        migrations.AddIndex(
            model_name="condition",
            index=models.Index(fields=["patient"],         name="patients_cond_patient_idx"),
        ),
        migrations.AddIndex(
            model_name="condition",
            index=models.Index(fields=["code"],            name="patients_cond_code_idx"),
        ),
        migrations.AddIndex(
            model_name="condition",
            index=models.Index(fields=["stop_date"],       name="patients_cond_stop_idx"),
        ),
        migrations.AddIndex(
            model_name="condition",
            index=models.Index(fields=["patient", "code"], name="patients_cond_patient_code_idx"),
        ),
        # Medication
        migrations.AddIndex(
            model_name="medication",
            index=models.Index(fields=["patient"],         name="patients_med_patient_idx"),
        ),
        migrations.AddIndex(
            model_name="medication",
            index=models.Index(fields=["code"],            name="patients_med_code_idx"),
        ),
        migrations.AddIndex(
            model_name="medication",
            index=models.Index(fields=["payer"],           name="patients_med_payer_idx"),
        ),
        migrations.AddIndex(
            model_name="medication",
            index=models.Index(fields=["patient", "code"], name="patients_med_patient_code_idx"),
        ),
    ]
