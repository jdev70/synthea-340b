"""
load_address_points
====================
Synthesises real address points for Grant County (and surrounding target counties)
by interpolating house numbers along TIGER/Line Address Feature edges.

Why TIGER/Line ADDRFEAT instead of OpenAddresses
-------------------------------------------------
OpenAddresses (https://batch.openaddresses.io) sources its Indiana addresses from
the state's E911 parcel-centroid database.  That dataset carries number and
coordinates but the ``street`` field is blank for most records because Indiana's
E911 export omits road names.  The TIGER/Line Address Features file is the
authoritative federal source for address *ranges* with verified street names and
ZIP codes, and every county file is a free public download from the US Census
Bureau.

How interpolation works
-----------------------
Each ADDRFEAT record is a road edge (LineString) with:
  - FULLNAME  – full street name (e.g. "E Washington St")
  - RFROMHN / RTOHN  – right-side even/odd house-number range
  - LFROMHN / LTOHN  – left-side  even/odd house-number range
  - ZIPR / ZIPL      – ZIP codes for each side

We expand each range into individual house numbers (step 2 for even/odd,
step 1 for rural roads with sparse ranges ≤ 10 numbers).  For each house number
we compute a fractional position along the edge and project a point 15 m
perpendicular to the correct side, matching the parity of the number.

The result is a set of plausible, street-accurate point locations — one per
synthetic house number — that can be assigned to simulated patients.

Data source
-----------
Download links (no auth required, US Census Bureau TIGER/Line 2024):

  County       FIPS   URL
  ------------ -----  -------------------------------------------------------
  Blackford    18009  https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18009_addrfeat.zip
  Delaware     18035  https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18035_addrfeat.zip
  Grant        18053  https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18053_addrfeat.zip
  Howard       18067  https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18067_addrfeat.zip
  Huntington   18069  https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18069_addrfeat.zip
  Miami        18103  https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18103_addrfeat.zip
  Tipton       18159  https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18159_addrfeat.zip
  Wabash       18169  https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18169_addrfeat.zip
  Wells        18179  https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18179_addrfeat.zip

Place the ZIP files in:  <repo_root>/data/raw/addresses/tiger_addrfeat/
(they will be auto-downloaded when that directory is empty or missing)

Usage
-----
    python manage.py load_address_points
    python manage.py load_address_points --county-geoid 18053
    python manage.py load_address_points --county-geoid all --raw-dir /path/to/zips
    python manage.py load_address_points --clear --auto-download
"""

import math
import struct
import zipfile
from pathlib import Path

from django.conf import settings
from django.contrib.gis.geos import Point
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.geography.constants import GRANT_COUNTY_GEOID, TARGET_COUNTY_GEOIDS
from apps.geography.models import AddressPoint, County, Place

# TIGER/Line 2024 ADDRFEAT download URLs keyed by county FIPS
_ADDRFEAT_URLS = {
    "18009": "https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18009_addrfeat.zip",
    "18035": "https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18035_addrfeat.zip",
    "18053": "https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18053_addrfeat.zip",
    "18067": "https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18067_addrfeat.zip",
    "18069": "https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18069_addrfeat.zip",
    "18103": "https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18103_addrfeat.zip",
    "18159": "https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18159_addrfeat.zip",
    "18169": "https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18169_addrfeat.zip",
    "18179": "https://www2.census.gov/geo/tiger/TIGER2024/ADDRFEAT/tl_2024_18179_addrfeat.zip",
}

# Approximate perpendicular offset in degrees (~15 m) to place points off centerline
_OFFSET_DEG = 0.00014


