import hashlib
import tempfile
import zipfile
from pathlib import Path

from django.conf import settings
from django.contrib.gis.gdal import DataSource
from django.contrib.gis.db.models import Union
from django.contrib.gis.geos import GEOSGeometry, MultiPolygon
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.geography.constants import (
    GRANT_COUNTY_GEOID,
    INDIANA_STATEFP,
    TARGET_COUNTY_GEOIDS,
    TIGER_2024_FILES,
)
from apps.geography.models import (
    BlockGroup,
    County,
    GeoDataset,
    GeoIntersection,
    Place,
    Tract,
    ZCTA,
)


class Command(BaseCommand):
    help = "Import target-region 2024 Census TIGER/Line geography into PostGIS."

    def add_arguments(self, parser):
        parser.add_argument("--vintage", type=int, default=2024)
        parser.add_argument(
            "--raw-dir",
            default=None,
            help="Directory containing TIGER ZIP files. Defaults to repo data/raw/geography/tiger/<vintage>.",
        )
        parser.add_argument(
            "--skip-intersections",
            action="store_true",
            help="Load geometry records but skip area-weighted intersection tables.",
        )

    def handle(self, *args, **options):
        self.vintage = options["vintage"]
        self.raw_dir = Path(options["raw_dir"]) if options["raw_dir"] else self.default_raw_dir()
        self.skip_intersections = options["skip_intersections"]

        self.stdout.write(f"Using TIGER raw directory: {self.raw_dir}")
        self.ensure_files_exist()

        with transaction.atomic():
            self.clear_existing_records()
            datasets = self.register_datasets()
            counties = self.import_counties(datasets["county"])
            self.import_tracts(datasets["tract"], counties)
            self.import_block_groups(datasets["block_group"], counties)
            target_union = County.objects.filter(vintage_year=self.vintage).aggregate(  # type: ignore[attr-defined]
                geom=Union("geom")
            )["geom"]
            self.import_places(datasets["place"], target_union)
            self.import_zctas(datasets["zcta"], target_union)

        if not self.skip_intersections:
            self.build_intersections()

        self.stdout.write(self.style.SUCCESS("TIGER geography import complete."))  # type: ignore[attr-defined]

    def default_raw_dir(self):
        return Path(settings.BASE_DIR).parent / "data" / "raw" / "geography" / "tiger" / str(self.vintage)

    def ensure_files_exist(self):
        missing = []
        for config in TIGER_2024_FILES.values():
            path = self.raw_dir / config["filename"]
            if not path.exists():
                missing.append(str(path))
        if missing:
            raise CommandError("Missing TIGER ZIP files:\n" + "\n".join(missing))

    def clear_existing_records(self):
        GeoIntersection.objects.filter(vintage_year=self.vintage).delete()  # type: ignore[attr-defined]
        for model in [BlockGroup, Tract, ZCTA, Place, County]:
            deleted, _ = model.objects.filter(vintage_year=self.vintage).delete()  # type: ignore[attr-defined]
            self.stdout.write(f"Deleted {deleted} existing {model.__name__} rows.")

    def register_datasets(self):
        datasets = {}
        for source_key, config in TIGER_2024_FILES.items():
            local_path = self.raw_dir / config["filename"]
            dataset, _ = GeoDataset.objects.update_or_create(  # type: ignore[attr-defined]
                source_key=source_key,
                vintage_year=self.vintage,
                defaults={
                    "name": config["name"],
                    "source_url": config["url"],
                    "local_path": str(local_path),
                    "sha256": self.sha256(local_path),
                    "row_count": 0,
                    "metadata": {"filename": config["filename"]},
                },
            )
            datasets[source_key] = dataset
        return datasets

    def import_counties(self, dataset):
        rows = []
        for feature in self.iter_features(dataset):
            geoid = feature.get("GEOID")
            if geoid not in TARGET_COUNTY_GEOIDS:
                continue
            rows.append(
                County(
                    vintage_year=self.vintage,
                    geoid=geoid,
                    statefp=feature.get("STATEFP"),
                    countyfp=feature.get("COUNTYFP"),
                    name=feature.get("NAME"),
                    namelsad=feature.get("NAMELSAD"),
                    aland=int(feature.get("ALAND") or 0),
                    awater=int(feature.get("AWATER") or 0),
                    central_focus=geoid == GRANT_COUNTY_GEOID,
                    geom=self.feature_geom(feature),
                    source_dataset=dataset,
                )
            )
        self.set_centroids(rows)
        County.objects.bulk_create(rows, batch_size=100)  # type: ignore[attr-defined]
        dataset.row_count = len(rows)
        dataset.save(update_fields=["row_count", "updated_at"])
        counties = {county.geoid: county for county in County.objects.filter(vintage_year=self.vintage)}  # type: ignore[attr-defined]
        self.stdout.write(f"Imported {len(rows)} counties.")
        return counties

    def import_tracts(self, dataset, counties):
        rows = []
        for feature in self.iter_features(dataset):
            geoid = feature.get("GEOID")
            county_geoid = geoid[:5]
            if county_geoid not in counties:
                continue
            rows.append(
                Tract(
                    vintage_year=self.vintage,
                    geoid=geoid,
                    statefp=feature.get("STATEFP"),
                    countyfp=feature.get("COUNTYFP"),
                    tractce=feature.get("TRACTCE"),
                    county=counties[county_geoid],
                    name=feature.get("NAME"),
                    namelsad=feature.get("NAMELSAD"),
                    aland=int(feature.get("ALAND") or 0),
                    awater=int(feature.get("AWATER") or 0),
                    geom=self.feature_geom(feature),
                    source_dataset=dataset,
                )
            )
        self.set_centroids(rows)
        Tract.objects.bulk_create(rows, batch_size=1000)  # type: ignore[attr-defined]
        dataset.row_count = len(rows)
        dataset.save(update_fields=["row_count", "updated_at"])
        self.stdout.write(f"Imported {len(rows)} tracts.")

    def import_block_groups(self, dataset, counties):
        tracts = {tract.geoid: tract for tract in Tract.objects.filter(vintage_year=self.vintage)}  # type: ignore[attr-defined]
        rows = []
        for feature in self.iter_features(dataset):
            geoid = feature.get("GEOID")
            county_geoid = geoid[:5]
            tract_geoid = geoid[:11]
            if county_geoid not in counties:
                continue
            rows.append(
                BlockGroup(
                    vintage_year=self.vintage,
                    geoid=geoid,
                    statefp=feature.get("STATEFP"),
                    countyfp=feature.get("COUNTYFP"),
                    tractce=feature.get("TRACTCE"),
                    blkgrpce=feature.get("BLKGRPCE"),
                    county=counties[county_geoid],
                    tract=tracts[tract_geoid],
                    name=feature.get("NAMELSAD") or f"Block Group {feature.get('BLKGRPCE')}",
                    namelsad=feature.get("NAMELSAD"),
                    aland=int(feature.get("ALAND") or 0),
                    awater=int(feature.get("AWATER") or 0),
                    geom=self.feature_geom(feature),
                    source_dataset=dataset,
                )
            )
        self.set_centroids(rows)
        BlockGroup.objects.bulk_create(rows, batch_size=1000)  # type: ignore[attr-defined]
        dataset.row_count = len(rows)
        dataset.save(update_fields=["row_count", "updated_at"])
        self.stdout.write(f"Imported {len(rows)} block groups.")

    def import_places(self, dataset, target_union):
        rows = []
        for feature in self.iter_features(dataset):
            if feature.get("STATEFP") != INDIANA_STATEFP:
                continue
            geom = self.feature_geom(feature)
            if not geom.intersects(target_union):
                continue
            rows.append(
                Place(
                    vintage_year=self.vintage,
                    geoid=feature.get("GEOID"),
                    statefp=feature.get("STATEFP"),
                    placefp=feature.get("PLACEFP"),
                    name=feature.get("NAME"),
                    namelsad=feature.get("NAMELSAD"),
                    aland=int(feature.get("ALAND") or 0),
                    awater=int(feature.get("AWATER") or 0),
                    geom=geom,
                    source_dataset=dataset,
                )
            )
        self.set_centroids(rows)
        Place.objects.bulk_create(rows, batch_size=1000)  # type: ignore[attr-defined]
        dataset.row_count = len(rows)
        dataset.save(update_fields=["row_count", "updated_at"])
        self.stdout.write(f"Imported {len(rows)} places intersecting target counties.")

    def import_zctas(self, dataset, target_union):
        rows = []
        for feature in self.iter_features(dataset):
            geom = self.feature_geom(feature)
            if not geom.intersects(target_union):
                continue
            zcta = self.field_value(feature, "ZCTA5CE20", "ZCTA5CE", "GEOID20", "GEOID")
            rows.append(
                ZCTA(
                    vintage_year=self.vintage,
                    geoid=zcta,
                    zcta5ce=zcta,
                    name=zcta,
                    namelsad=f"ZCTA5 {zcta}",
                    aland=int(self.field_value(feature, "ALAND20", "ALAND", default=0) or 0),
                    awater=int(self.field_value(feature, "AWATER20", "AWATER", default=0) or 0),
                    geom=geom,
                    source_dataset=dataset,
                )
            )
        self.set_centroids(rows)
        ZCTA.objects.bulk_create(rows, batch_size=1000)  # type: ignore[attr-defined]
        dataset.row_count = len(rows)
        dataset.save(update_fields=["row_count", "updated_at"])
        self.stdout.write(f"Imported {len(rows)} ZCTAs intersecting target counties.")

    def build_intersections(self):
        self.stdout.write("Building area-weighted intersections...")
        with transaction.atomic():
            GeoIntersection.objects.filter(vintage_year=self.vintage).delete()  # type: ignore[attr-defined]
            self.build_block_group_zcta_intersections()
            self.build_zcta_county_intersections()

    def build_block_group_zcta_intersections(self):
        rows = []
        zctas = list(ZCTA.objects.filter(vintage_year=self.vintage).only("geoid", "geom"))  # type: ignore[attr-defined]
        block_groups = BlockGroup.objects.filter(vintage_year=self.vintage).only("geoid", "geom")  # type: ignore[attr-defined]
        for block_group in block_groups.iterator(chunk_size=200):
            source_area = self.area_sqm(block_group.geom)
            if not source_area:
                continue
            for zcta in zctas:
                if not block_group.geom.intersects(zcta.geom):
                    continue
                area = self.area_sqm(block_group.geom.intersection(zcta.geom))
                if area <= 0:
                    continue
                target_area = self.area_sqm(zcta.geom)
                rows.append(
                    GeoIntersection(
                        vintage_year=self.vintage,
                        source_type="block_group",
                        source_geoid=block_group.geoid,
                        target_type="zcta",
                        target_geoid=zcta.geoid,
                        area_sqm=area,
                        pct_source_area=area / source_area,
                        pct_target_area=area / target_area if target_area else 0,
                    )
                )
        GeoIntersection.objects.bulk_create(rows, batch_size=1000)  # type: ignore[attr-defined]
        self.stdout.write(f"Built {len(rows)} block_group -> zcta intersections.")

    def build_zcta_county_intersections(self):
        rows = []
        counties = list(County.objects.filter(vintage_year=self.vintage).only("geoid", "geom"))  # type: ignore[attr-defined]
        zctas = ZCTA.objects.filter(vintage_year=self.vintage).only("geoid", "geom")  # type: ignore[attr-defined]
        for zcta in zctas.iterator(chunk_size=200):
            source_area = self.area_sqm(zcta.geom)
            if not source_area:
                continue
            for county in counties:
                if not zcta.geom.intersects(county.geom):
                    continue
                area = self.area_sqm(zcta.geom.intersection(county.geom))
                if area <= 0:
                    continue
                target_area = self.area_sqm(county.geom)
                rows.append(
                    GeoIntersection(
                        vintage_year=self.vintage,
                        source_type="zcta",
                        source_geoid=zcta.geoid,
                        target_type="county",
                        target_geoid=county.geoid,
                        area_sqm=area,
                        pct_source_area=area / source_area,
                        pct_target_area=area / target_area if target_area else 0,
                    )
                )
        GeoIntersection.objects.bulk_create(rows, batch_size=1000)  # type: ignore[attr-defined]
        self.stdout.write(f"Built {len(rows)} zcta -> county intersections.")

    def iter_features(self, dataset):
        path = Path(dataset.local_path)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            with zipfile.ZipFile(path) as archive:
                archive.extractall(tmpdir)
            shp_files = list(Path(tmpdir).glob("*.shp"))
            if len(shp_files) != 1:
                raise CommandError(f"Expected one shapefile in {path}, found {len(shp_files)}.")
            datasource = DataSource(str(shp_files[0]))
            layer = datasource[0]
            try:
                for feature in layer:
                    yield feature
            finally:
                del layer
                del datasource

    def feature_geom(self, feature):
        geom = feature.geom
        if geom.srs and geom.srs.srid != 4326:
            geom.transform(4326)
        geos = GEOSGeometry(geom.wkb, srid=4326)
        if geos.geom_type == "Polygon":
            geos = MultiPolygon(geos, srid=4326)
        elif geos.geom_type != "MultiPolygon":
            geos = MultiPolygon(*geos, srid=4326)
        if not geos.valid:
            geos = geos.buffer(0)
            if geos.geom_type == "Polygon":
                geos = MultiPolygon(geos, srid=4326)
        return geos

    def set_centroids(self, rows):
        for row in rows:
            row.centroid = row.geom.point_on_surface

    def field_value(self, feature, *field_names, default=None):
        for field_name in field_names:
            try:
                value = feature.get(field_name)
            except IndexError:
                continue
            if value is not None:
                return value
        return default

    def area_sqm(self, geom):
        projected = geom.clone()
        projected.transform(5070)
        return projected.area

    def sha256(self, path):
        digest = hashlib.sha256()
        with path.open("rb") as file_obj:
            for chunk in iter(lambda: file_obj.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
