"""Status payload entry point (synthetic by default, opt-in live MAST)."""
from __future__ import annotations

from datetime import datetime, timezone
import json

from .contracts import SourceMode
from .pipeline import OARPipeline
from .report_flags import build_report_flags, roman_data_source
from .synthetic import generate_synthetic_observation


def build_status_payload(seed: int = 2407, *, telescope_images: list[dict] | None = None,
                         solar_system_scans: list[dict] | None = None,
                         vigilante: dict | None = None,
                         time_domain: dict | None = None,
                         source_mode: str = "synthetic",
                         mast_ra_deg: float = 266.4, mast_dec_deg: float = -29.0,
                         mast_radius_arcmin: float = 28.0,
                         mast_mission: str = "roman_wfi",
                         mast_download_products: bool = False,
                         mast_loader=None) -> dict:
    """Assemble the public status payload from the Roman pipeline.

    ``source_mode="synthetic"`` (default) runs the seeded deterministic
    fixture - the behaviour the published Pages site has always had.
    ``source_mode="live"`` loads ONE real Roman observation from the
    official STScI/MAST archive via ``oar.mast_loader`` (metadata cone
    query; pixels only when ``mast_download_products=True``) and screens it
    through the same pipeline with ``source_mode=live`` and no fixture
    provenance. If the live load is unavailable (astroquery missing, query
    failure, empty cone), the payload falls back to the synthetic fixture
    and says so in ``data_sources`` - it never labels synthetic data live.

    ``mast_loader`` is injectable for tests (a callable with the
    ``load_mast_observation`` signature returning a ``MastLoadResult``);
    production code leaves it ``None``.

    ``telescope_images`` carries the pixel-level analysis of real telescope
    imagery (see ``oar.image_analysis``); ``solar_system_scans`` carries the
    sequential Solar System zone scans (see ``oar.solar_system``);
    ``vigilante`` carries the Solar System vigilante instrument report
    (see ``oar.vigilante``); ``time_domain`` carries the time-domain
    sequence pipeline report (see ``oar.time_domain``). When omitted, the
    keys are absent and the homepage degrades gracefully.

    Analysis data is loaded automatically from the Roman telescope pipeline
    source above at build time (no manual step): every Roman-derived number,
    the per-report traffic-light flags (``report_flags``) and the
    ``data_sources`` provenance block are derived from that same pipeline
    result. Flag semantics (per report): green = analysed area with no
    novelty/no discovery; yellow = object(s) detected with doubts, needing
    reanalysis/confirmation; red = new object(s) detected with detailed
    per-object analysis in the report. A provisional candidate is therefore
    yellow, never red.
    """
    requested = str(source_mode or "synthetic").lower()
    if requested not in ("synthetic", "live", "archive"):
        raise ValueError(f"source_mode must be synthetic, live or archive (got {source_mode!r})")
    mast_block = None
    result = None
    if requested in ("live", "archive"):
        # A live load must NEVER take the site down: any failure (loader
        # raising, MAST unreachable, malformed product, pipeline error on
        # real data) falls back to the deterministic synthetic fixture
        # with the exact reason recorded in data_sources. Synthetic data
        # is never labelled live.
        try:
            from .mast_loader import (  # noqa: PLC0415 - lazy: astroquery is optional
                DEFAULT_MISSION, load_mast_observation, mast_provenance_block,
                pipeline_observation,
            )
            loader = mast_loader or load_mast_observation
            load = loader(ra_deg=mast_ra_deg, dec_deg=mast_dec_deg,
                          radius_arcmin=mast_radius_arcmin,
                          mission=mast_mission or DEFAULT_MISSION,
                          download_products=bool(mast_download_products))
            mast_block = mast_provenance_block(load)
            if load.available and load.observation is not None:
                obs = load.observation
                from .mast_loader import datetime_from_mjd  # noqa: PLC0415
                result = OARPipeline(random_seed=seed).run(
                    pipeline_observation(obs),
                    product_id=obs.product_id, survey_id=obs.survey_id,
                    input_uri=obs.input_uri,
                    ra_deg=obs.ra_deg, dec_deg=obs.dec_deg,
                    detector_id=obs.detector_id,
                    source_mode=SourceMode.live if requested == "live" else SourceMode.archive,
                    wcs_version="mast-wcs-1",
                    timestamp_utc=datetime_from_mjd(obs.epoch_mjd),
                )
        except Exception as exc:  # noqa: BLE001 - deliberate: never break the site
            result = None
            try:
                from .mast_loader import MastLoadResult, mast_provenance_block  # noqa: PLC0415
                failed = MastLoadResult(
                    available=False, observation=None,
                    reason=(f"Live MAST load failed safely ({type(exc).__name__}: "
                            f"{exc}); falling back to the synthetic fixture."),
                    queried_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                    mission=mast_mission or "roman_wfi",
                    cone={"ra_deg": float(mast_ra_deg), "dec_deg": float(mast_dec_deg),
                          "radius_arcmin": float(mast_radius_arcmin),
                          "mission": mast_mission or "roman_wfi"})
                mast_block = mast_provenance_block(failed)
            except Exception:
                mast_block = None
    if result is None:
        obs = generate_synthetic_observation(seed=seed)
        result = OARPipeline(random_seed=seed).run(obs)
    provenance = result.event.fixture_provenance
    payload = {
        "source_mode": result.source_mode,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "fixture": {
            "generator_version": provenance.generator_version if provenance else None,
            "seed": provenance.seed if provenance else None,
            "fixture_sha256": provenance.fixture_sha256 if provenance else None,
        },
        "event": result.event.model_dump(mode="json"),
        "signature_valid": result.event.verify_signature(),
        "candidate_detected": result.candidate_detected,
        "vetoed": result.vetoed,
        "stages": [s.__dict__ for s in result.stages],
        "report": result.report,
    }
    if telescope_images is not None:
        payload["telescope_images"] = telescope_images
    if solar_system_scans is not None:
        payload["solar_system_scans"] = solar_system_scans
    if vigilante is not None:
        payload["vigilante"] = vigilante
    if time_domain is not None:
        payload["time_domain"] = time_domain
    # Automatic Roman data source: flags + provenance derived from the
    # pipeline result just loaded (see oar.report_flags).
    payload["report_flags"] = build_report_flags(
        candidate_detected=result.candidate_detected,
        vetoed=result.vetoed,
        verification_level=result.event.verification_level.value,
        source_mode=result.source_mode,
        telescope_images=telescope_images,
        solar_system_scans=solar_system_scans,
        vigilante=vigilante,
        time_domain=time_domain,
    )
    payload["data_sources"] = roman_data_source(
        source_mode=result.source_mode,
        fixture_sha256=provenance.fixture_sha256 if provenance else None,
        mast_block=mast_block,
    )
    return payload


