"""Sequential Solar System zone scanning over real spacecraft imagery.

Each zone of the Solar System is scanned in heliocentric order (Mercury
outward). Every analysed zone is reported with a sequential number in the
format ``"<surrounding area name> scan + 001"`` — e.g. ``Mercury zone scan +
001``, ``Venus zone scan + 002``, …, ``Neptune zone scan + 009``.

The pixel measurements for each zone reuse the deterministic image stage in
``oar.image_analysis`` (robust median/MAD background, 5-sigma-equivalent
threshold, peak/brightest-region localisation, channel statistics, SHA-256
provenance, annotated copies). The images are real public-archive NASA
spacecraft photographs (MESSENGER, Magellan/Arecibo radar, Apollo 11,
Perseverance Mastcam-Z, Dawn, JunoCam, Cassini, Voyager 2) bundled under
``assets/solar-system/`` — diagnostic measurements on published press
images, not calibrated science photometry and not live telemetry.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .image_analysis import analyze_telescope_image_file

SOLAR_SYSTEM_SCAN_VERSION = "oar-solar-system-scan-v1"

# Ordered heliocentrically (Sun -> outward). One real spacecraft photograph
# per zone; provenance verified against the NASA Image and Video Library.
SOLAR_SYSTEM_ZONES = (
    {
        "zone_name": "Mercury zone",
        "file_name": "mercury-zone-pia12264.jpg",
        "title": "Today, MESSENGER Flies by Mercury!",
        "telescope": "NASA MESSENGER spacecraft",
        "instrument": "MDIS imaging (flyby crescent)",
        "credit": "NASA/JPL",
        "source_url": "https://images.nasa.gov/details/PIA12264",
        "nasa_id": "PIA12264",
    },
    {
        "zone_name": "Venus zone",
        "file_name": "venus-zone-pia00207.jpg",
        "title": "Venus — Magellan and Arecibo radar comparison",
        "telescope": "NASA Magellan spacecraft / Arecibo Observatory radar",
        "instrument": "Synthetic-aperture radar (surface map)",
        "credit": "NASA/JPL",
        "source_url": "https://images.nasa.gov/details/PIA00207",
        "nasa_id": "PIA00207",
    },
    {
        "zone_name": "Earth-Moon zone",
        "file_name": "earth-moon-zone-as11-44-6551.jpg",
        "title": "Apollo 11 — moon limb with Earth on the horizon",
        "telescope": "Apollo 11 spacecraft (crewed)",
        "instrument": "Hasselblad 70 mm camera (Earthrise frame AS11-44-6551)",
        "credit": "NASA/JSC",
        "source_url": "https://images.nasa.gov/details/as11-44-6551",
        "nasa_id": "as11-44-6551",
    },
    {
        "zone_name": "Mars zone",
        "file_name": "mars-zone-pia24264.jpg",
        "title": "Mastcam-Z's first 360-degree panorama (Perseverance)",
        "telescope": "NASA Perseverance rover",
        "instrument": "Mastcam-Z zoomable camera pair (stitched panorama)",
        "credit": "NASA/JPL",
        "source_url": "https://images.nasa.gov/details/PIA24264",
        "nasa_id": "PIA24264",
    },
    {
        "zone_name": "Asteroid Belt zone",
        "file_name": "asteroid-belt-zone-pia21079.jpg",
        "title": "Ceres in color (representative belt dwarf planet)",
        "telescope": "NASA Dawn spacecraft",
        "instrument": "Framing Camera (colour view, DLR processing)",
        "credit": "NASA/JPL",
        "source_url": "https://images.nasa.gov/details/PIA21079",
        "nasa_id": "PIA21079",
    },
    {
        "zone_name": "Jupiter zone",
        "file_name": "jupiter-zone-pia21772.jpg",
        "title": "Close-up of Jupiter's Great Red Spot",
        "telescope": "NASA Juno spacecraft",
        "instrument": "JunoCam (citizen-scientist enhanced colour)",
        "credit": "NASA/JPL",
        "source_url": "https://images.nasa.gov/details/PIA21772",
        "nasa_id": "PIA21772",
    },
    {
        "zone_name": "Saturn zone",
        "file_name": "saturn-zone-pia06193.jpg",
        "title": "The Greatest Saturn Portrait ...Yet",
        "telescope": "NASA Cassini spacecraft",
        "instrument": "ISS camera mosaic (global portrait)",
        "credit": "NASA/JPL",
        "source_url": "https://images.nasa.gov/details/PIA06193",
        "nasa_id": "PIA06193",
    },
    {
        "zone_name": "Uranus zone",
        "file_name": "uranus-zone-pia18182.jpg",
        "title": "Uranus as seen by NASA Voyager 2",
        "telescope": "NASA Voyager 2 spacecraft",
        "instrument": "Imaging Science System (ISS)",
        "credit": "NASA/JPL",
        "source_url": "https://images.nasa.gov/details/PIA18182",
        "nasa_id": "PIA18182",
    },
    {
        "zone_name": "Neptune zone",
        "file_name": "neptune-zone-pia02210.jpg",
        "title": "Neptune (Voyager 2)",
        "telescope": "NASA Voyager 2 spacecraft",
        "instrument": "Imaging Science System (contrast-enhanced colour)",
        "credit": "NASA/JPL",
        "source_url": "https://images.nasa.gov/details/PIA02210",
        "nasa_id": "PIA02210",
    },
)


def scan_label(zone_name: str, scan_number: int) -> str:
    """User-specified report label: ``"<zone> scan + 001"`` (zero-padded)."""
    return f"{zone_name} scan + {int(scan_number):03d}"


def build_solar_system_scans(assets_dir: Path) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
    """Analyse every Solar System zone image in sequential order.

    Returns (entries, asset_bytes). Entries are in heliocentric order with
    1-based ``scan_number`` (001, 002, …) and the ``scan_label`` required by
    the reporting format. ``asset_bytes`` maps site-relative annotated paths
    to bytes for ``write_site``. Missing zone images are skipped without
    renumbering the remaining zones (numbers stay stable).
    """
    entries: list[dict[str, Any]] = []
    asset_bytes: dict[str, bytes] = {}
    for scan_number, spec in enumerate(SOLAR_SYSTEM_ZONES, start=1):
        path = Path(assets_dir) / spec["file_name"]
        if not path.is_file():
            continue
        entry, annotated = analyze_telescope_image_file(
            path,
            image_id=f"{spec['zone_name'].lower().replace(' ', '-')}-scan-{scan_number:03d}",
            title=spec["title"],
            telescope=spec["telescope"],
            instrument=spec["instrument"],
            credit=spec["credit"],
            source_url=spec["source_url"],
        )
        # Zone images live under assets/solar-system/, annotated copies under
        # assets/analysis/ (same convention as telescope image analysis).
        entry["image_url"] = f"assets/solar-system/{spec['file_name']}"
        entry["zone_name"] = spec["zone_name"]
        entry["scan_number"] = scan_number
        entry["scan_label"] = scan_label(spec["zone_name"], scan_number)
        entry["nasa_id"] = spec["nasa_id"]
        entry["scan_version"] = SOLAR_SYSTEM_SCAN_VERSION
        entry["metrics"] = [
            {"label": "Scan report", "value": entry["scan_label"]},
            {"label": "Zone order", "value": f"Scan + {scan_number:03d} of {len(SOLAR_SYSTEM_ZONES)}"},
            *entry["metrics"],
        ]
        entries.append(entry)
        asset_bytes[entry["annotated_url"]] = annotated
    return entries, asset_bytes
