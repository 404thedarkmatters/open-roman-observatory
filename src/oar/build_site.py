"""Build the static Pages site (``oar-build-site``).

Replaces the inline shell/Python previously embedded in the publish
workflow. Generates the synthetic status payload, renders the homepage and
docs, copies the Roman first-images hero art and reference images, and writes a provenance
manifest with per-file SHA-256 checksums. Every build also renders the
automatic daily time-domain report (``reports/daily_report_<date>.html``)
from the same payload via ``oar.daily_report`` — real payload numbers
only, source labelled exactly as supplied.

Usage:
    oar-build-site [OUTPUT_DIR] [--source-commit SHA] [--source-mode synthetic|live]

The Pages workflow builds with the default ``synthetic`` mode (offline,
deterministic). ``live`` is an explicit opt-in that loads one real Roman
observation from STScI/MAST at build time (see ``oar.mast_loader``).
"""
from __future__ import annotations

import argparse
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .cli import build_status_payload
from .image_analysis import build_telescope_image_analysis
from .solar_system import SOLAR_SYSTEM_ZONES, build_solar_system_scans
from .sitegen import write_site
from .time_domain import build_time_domain_section
from .vigilante import build_vigilante_section

ROMAN_FIELD_ASSETS = (
    "carina-nebula-complex-roman.jpg",
    "large-magellanic-cloud-core-roman.jpg",
    "fornax-a-galaxy-roman.jpg",
    "abell-3128-cluster-roman.jpg",
    "milky-way-core-roman.jpg",
    "orion-nebula-roman.jpg",
)

SOLAR_SYSTEM_ASSETS = tuple(spec["file_name"] for spec in SOLAR_SYSTEM_ZONES)

# Official Roman first-images art for the mission front page (hero
# derivatives only; full-resolution originals and credits stay in
# assets/roman/SOURCES.md). See assets/roman/SOURCES.md for provenance.
ROMAN_ASSETS = (
    "roman-first-images-collage-hero.jpg",
    "roman-orion-nebula-crop-hero.jpg",
)

# Custom domain for GitHub Pages. Written into every build so the hourly
# scheduled rebuild keeps serving https://thedarkmatters.space (Cloudflare
# DNS: A @ -> 185.199.108.153/109.153/110.153/111.153, CNAME www ->
# 404thedarkmatters.github.io, proxy OFF / DNS-only so Pages TLS works).
PAGES_CUSTOM_DOMAIN = "thedarkmatters.space"


