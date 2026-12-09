from django.core.management.base import BaseCommand, CommandError

from apps.geography.constants import GRANT_COUNTY_GEOID, TARGET_COUNTY_GEOIDS
from apps.geography.models import BlockGroup, County, GeoIntersection, Place, Tract, ZCTA


class Command(BaseCommand):
    help = "Validate target-region geography imports."

    def add_arguments(self, parser):
        parser.add_argument("--vintage", type=int, default=2024)

    def handle(self, *args, **options):
        vintage = options["vintage"]
        errors = []

        counties = County.objects.filter(vintage_year=vintage)  # type: ignore[attr-defined]
        tracts = Tract.objects.filter(vintage_year=vintage)  # type: ignore[attr-defined]
        block_groups = BlockGroup.objects.filter(vintage_year=vintage)  # type: ignore[attr-defined]
        zctas = ZCTA.objects.filter(vintage_year=vintage)  # type: ignore[attr-defined]
        places = Place.objects.filter(vintage_year=vintage)  # type: ignore[attr-defined]

        county_geoids = set(counties.values_list("geoid", flat=True))
        missing_counties = set(TARGET_COUNTY_GEOIDS) - county_geoids
        unexpected_counties = county_geoids - set(TARGET_COUNTY_GEOIDS)
        if missing_counties:
            errors.append(f"Missing target counties: {sorted(missing_counties)}")
        if unexpected_counties:
            errors.append(f"Unexpected counties loaded: {sorted(unexpected_counties)}")
        if counties.count() != len(TARGET_COUNTY_GEOIDS):
            errors.append(f"Expected {len(TARGET_COUNTY_GEOIDS)} counties, found {counties.count()}")
        if not counties.filter(geoid=GRANT_COUNTY_GEOID, central_focus=True).exists():
            errors.append("Grant County 18053 is missing or not marked central_focus=True.")

        orphan_tracts = tracts.exclude(county__geoid__in=TARGET_COUNTY_GEOIDS).count()
        if orphan_tracts:
            errors.append(f"Found {orphan_tracts} tracts outside target counties.")

        orphan_block_groups = block_groups.exclude(county__geoid__in=TARGET_COUNTY_GEOIDS).count()
        if orphan_block_groups:
            errors.append(f"Found {orphan_block_groups} block groups outside target counties.")

        invalid_counts = {
            "counties": counties.filter(geom__isvalid=False).count(),
            "tracts": tracts.filter(geom__isvalid=False).count(),
            "block_groups": block_groups.filter(geom__isvalid=False).count(),
            "zctas": zctas.filter(geom__isvalid=False).count(),
            "places": places.filter(geom__isvalid=False).count(),
        }
        for label, count in invalid_counts.items():
            if count:
                errors.append(f"Found {count} invalid {label} geometries.")

        block_group_zcta_count = GeoIntersection.objects.filter(  # type: ignore[attr-defined]
            vintage_year=vintage,
            source_type="block_group",
            target_type="zcta",
        ).count()
        if block_groups.exists() and block_group_zcta_count == 0:
            errors.append("No block_group -> zcta intersections found.")

        self.stdout.write("Geography import summary:")
        self.stdout.write(f"  counties: {counties.count()}")
        self.stdout.write(f"  tracts: {tracts.count()}")
        self.stdout.write(f"  block groups: {block_groups.count()}")
        self.stdout.write(f"  zctas: {zctas.count()}")
        self.stdout.write(f"  places: {places.count()}")
        self.stdout.write(f"  block_group -> zcta intersections: {block_group_zcta_count}")
        self.stdout.write(
            "  zcta -> county intersections: "
            f"{GeoIntersection.objects.filter(vintage_year=vintage, source_type='zcta', target_type='county').count()}"  # type: ignore[attr-defined]
        )

        if errors:
            raise CommandError("Geography validation failed:\n" + "\n".join(errors))

        self.stdout.write(self.style.SUCCESS("Geography validation passed."))  # type: ignore[attr-defined]
