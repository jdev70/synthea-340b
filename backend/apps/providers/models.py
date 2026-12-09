from django.contrib.gis.db import models
from apps.geography.models import County, Tract, ZCTA

class Facility(models.Model):
    FACILITY_TYPES = [
        ('HOSPITAL', 'Hospital'),
        ('URGENT_CARE', 'Urgent Care'),
        ('PRIMARY_CARE', 'Primary Care'),
        ('SPECIALTY', 'Specialty Clinic'),
        ('LAB', 'Laboratory / Diagnostics'),
        ('OTHER', 'Other'),
    ]

    name = models.CharField(max_length=255)
    facility_type = models.CharField(max_length=50, choices=FACILITY_TYPES, default='OTHER')
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, default='IN')
    zip_code = models.CharField(max_length=10)
    phone = models.CharField(max_length=50, blank=True)
    description = models.TextField(blank=True)
    
    geom = models.PointField(srid=4326, null=True, blank=True)
    
    # Geospatial Links
    county = models.ForeignKey(County, null=True, blank=True, on_delete=models.SET_NULL, related_name='facilities')
    tract = models.ForeignKey(Tract, null=True, blank=True, on_delete=models.SET_NULL, related_name='facilities')
    zcta = models.ForeignKey(ZCTA, null=True, blank=True, on_delete=models.SET_NULL, related_name='facilities')
    
    service_lines = models.JSONField(default=list, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.city}, {self.state})"

class Provider(models.Model):
    name = models.CharField(max_length=255)
    license_num = models.CharField(max_length=100, blank=True)
    profession = models.CharField(max_length=100, blank=True)
    license_type = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=50, blank=True)
    
    # Optional link to Facility
    facility = models.ForeignKey(Facility, null=True, blank=True, on_delete=models.SET_NULL, related_name='providers')
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} - {self.profession}"