def _git_commit_sha() -> str:
    env_sha = os.environ.get("GITHUB_SHA", "").strip()
    if env_sha:
        return env_sha
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10, check=False,
        )
        sha = result.stdout.strip()
        return sha if result.returncode == 0 and sha else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _load_assets(repo_root: Path) -> dict[str, bytes]:
    assets: dict[str, bytes] = {}
    for name in ROMAN_FIELD_ASSETS:
        path = repo_root / "assets" / "roman-fields" / name
        if path.is_file():
            assets[f"assets/roman-fields/{name}"] = path.read_bytes()
    for name in SOLAR_SYSTEM_ASSETS:
        path = repo_root / "assets" / "solar-system" / name
        if path.is_file():
            assets[f"assets/solar-system/{name}"] = path.read_bytes()
    for name in ROMAN_ASSETS:
        path = repo_root / "assets" / "roman" / name
        if path.is_file():
            assets[f"assets/roman/{name}"] = path.read_bytes()
    return assets


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", nargs="?", default="site",
                        help="Directory to write the static site into (default: site)")
    parser.add_argument("--source-commit", default=None,
                        help="Source commit SHA for the manifest (default: GITHUB_SHA or git rev-parse HEAD)")
    parser.add_argument("--seed", type=int, default=2407,
                        help="Synthetic fixture seed (default: 2407)")
    parser.add_argument("--source-mode", choices=["synthetic", "live", "archive"],
                        default="synthetic",
                        help="Roman data source (default: synthetic; live loads real MAST data)")
    parser.add_argument("--mast-ra", type=float, default=266.4,
                        help="MAST cone centre RA deg (live mode)")
    parser.add_argument("--mast-dec", type=float, default=-29.0,
                        help="MAST cone centre Dec deg (live mode)")
    parser.add_argument("--mast-radius-arcmin", type=float, default=28.0,
                        help="MAST cone radius arcmin, capped at 30 (live mode)")
    parser.add_argument("--time-domain-live", action="store_true",
                        help="Also search MAST for repeated observations of the "
                             "time-domain field (metadata only; the pixel stages "
                             "still run on the seeded simulated sequence)")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[2]
    # In editable installs parents[2] is the repo root; fall back to cwd README.
    readme_path = repo_root / "README.md"
    if not readme_path.is_file():
        readme_path = Path.cwd() / "README.md"
    readme_text = readme_path.read_text(encoding="utf-8")

    # Run the pixel-level analysis over the real telescope images and the
    # synthetic detector plane; annotated copies are published alongside the
    # originals so results can be verified against the images themselves.
    try:
        telescope_images, analysis_assets = build_telescope_image_analysis(
            repo_root / "assets" / "roman-fields", seed=args.seed)
    except ImportError:
        telescope_images, analysis_assets = None, {}
    # Sequential Solar System zone scans (Mercury zone scan + 001 ...),
    # analysed from the real spacecraft photographs in assets/solar-system/.
    try:
        solar_system_scans, solar_assets = build_solar_system_scans(
            repo_root / "assets" / "solar-system")
    except ImportError:
        solar_system_scans, solar_assets = None, {}
    # Solar System vigilante instrument: catalog triage of the user's region
    # (RA 02h30m / Dec -05°15', 2027-02-10/11/12) from the stored SkyBoT
    # ephemerides, plus finder charts. If a user detection table is dropped
    # at data/vigilante/detections.csv it is cross-matched and classified.
    try:
        vigilante_report, vigilante_assets = build_vigilante_section(
            repo_root,
            detections_csv=repo_root / "data" / "vigilante" / "detections.csv")
    except ImportError:
        vigilante_report, vigilante_assets = None, {}
    # Time-domain sequence pipeline: MAST repeated-field search (opt-in
    # metadata) -> WCS/centroid alignment -> median-reference difference
    # imaging -> anomaly detection (fixed brightenings, linear and
    # accelerating movers) -> cosmic-ray/hot-pixel veto -> difference GIF
    # + light curves. Offline by default (seeded simulated sequence).
    try:
        time_domain_report, time_domain_assets = build_time_domain_section(
            repo_root, seed=args.seed, live=bool(args.time_domain_live),
            ra_deg=args.mast_ra, dec_deg=args.mast_dec,
            mast_radius_arcmin=args.mast_radius_arcmin)
    except ImportError:
        time_domain_report, time_domain_assets = None, {}
    payload = build_status_payload(seed=args.seed, telescope_images=telescope_images,
                                   solar_system_scans=solar_system_scans,
                                   vigilante=vigilante_report,
                                   time_domain=time_domain_report,
                                   source_mode=args.source_mode,
                                   mast_ra_deg=args.mast_ra, mast_dec_deg=args.mast_dec,
                                   mast_radius_arcmin=args.mast_radius_arcmin)
    generated_at = payload.get("generated_at") or datetime.now(timezone.utc).isoformat()
    assets = _load_assets(repo_root)
    # GitHub Pages custom-domain file (must survive every rebuild).
    assets["CNAME"] = f"{PAGES_CUSTOM_DOMAIN}\n".encode("utf-8")
    assets.update(analysis_assets)
    assets.update(solar_assets)
    assets.update(vigilante_assets)
    assets.update(time_domain_assets)
    manifest = write_site(
        Path(args.output_dir),
        status_payload=payload,
        readme_text=readme_text,
        assets=assets,
        source_commit=args.source_commit or _git_commit_sha(),
        generated_at=generated_at,
    )
    print(f"Wrote site to {args.output_dir} "
          f"(source_mode={manifest['source_mode']}, "
          f"fixture_sha256={manifest['fixture']['fixture_sha256']})")


if __name__ == "__main__":
    main()
