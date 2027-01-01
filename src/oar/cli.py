"""Local synthetic demonstration entry point."""
from __future__ import annotations

from datetime import datetime, timezone
import json

from .pipeline import OARPipeline
from .report_flags import build_report_flags, roman_data_source
from .synthetic import generate_synthetic_observation


def build_status_payload(seed: int = 2407, *, telescope_images: list[dict] | None = None,
                         solar_system_scans: list[dict] | None = None,
                         vigilante: dict | None = None) -> dict:
    """Run the seeded synthetic fixture and return the public status payload.

    The payload is explicitly ``synthetic`` at the top level (mirroring the
    signed event contract) so consumers never have to infer provenance from
    product IDs or URIs. ``generated_at`` is the snapshot time; the event's
    own ``timestamp_utc``/``epoch_mjd`` remain inside ``event``.

    ``telescope_images`` carries the pixel-level analysis of real telescope
    imagery (see ``oar.image_analysis``); ``build_site`` supplies it so the
    homepage can show the actual images next to their measured results.
    ``solar_system_scans`` carries the sequential Solar System zone scans
    (see ``oar.solar_system``), each labelled ``"<zone> scan + NNN"``.
    ``vigilante`` carries the Solar System vigilante instrument report
    (see ``oar.vigilante``): SkyBoT/MPC catalog triage for the user's
    region/window, plus cross-matched classification of the user's
    detection table when one has been supplied.
    When omitted, the keys are absent and the homepage degrades gracefully.

    Analysis data is loaded automatically from the Roman telescope pipeline
    source above at build time (no manual step): every Roman-derived number,
    the per-report traffic-light flags (``report_flags``) and the
    ``data_sources`` provenance block are derived from that same pipeline
    result. Flag semantics (per report): green = analysed area with no
    novelty/no discovery; yellow = object(s) detected with doubts, needing
    reanalysis/confirmation; red = new object(s) detected with detailed
    per-object analysis in the report. A provisional synthetic candidate is
    therefore yellow, never red.
    """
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
    )
    payload["data_sources"] = roman_data_source(
        source_mode=result.source_mode,
        fixture_sha256=provenance.fixture_sha256 if provenance else None,
    )
    return payload


def main() -> None:
    print(json.dumps(build_status_payload(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
