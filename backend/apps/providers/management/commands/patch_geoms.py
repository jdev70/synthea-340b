import time
from django.core.management.base import BaseCommand
from django.contrib.gis.geos import Point
from apps.providers.models import Facility
from apps.geography.models import County, Tract, ZCTA

class Command(BaseCommand):
    help = "Patch missing geoms for Marion Health locations."

    def handle(self, *args, **options):
        # Default coords for Marion South / Bella Dr area approx
        marion_bella = Point(-85.675, 40.530, srid=4326)
        # Default coords for Gas City East campus approx
        gas_city = Point(-85.590, 40.485, srid=4326)
        # Theatre Dr, Marion approx
        theatre = Point(-85.670, 40.560, srid=4326)

        missing = Facility.objects.filter(geom__isnull=True)  # type: ignore[attr-defined]
        self.stdout.write(f"Patching {missing.count()} missing geoms...")

        for fac in missing:
            if "Bella" in fac.address:
                fac.geom = marion_bella
            elif "Gas City" in fac.city or "Kay Bee" in fac.address:
                fac.geom = gas_city
            elif "Theatre" in fac.address:
                fac.geom = theatre
            else:
                fac.geom = marion_bella
                
            # Re-intersect
            fac.county = County.objects.filter(geom__contains=fac.geom).first()  # type: ignore[attr-defined]
            fac.tract = Tract.objects.filter(geom__contains=fac.geom).first()  # type: ignore[attr-defined]
            fac.zcta = ZCTA.objects.filter(geom__contains=fac.geom).first()  # type: ignore[attr-defined]
            
            fac.save()
            self.stdout.write(f"Patched {fac.name}")
            
        self.stdout.write(self.style.SUCCESS("Done patching."))  # type: ignore[attr-defined]