class Command(BaseCommand):
    help = "Synthesise real address points from TIGER/Line ADDRFEAT data."

    def add_arguments(self, parser):
        parser.add_argument(
            "--county-geoid",
            default=GRANT_COUNTY_GEOID,
            help=(
                "Process only this county FIPS. "
                f"Defaults to Grant County ({GRANT_COUNTY_GEOID}). "
                "Pass 'all' for all nine target counties."
            ),
        )
        parser.add_argument(
            "--raw-dir",
            default=None,
            help=(
                "Directory containing TIGER ADDRFEAT ZIP files. "
                "Defaults to <repo_root>/data/raw/addresses/tiger_addrfeat/"
            ),
        )
        parser.add_argument(
            "--auto-download",
            action="store_true",
            help="Download missing ADDRFEAT ZIP files automatically from the Census Bureau.",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=2000,
            help="Bulk-create batch size (default 2000).",
        )
        parser.add_argument(
            "--clear",
            action="store_true",
            help="Delete all existing AddressPoint rows before loading.",
        )

    def handle(self, *args, **options):
        county_geoid = options["county_geoid"]
        geoids = TARGET_COUNTY_GEOIDS if county_geoid == "all" else [county_geoid]

        raw_dir = Path(options["raw_dir"]) if options["raw_dir"] else self._default_raw_dir()
        raw_dir.mkdir(parents=True, exist_ok=True)

        if options["auto_download"]:
            self._download_missing(geoids, raw_dir)

        self._check_files_exist(geoids, raw_dir)

        if options["clear"]:
            deleted, _ = AddressPoint.objects.all().delete()  # type: ignore[attr-defined]
            self.stdout.write(f"Cleared {deleted:,} existing AddressPoint rows.")

        # Pre-load Place polygons so we can resolve city names from geometry.
        self._place_cache = list(Place.objects.all())  # type: ignore[attr-defined]
        self.stdout.write(f"Loaded {len(self._place_cache)} Place polygons for city lookup.")

        total_inserted = 0
        for geoid in geoids:
            county = County.objects.filter(geoid=geoid).first()  # type: ignore[attr-defined]
            county_name = county.name if county else geoid
            zip_path = raw_dir / f"tl_2024_{geoid}_addrfeat.zip"
            self.stdout.write(f"\nProcessing {county_name} County ({geoid}) from {zip_path.name} ...")
            n = self._process_county(geoid, zip_path, options["batch_size"])
            total_inserted += n
            self.stdout.write(f"  Inserted {n:,} address points.")

        self.stdout.write(
            self.style.SUCCESS(  # type: ignore[attr-defined]
                f"\nDone. Total address points inserted: {total_inserted:,}"
            )
        )

    # ------------------------------------------------------------------
    # File management
    # ------------------------------------------------------------------

    def _default_raw_dir(self):
        return Path(settings.BASE_DIR).parent / "data" / "raw" / "addresses" / "tiger_addrfeat"

    def _check_files_exist(self, geoids, raw_dir):
        missing = [
            str(raw_dir / f"tl_2024_{g}_addrfeat.zip")
            for g in geoids
            if not (raw_dir / f"tl_2024_{g}_addrfeat.zip").exists()
        ]
        if missing:
            raise CommandError(
                "Missing TIGER ADDRFEAT ZIP files:\n"
                + "\n".join(missing)
                + "\n\nRun with --auto-download to fetch them, or download manually from:\n"
                + "\n".join(f"  {_ADDRFEAT_URLS[g]}" for g in geoids if g in _ADDRFEAT_URLS)
            )

    def _download_missing(self, geoids, raw_dir):
        import urllib.request
        for geoid in geoids:
            dest = raw_dir / f"tl_2024_{geoid}_addrfeat.zip"
            if dest.exists():
                continue
            url = _ADDRFEAT_URLS.get(geoid)
            if not url:
                self.stdout.write(f"  No download URL for {geoid}, skipping.")
                continue
            self.stdout.write(f"  Downloading {dest.name} from Census Bureau …")
            urllib.request.urlretrieve(url, dest)
            self.stdout.write(f"  Saved {dest.stat().st_size:,} bytes → {dest}")

    # ------------------------------------------------------------------
    # Per-county processing
    # ------------------------------------------------------------------

    def _process_county(self, geoid, zip_path, batch_size):
        """Read ADDRFEAT shapefile, expand ranges, yield AddressPoints."""
        batch: list[AddressPoint] = []
        inserted = 0

        with zipfile.ZipFile(zip_path) as zf:
            dbf_name = next(n for n in zf.namelist() if n.endswith(".dbf"))
            shp_name = next(n for n in zf.namelist() if n.endswith(".shp"))

            fields, records = self._read_dbf(zf, dbf_name)
            coords_list = self._read_shp_polylines(zf, shp_name)

            for rec, coords in zip(records, coords_list):
                if not coords or len(coords) < 2:
                    continue
                street = rec.get("FULLNAME", "").strip()
                if not street:
                    continue

                # Look up the city once per road segment using the midpoint —
                # all house numbers on the same edge share the same city.
                mid_idx = len(coords) // 2
                mid_pt = Point(coords[mid_idx][0], coords[mid_idx][1], srid=4326)
                city = self._city_for_point(mid_pt) or ""

                for side in ("R", "L"):
                    fromhn = rec.get(f"{side}FROMHN", "").strip()
                    tohn = rec.get(f"{side}TOHN", "").strip()
                    zip_code = rec.get(f"ZIP{side}", "").strip()

                    numbers = self._expand_range(fromhn, tohn)
                    if not numbers:
                        continue

                    for num in numbers:
                        pt = self._interpolate_point(coords, num, fromhn, tohn, side)
                        if pt is None:
                            continue
                        batch.append(
                            AddressPoint(
                                number=str(num),
                                street=street[:255],
                                city=city[:100],
                                postcode=zip_code[:20],
                                geom=pt,
                            )
                        )
                        if len(batch) >= batch_size:
                            with transaction.atomic():
                                AddressPoint.objects.bulk_create(batch, batch_size=batch_size)  # type: ignore[attr-defined]
                            inserted += len(batch)
                            batch = []

        if batch:
            with transaction.atomic():
                AddressPoint.objects.bulk_create(batch, batch_size=batch_size)  # type: ignore[attr-defined]
            inserted += len(batch)

        return inserted

    # ------------------------------------------------------------------
    # Address range expansion
    # ------------------------------------------------------------------

    @staticmethod
    def _expand_range(fromhn: str, tohn: str) -> list[int]:
        """
        Return a list of house numbers within [fromhn, tohn].

        TIGER stores ranges as strings; both ends may be empty (no addresses on
        that side).  We step by 2 for parity-separated ranges (even or odd) and
        by 1 when the range is small (≤ 10 numbers apart) or parity is mixed.
        """
        try:
            lo = int(fromhn)
            hi = int(tohn)
        except (ValueError, TypeError):
            return []

        if lo > hi:
            lo, hi = hi, lo

        span = hi - lo
        if span == 0:
            return [lo]
        if span > 400:
            # Very long ranges are rural routes — sample representative numbers
            # rather than creating thousands of points.
            step = max(2, span // 20)
            # Align step to parity of lo
            step = step if step % 2 == 0 else step + 1
        elif lo % 2 == hi % 2:
            step = 2  # consistent parity — standard address range
        else:
            step = 1  # mixed parity — use step 1

        return list(range(lo, hi + 1, step))

    # ------------------------------------------------------------------
    # Point interpolation along road edge
    # ------------------------------------------------------------------

    @staticmethod
    def _interpolate_point(coords, number, fromhn, tohn, side) -> "Point | None":
        """
        Compute a lat/lon point for a given house number on an ADDRFEAT edge.

        coords  – list of (lon, lat) tuples for the edge LineString
        number  – the house number to place
        fromhn/tohn – string range endpoints (for fraction computation)
        side    – 'R' or 'L' (right or left side of the road)
        """
        try:
            lo = int(fromhn)
            hi = int(tohn)
        except (ValueError, TypeError):
            return None

        if lo == hi:
            frac = 0.5
        else:
            lo_f, hi_f = (lo, hi) if lo <= hi else (hi, lo)
            hi_f = hi_f or lo_f + 1
            frac = (number - lo_f) / (hi_f - lo_f)
            frac = max(0.0, min(1.0, frac))

        # Walk cumulative length to find the segment at `frac`
        total_len = 0.0
        seg_lengths = []
        for i in range(len(coords) - 1):
            dx = coords[i + 1][0] - coords[i][0]
            dy = coords[i + 1][1] - coords[i][1]
            seg_lengths.append(math.hypot(dx, dy))
            total_len += seg_lengths[-1]

        if total_len == 0:
            return None

        target = frac * total_len
        cum = 0.0
        for i, seg_len in enumerate(seg_lengths):
            if cum + seg_len >= target or i == len(seg_lengths) - 1:
                t = (target - cum) / seg_len if seg_len > 0 else 0
                x = coords[i][0] + t * (coords[i + 1][0] - coords[i][0])
                y = coords[i][1] + t * (coords[i + 1][1] - coords[i][1])

                # Perpendicular offset to the correct side of the road
                dx = coords[i + 1][0] - coords[i][0]
                dy = coords[i + 1][1] - coords[i][1]
                length = math.hypot(dx, dy) or 1
                # Perpendicular unit vector
                px, py = -dy / length, dx / length
                # Right side: offset in positive perpendicular direction
                # Left side: negate
                sign = 1 if side == "R" else -1
                x += sign * px * _OFFSET_DEG
                y += sign * py * _OFFSET_DEG

                return Point(x, y, srid=4326)
            cum += seg_len

        return None

    # ------------------------------------------------------------------
    # City lookup via Place polygon containment
    # ------------------------------------------------------------------

    def _city_for_point(self, pt: Point) -> str:
        """
        Return the Place name whose polygon contains pt, or empty string.

        Uses a bounding-box pre-filter in Python to avoid calling the full
        GEOS contains() predicate on every Place for every point.
        Place bounding boxes are cached on first call.
        """
        if not hasattr(self, "_place_bboxes"):
            self._place_bboxes = [
                (p, p.geom.extent)  # extent = (xmin, ymin, xmax, ymax)
                for p in self._place_cache
            ]

        x, y = pt.x, pt.y
        for place, (xmin, ymin, xmax, ymax) in self._place_bboxes:
            if xmin <= x <= xmax and ymin <= y <= ymax:
                if place.geom.contains(pt):
                    return place.name
        return ""

    # ------------------------------------------------------------------
    # Raw DBF / SHP readers (no fiona/geopandas dependency)
    # ------------------------------------------------------------------

    @staticmethod
    def _read_dbf(zf: zipfile.ZipFile, name: str):
        """Parse a .dbf file from an open ZipFile.  Returns (fields, records)."""
        with zf.open(name) as raw:
            data = raw.read()

        num_records = struct.unpack_from("<I", data, 4)[0]
        header_size = struct.unpack_from("<H", data, 8)[0]
        record_size = struct.unpack_from("<H", data, 10)[0]

        fields = []
        pos = 32
        while data[pos] != 0x0D:
            field_name = data[pos:pos + 11].decode("ascii", errors="replace").strip("\x00")
            field_type = chr(data[pos + 11])
            field_len = data[pos + 16]
            fields.append((field_name, field_type, field_len))
            pos += 32

        records = []
        pos = header_size
        for _ in range(num_records):
            if pos >= len(data) or data[pos] == 0x1A:
                break
            offset = pos + 1
            rec = {}
            for field_name, _, field_len in fields:
                rec[field_name] = data[offset:offset + field_len].decode("latin-1", errors="replace").strip()
                offset += field_len
            records.append(rec)
            pos += record_size

        return fields, records

    @staticmethod
    def _read_shp_polylines(zf: zipfile.ZipFile, name: str) -> list:
        """
        Parse a .shp PolyLine file.  Returns a list of coordinate arrays,
        one per record, where each element is a list of (x, y) tuples.
        Only the first part of multi-part polylines is returned (sufficient
        for address interpolation on simple road edges).
        """
        with zf.open(name) as raw:
            data = raw.read()

        pos = 100  # skip file header
        results = []
        data_len = len(data)

        while pos + 8 <= data_len:
            # Record header: big-endian record number + content length (in 16-bit words)
            content_len = struct.unpack_from(">I", data, pos + 4)[0] * 2
            record_start = pos + 8
            pos = record_start + content_len

            if record_start + 4 > data_len:
                break

            shape_type = struct.unpack_from("<I", data, record_start)[0]
            if shape_type == 0:  # Null shape
                results.append([])
                continue
            if shape_type not in (3, 5):  # PolyLine or Polygon
                results.append([])
                continue

            # Bounding box (32 bytes) + num_parts (4) + num_points (4)
            if record_start + 44 > data_len:
                results.append([])
                continue

            num_parts = struct.unpack_from("<I", data, record_start + 36)[0]
            num_points = struct.unpack_from("<I", data, record_start + 40)[0]

            # Part indices array
            parts_offset = record_start + 44
            parts = struct.unpack_from(f"<{num_parts}I", data, parts_offset)

            # Points array
            pts_offset = parts_offset + num_parts * 4
            pts = struct.unpack_from(f"<{num_points * 2}d", data, pts_offset)

            # Use only the first part
            start = parts[0]
            end = parts[1] if num_parts > 1 else num_points
            coords = [(pts[i * 2], pts[i * 2 + 1]) for i in range(start, end)]
            results.append(coords)

        return results