def main(argv: list[str] | None = None) -> None:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=2407,
                        help="Synthetic fixture seed (default: 2407)")
    parser.add_argument("--source-mode", choices=["synthetic", "live", "archive"],
                        default="synthetic",
                        help="Data source: synthetic fixture (default) or live STScI/MAST load")
    parser.add_argument("--mast-ra", type=float, default=266.4,
                        help="MAST cone centre RA deg (live mode; default: commissioning field)")
    parser.add_argument("--mast-dec", type=float, default=-29.0,
                        help="MAST cone centre Dec deg (live mode)")
    parser.add_argument("--mast-radius-arcmin", type=float, default=28.0,
                        help="MAST cone radius arcmin, capped at 30 (live mode)")
    parser.add_argument("--mast-mission", default="roman_wfi",
                        help="MAST mission (live mode; default: roman_wfi)")
    parser.add_argument("--mast-download-products", action="store_true",
                        help="Also download the first product's pixels (live mode; heavy)")
    args = parser.parse_args(argv)
    print(json.dumps(build_status_payload(
        seed=args.seed, source_mode=args.source_mode,
        mast_ra_deg=args.mast_ra, mast_dec_deg=args.mast_dec,
        mast_radius_arcmin=args.mast_radius_arcmin,
        mast_mission=args.mast_mission,
        mast_download_products=args.mast_download_products,
    ), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
