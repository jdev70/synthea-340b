from django.contrib import admin
from .models import SnomedConcept, RxNormConcept, NuccTaxonomy, NdcProduct, NdcPackage


@admin.register(SnomedConcept)
class SnomedConceptAdmin(admin.ModelAdmin):
    list_display = ("concept_id", "preferred_term", "semantic_tag", "active")
    search_fields = ("concept_id", "preferred_term", "fully_specified_name")
    list_filter = ("active", "semantic_tag")


@admin.register(RxNormConcept)
class RxNormConceptAdmin(admin.ModelAdmin):
    list_display = ("rxcui", "name", "tty", "active")
    search_fields = ("rxcui", "name")
    list_filter = ("active", "tty")


@admin.register(NuccTaxonomy)
class NuccTaxonomyAdmin(admin.ModelAdmin):
    list_display = ("code", "display_name", "grouping", "classification", "specialization", "section")
    search_fields = ("code", "display_name", "classification", "specialization")
    list_filter = ("grouping", "section")


class NdcPackageInline(admin.TabularInline):
    model = NdcPackage
    extra = 0
    fields = ("ndc_package_code", "package_description", "start_marketing_date", "end_marketing_date", "sample_package")
    readonly_fields = fields


@admin.register(NdcProduct)
class NdcProductAdmin(admin.ModelAdmin):
    list_display = ("product_ndc", "proprietary_name", "nonproprietary_name", "product_type", "labeler_name", "dea_schedule")
    search_fields = ("product_ndc", "proprietary_name", "nonproprietary_name", "substance_name", "labeler_name")
    list_filter = ("product_type", "dosage_form", "dea_schedule")
    inlines = [NdcPackageInline]


@admin.register(NdcPackage)
class NdcPackageAdmin(admin.ModelAdmin):
    list_display = ("ndc_package_code", "product", "package_description", "sample_package")
    search_fields = ("ndc_package_code", "package_description")
    list_filter = ("sample_package", "ndc_exclude_flag")
