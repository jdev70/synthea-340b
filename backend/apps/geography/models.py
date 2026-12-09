from django.contrib.gis.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class GeoDataset(TimeStampedModel):
    source_key = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    vintage_year = models.PositiveSmallIntegerField()
    source_agency = models.CharField(max_length=128, default="US Census Bureau")
    source_url = models.URLField(max_length=500, blank=True)
    local_path = models.CharField(max_length=500)
    sha256 = models.CharField(max_length=64)
    row_count = models.PositiveIntegerField(default=0)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["vintage_year", "source_key"]
        constraints = [
            models.UniqueConstraint(
                fields=["source_key", "vintage_year"],
                name="unique_geodataset_source_vintage",
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.vintage_year})"


class CensusGeography(TimeStampedModel):
    vintage_year = models.PositiveSmallIntegerField(db_index=True)
    geoid = models.CharField(max_length=20, db_index=True)
    name = models.CharField(max_length=255)
    namelsad = models.CharField(max_length=255, blank=True)
    aland = models.BigIntegerField(default=0)
    awater = models.BigIntegerField(default=0)
    geom = models.MultiPolygonField(srid=4326)
    centroid = models.PointField(srid=4326)
    source_dataset = models.ForeignKey(
        GeoDataset,
        on_delete=models.PROTECT,
        related_name="%(class)s_records",
    )

    class Meta:
        abstract = True
        ordering = ["vintage_year", "geoid"]

    def __str__(self):
        return f"{self.name} ({self.geoid})"


class County(CensusGeography):
    statefp = models.CharField(max_length=2, db_index=True)
    countyfp = models.CharField(max_length=3, db_index=True)
    central_focus = models.BooleanField(default=False)

    class Meta(CensusGeography.Meta):
        verbose_name_plural = "counties"
        constraints = [
            models.UniqueConstraint(
                fields=["vintage_year", "geoid"],
                name="unique_county_vintage_geoid",
            )
        ]


class Tract(CensusGeography):
    statefp = models.CharField(max_length=2, db_index=True)
    countyfp = models.CharField(max_length=3, db_index=True)
    tractce = models.CharField(max_length=6, db_index=True)
    county = models.ForeignKey(County, on_delete=models.PROTECT, related_name="tracts")

    class Meta(CensusGeography.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["vintage_year", "geoid"],
                name="unique_tract_vintage_geoid",
            )
        ]


class BlockGroup(CensusGeography):
    statefp = models.CharField(max_length=2, db_index=True)
    countyfp = models.CharField(max_length=3, db_index=True)
    tractce = models.CharField(max_length=6, db_index=True)
    blkgrpce = models.CharField(max_length=1, db_index=True)
    county = models.ForeignKey(
        County,
        on_delete=models.PROTECT,
        related_name="block_groups",
    )
    tract = models.ForeignKey(
        Tract,
        on_delete=models.PROTECT,
        related_name="block_groups",
    )

    class Meta(CensusGeography.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["vintage_year", "geoid"],
                name="unique_blockgroup_vintage_geoid",
            )
        ]


class ZCTA(CensusGeography):
    zcta5ce = models.CharField(max_length=5, db_index=True)

    class Meta(CensusGeography.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["vintage_year", "geoid"],
                name="unique_zcta_vintage_geoid",
            )
        ]


class Place(CensusGeography):
    statefp = models.CharField(max_length=2, db_index=True)
    placefp = models.CharField(max_length=5, db_index=True)

    class Meta(CensusGeography.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["vintage_year", "geoid"],
                name="unique_place_vintage_geoid",
            )
        ]


class GeoIntersection(TimeStampedModel):
    vintage_year = models.PositiveSmallIntegerField(db_index=True)
    source_type = models.CharField(max_length=32, db_index=True)
    source_geoid = models.CharField(max_length=20, db_index=True)
    target_type = models.CharField(max_length=32, db_index=True)
    target_geoid = models.CharField(max_length=20, db_index=True)
    area_sqm = models.FloatField()
    pct_source_area = models.FloatField()
    pct_target_area = models.FloatField()

    class Meta:
        ordering = [
            "vintage_year",
            "source_type",
            "source_geoid",
            "target_type",
            "target_geoid",
        ]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "vintage_year",
                    "source_type",
                    "source_geoid",
                    "target_type",
                    "target_geoid",
                ],
                name="unique_geo_intersection_pair",
            )
        ]

    def __str__(self):
        return (
            f"{self.source_type}:{self.source_geoid} -> "
            f"{self.target_type}:{self.target_geoid}"
        )


class AddressPoint(models.Model):
    """
    A real-world address point loaded from OpenAddresses or a similar source.
    Used to assign plausible street addresses to synthetic patients during import.
    """

    number = models.CharField(max_length=20)
    street = models.CharField(max_length=255)
    city = models.CharField(max_length=100, db_index=True)
    postcode = models.CharField(max_length=20)
    geom = models.PointField(srid=4326)

    class Meta:
        indexes = [
            models.Index(fields=["city"]),
            models.Index(fields=["postcode"]),
        ]

    def __str__(self):
        return f"{self.number} {self.street}, {self.city} {self.postcode}"
