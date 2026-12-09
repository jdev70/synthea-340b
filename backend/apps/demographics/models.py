from django.db import models

class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

class ACSTable(TimeStampedModel):
    name = models.CharField(max_length=32, unique=True)
    description = models.CharField(max_length=255)

    def __str__(self):
        return f"{self.name} - {self.description}"

class ACSVariable(TimeStampedModel):
    table = models.ForeignKey(ACSTable, on_delete=models.CASCADE, related_name="variables")
    variable_code = models.CharField(max_length=32, unique=True)
    description = models.CharField(max_length=512)

    def __str__(self):
        return self.variable_code

class ACSRawValue(TimeStampedModel):
    geoid = models.CharField(max_length=20, db_index=True)
    vintage_year = models.PositiveSmallIntegerField(db_index=True)
    variable = models.ForeignKey(ACSVariable, on_delete=models.CASCADE, related_name="raw_values")
    estimate = models.FloatField(null=True, blank=True)
    moe = models.FloatField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=['geoid', 'vintage_year']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['geoid', 'vintage_year', 'variable'],
                name='unique_acs_raw_value'
            )
        ]

    def __str__(self):
        return f"{self.geoid} ({self.vintage_year}) - {self.variable.variable_code}"

class SyntheaDemographicDistribution(TimeStampedModel):
    geoid = models.CharField(max_length=20, db_index=True)
    vintage_year = models.PositiveSmallIntegerField(db_index=True)
    total_population = models.IntegerField(null=True, blank=True)
    
    # JSON fields to store derived distributions
    age_sex_distribution = models.JSONField(default=dict, blank=True)
    race_ethnicity_distribution = models.JSONField(default=dict, blank=True)
    income_distribution = models.JSONField(default=dict, blank=True)
    education_distribution = models.JSONField(default=dict, blank=True)
    insurance_distribution = models.JSONField(default=dict, blank=True)
    employment_distribution = models.JSONField(default=dict, blank=True)
    commute_distribution = models.JSONField(default=dict, blank=True)
    vehicles_distribution = models.JSONField(default=dict, blank=True)
    disability_distribution = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['geoid', 'vintage_year'],
                name='unique_synthea_demographics'
            )
        ]

    def __str__(self):
        return f"Synthea Demographics for {self.geoid} ({self.vintage_year})"
