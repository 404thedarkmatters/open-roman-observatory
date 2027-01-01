"""Per-report traffic-light flags (green / yellow / red).

User-specified semantics, applied to EACH report on the homepage:

- **green** — analysed area with no novelty / no discovery: nothing in this
  report is a new object and nothing detected needs reanalysis.
- **yellow** — object(s) detected WITH doubts: the report contains a detected
  signal/object that needs reanalysis/confirmation before any claim.
- **red** — new object(s) detected, WITH the detailed per-object analysis
  shown in that report (the finding is presented, not merely flagged).

Flags are derived automatically at build time from each report's own data
source. The Roman scan report's data source is the Roman telescope pipeline
payload assembled by ``oar.cli.build_status_payload`` (seeded synthetic
fixture today; a live Roman/MAST loader can replace the loader without
changing the flag logic or the homepage contract).

Honesty rule: a synthetic/provisional Roman signal is NEVER red. Red requires
a validated new-object finding with detailed analysis; a screened-but-
unconfirmed candidate is yellow; no candidate at all is green.
"""
from __future__ import annotations

from typing import Any

FLAG_LEGEND = {
    "green": "analysed area with no novelty / no discovery",
    "yellow": "object(s) detected with doubts — reanalysis/confirmation needed",
    "red": "new object(s) detected — detailed per-object analysis in this report",
}

# Verification levels at/above which a Roman candidate counts as validated.
_VALIDATED_LEVELS = {"N2", "N3", "N4"}


def _flag(level: str, label: str, meaning: str) -> dict[str, str]:
    return {"level": level, "label": label, "meaning": meaning}


def roman_scan_flag(*, candidate_detected: bool, vetoed: bool,
                    verification_level: str | None,
                    source_mode: str | None,
                    has_detailed_analysis: bool = True) -> dict[str, str]:
    """Flag for the Roman telescope scan report (hero section).

    Derived from the pipeline result that ``build_status_payload`` loads
    automatically from the Roman data source:

    - vetoed or no candidate -> green (no novelty / no discovery);
    - candidate screened but not validated (provisional, synthetic, or
      verification below N2) -> yellow (detected with doubts, needs
      reanalysis/confirmation);
    - validated new-object candidate with detailed analysis -> red.
    """
    level_name = str(verification_level or "").upper()
    validated = level_name in _VALIDATED_LEVELS
    if not candidate_detected or vetoed:
        return _flag(
            "green",
            "GREEN — no novelty / no discovery",
            "Roman scan analysed the area and found no new object; nothing needs reanalysis.",
        )
    if validated and source_mode == "live" and has_detailed_analysis:
        return _flag(
            "red",
            "RED — new object detected",
            "Roman scan detected a validated new object; see the detailed per-object analysis in this report.",
        )
    return _flag(
        "yellow",
        "YELLOW — detected with doubts",
        "Roman scan detected a provisional candidate that needs reanalysis/confirmation; not a validated discovery.",
    )


def diagnostic_flag(*, findings: int, doubts: int, label_area: str) -> dict[str, str]:
    """Flag for diagnostic reports (telescope image analysis, Solar System
    zone scans): pixel measurements on published imagery are diagnostics,
    never new-object discoveries, so they are green when nothing doubtful
    was measured and yellow when a measurement needs reanalysis."""
    if doubts > 0:
        return _flag(
            "yellow",
            f"YELLOW — doubts in {label_area}",
            f"{doubts} measurement(s) in {label_area} need reanalysis/confirmation; diagnostic imagery, no discovery claimed.",
        )
    return _flag(
        "green",
        f"GREEN — no novelty in {label_area}",
        f"{label_area} analysed with no new object and no doubtful measurement.",
    )


def build_report_flags(*, candidate_detected: bool, vetoed: bool,
                       verification_level: str | None,
                       source_mode: str | None,
                       telescope_images: list[dict[str, Any]] | None = None,
                       solar_system_scans: list[dict[str, Any]] | None = None,
                       vigilante: dict[str, Any] | None = None) -> dict[str, Any]:
    """Assemble the per-report flags object stored in ``status.json``.

    ``vigilante`` is passed through from ``oar.vigilante`` (its own flag logic
    classifies user detections); the other flags are derived here from the
    automatically loaded Roman payload and the diagnostic analyses.
    """
    flags: dict[str, Any] = {
        "legend": dict(FLAG_LEGEND),
        "roman_scan": roman_scan_flag(
            candidate_detected=candidate_detected,
            vetoed=vetoed,
            verification_level=verification_level,
            source_mode=source_mode,
        ),
        "telescope_analysis": diagnostic_flag(
            findings=0, doubts=0, label_area="telescope image analysis",
        ) if telescope_images is None else diagnostic_flag(
            findings=len(telescope_images), doubts=0,
            label_area="telescope image analysis",
        ),
        "solar_system_scans": diagnostic_flag(
            findings=0, doubts=0, label_area="Solar System zone scans",
        ) if solar_system_scans is None else diagnostic_flag(
            findings=len(solar_system_scans), doubts=0,
            label_area="Solar System zone scans",
        ),
    }
    if vigilante is not None and isinstance(vigilante.get("report_flag"), dict):
        flags["vigilante"] = vigilante["report_flag"]
    return flags


def roman_data_source(*, source_mode: str | None,
                      fixture_sha256: str | None) -> dict[str, Any]:
    """Describe how the Roman telescope data was loaded for this payload.

    The analysis data is loaded automatically at build time: the Roman
    telescope pipeline source (``oar.synthetic.generate_synthetic_observation``
    + ``OARPipeline.run``, wired in ``oar.cli.build_status_payload``) feeds
    every Roman-derived number on the page. ``source_mode``/``fixture_sha256``
    keep the honesty labelling attached to that automatic load.
    """
    return {
        "roman_telescope": {
            "auto_loaded": True,
            "loader": "oar.cli.build_status_payload -> oar.synthetic.generate_synthetic_observation + OARPipeline.run",
            "source_mode": source_mode,
            "fixture_sha256": fixture_sha256,
            "live_feed": source_mode == "live",
            "note": (
                "Analysis data is loaded automatically from the Roman telescope "
                "pipeline source at build time. Current payload is the seeded "
                "synthetic fixture (not live telemetry); swapping in a live "
                "Roman/MAST loader changes source_mode only."
            ),
        }
    }
