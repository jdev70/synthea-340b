from django.contrib.gis import admin

from .models import BlockGroup, County, GeoDataset, GeoIntersection, Place, Tract, ZCTA


@admin.register(GeoDataset)
class GeoDatasetAdmin(admin.ModelAdmin):
    list_display = ("source_key", "name", "vintage_year", "row_count", "sha256")
    list_filter = ("vintage_year", "source_agency")
    search_fields = ("source_key", "name", "local_path", "sha256")


@admin.register(County)
class CountyAdmin(admin.GISModelAdmin):
    list_display = ("geoid", "name", "vintage_year", "central_focus")
    list_filter = ("vintage_year", "central_focus")
    search_fields = ("geoid", "name", "namelsad")


@admin.register(Tract)
class TractAdmin(admin.GISModelAdmin):
    list_display = ("geoid", "name", "county", "vintage_year")
    list_filter = ("vintage_year", "county")
    search_fields = ("geoid", "name", "tractce")


@admin.register(BlockGroup)
class BlockGroupAdmin(admin.GISModelAdmin):
    list_display = ("geoid", "name", "county", "tract", "vintage_year")
    list_filter = ("vintage_year", "county")
    search_fields = ("geoid", "name", "tractce", "blkgrpce")


@admin.register(ZCTA)
class ZCTAAdmin(admin.GISModelAdmin):
    list_display = ("geoid", "name", "vintage_year")
    list_filter = ("vintage_year",)
    search_fields = ("geoid", "name", "zcta5ce")


@admin.register(Place)
class PlaceAdmin(admin.GISModelAdmin):
    list_display = ("geoid", "name", "vintage_year")
    list_filter = ("vintage_year",)
    search_fields = ("geoid", "name", "placefp")


@admin.register(GeoIntersection)
class GeoIntersectionAdmin(admin.ModelAdmin):
    list_display = (
        "source_type",
        "source_geoid",
        "target_type",
        "target_geoid",
        "vintage_year",
        "pct_source_area",
    )
    list_filter = ("vintage_year", "source_type", "target_type")
    search_fields = ("source_geoid", "target_geoid")
