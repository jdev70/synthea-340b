from django.db import models


class SnomedConcept(models.Model):
    """
    A SNOMED CT concept loaded via the NIH NLM UMLS/SNOMED REST API.
    Covers the subset of concepts actually referenced by Synthea-generated
    conditions and encounters in this dataset.
    """
    concept_id = models.CharField(max_length=20, unique=True, db_index=True)
    fully_specified_name = models.TextField()
    preferred_term = models.CharField(max_length=500)
    semantic_tag = models.CharField(max_length=100, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "SNOMED CT Concept"
        verbose_name_plural = "SNOMED CT Concepts"

    def __str__(self):
        return f"{self.concept_id} — {self.preferred_term}"


class RxNormConcept(models.Model):
    """
    An RxNorm concept (RxCUI) loaded via the NIH NLM RxNorm REST API.
    Covers the subset of RxCUIs actually referenced by Synthea-generated
    medications in this dataset.
    """
    TERM_TYPE_CHOICES = [
        ("IN", "Ingredient"),
        ("PIN", "Precise Ingredient"),
        ("MIN", "Multiple Ingredients"),
        ("BN", "Brand Name"),
        ("SBD", "Branded Drug"),
        ("SCD", "Clinical Drug"),
        ("GPCK", "Generic Pack"),
        ("BPCK", "Brand Pack"),
        ("OTHER", "Other"),
    ]

    rxcui = models.CharField(max_length=20, unique=True, db_index=True)
    name = models.CharField(max_length=500)
    tty = models.CharField(
        max_length=10,
        choices=TERM_TYPE_CHOICES,
        default="OTHER",
        help_text="RxNorm term type",
    )
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "RxNorm Concept"
        verbose_name_plural = "RxNorm Concepts"

    def __str__(self):
        return f"{self.rxcui} [{self.tty}] — {self.name}"


class NuccTaxonomy(models.Model):
    """
    NUCC Health Care Provider Taxonomy code set (v25.1).
    Source: data/raw/nucc/nucc_taxonomy_251.csv
    """
    code = models.CharField(max_length=20, unique=True, db_index=True)
    grouping = models.CharField(max_length=200, blank=True)
    classification = models.CharField(max_length=200, blank=True)
    specialization = models.CharField(max_length=200, blank=True)
    definition = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    display_name = models.CharField(max_length=500, blank=True)
    section = models.CharField(max_length=100, blank=True)

    class Meta:
        verbose_name = "NUCC Taxonomy Code"
        verbose_name_plural = "NUCC Taxonomy Codes"

    def __str__(self):
        return f"{self.code} — {self.display_name or self.classification}"


class NdcProduct(models.Model):
    """
    FDA NDC Directory product record.
    Source: data/raw/ndc_directory/product.txt
    """
    product_id = models.CharField(max_length=100, unique=True, db_index=True)
    product_ndc = models.CharField(max_length=20, db_index=True)
    product_type = models.CharField(max_length=100, blank=True)
    proprietary_name = models.CharField(max_length=500, blank=True)
    proprietary_name_suffix = models.CharField(max_length=200, blank=True)
    nonproprietary_name = models.CharField(max_length=512, blank=True)
    dosage_form = models.CharField(max_length=100, blank=True)
    route = models.CharField(max_length=200, blank=True)
    start_marketing_date = models.CharField(max_length=20, blank=True)
    end_marketing_date = models.CharField(max_length=20, blank=True)
    marketing_category = models.CharField(max_length=200, blank=True)
    application_number = models.CharField(max_length=50, blank=True)
    labeler_name = models.CharField(max_length=500, blank=True)
    substance_name = models.TextField(blank=True)
    active_numerator_strength = models.CharField(max_length=400, blank=True)
    active_ingred_unit = models.CharField(max_length=1200, blank=True)
    pharm_classes = models.TextField(blank=True)
    dea_schedule = models.CharField(max_length=20, blank=True)
    ndc_exclude_flag = models.CharField(max_length=5, blank=True)

    class Meta:
        verbose_name = "NDC Product"
        verbose_name_plural = "NDC Products"

    def __str__(self):
        return f"{self.product_ndc} — {self.proprietary_name or self.nonproprietary_name}"


class NdcPackage(models.Model):
    """
    FDA NDC Directory package record linked to NdcProduct.
    Source: data/raw/ndc_directory/package.txt
    """
    product = models.ForeignKey(
        NdcProduct, on_delete=models.CASCADE, related_name="packages"
    )
    ndc_package_code = models.CharField(max_length=20, unique=True, db_index=True)
    package_description = models.TextField(blank=True)
    start_marketing_date = models.CharField(max_length=20, blank=True)
    end_marketing_date = models.CharField(max_length=20, blank=True)
    ndc_exclude_flag = models.CharField(max_length=5, blank=True)
    sample_package = models.CharField(max_length=5, blank=True)

    class Meta:
        verbose_name = "NDC Package"
        verbose_name_plural = "NDC Packages"

    def __str__(self):
        return f"{self.ndc_package_code} — {self.package_description[:80]}"
