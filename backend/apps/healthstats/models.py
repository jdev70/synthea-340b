from django.db import models

class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

class PlacesMeasure(TimeStampedModel):
    measure_id = models.CharField(max_length=64, unique=True)
    description = models.CharField(max_length=512)
    category = models.CharField(max_length=128)

    def __str__(self):
        return f"{self.measure_id} - {self.description}"

class PlacesDataValue(TimeStampedModel):
    geoid = models.CharField(max_length=20, db_index=True)
    vintage_year = models.PositiveSmallIntegerField(db_index=True)
    measure = models.ForeignKey(PlacesMeasure, on_delete=models.CASCADE, related_name="data_values")
    data_value = models.FloatField(null=True, blank=True)
    confidence_interval_low = models.FloatField(null=True, blank=True)
    confidence_interval_high = models.FloatField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=['geoid', 'vintage_year']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['geoid', 'vintage_year', 'measure'],
                name='unique_places_data_value'
            )
        ]

    def __str__(self):
        return f"{self.geoid} ({self.vintage_year}) - {self.measure.measure_id}: {self.data_value}"
