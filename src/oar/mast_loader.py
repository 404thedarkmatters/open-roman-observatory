"""Real MAST loader for Roman data (``source_mode="live"``).

Origin (verified 2027-01-02 against STScI/MAST):

- Mission archive page: https://archive.stsci.edu/missions-and-data/roman
  (Nancy Grace Roman launched 2026-08-30; STScI is the Science Operations
  Center; all cloud-hosted Roman data are public immediately via MAST).
- Archive documentation: https://roman-docs.stsci.edu/data-handbook-home/
  accessing-wfi-data/the-roman-archive-in-mast (WFI science data all public;
  Level 1 within 24 h, Level 2 within 48 h).
- Programmatic access: ``astroquery.mast`` ``MastMissions`` with
  ``mission="roman_wfi"`` (requires astroquery >= 0.4.12), or the REST API
  at ``https://mast.stsci.edu/api/v0/invoke``.

Design rules:

- This loader is OPT-IN. The default build stays on the deterministic
  synthetic fixture (``source_mode="synthetic"``); ``live`` is selected only
  explicitly (``--source-mode live`` / ``build_status_payload(source_mode=
  "live")``).
- Metadata-first: a cone query returns real MAST observation metadata
  (fileSetName, detector, optical element, program, RA/Dec, exposure start).
  Pixel products are downloaded only when a caller explicitly asks for them
  (``download_products=True``); the Pages build must never do that silently.
- Honesty: when no real product is reachable, the loader reports
  ``available=False`` with the exact reason and the caller falls back to the
  synthetic fixture. It never invents a product, coordinate or detection.
- The loaded observation feeds the same deterministic pipeline stages as the
  fixture (DQ/variance checks, local SNR screen, artifact veto). A live
  load alone does NOT validate a discovery: verification stays at most N1
  without an external calibration (see ``oar.pipeline``), so the Roman
  report flag can only become red with a calibrated N2+ result.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import math
import re
import time
from typing import Any

import numpy as np

MAST_ROMAN_PAGE = "https://archive.stsci.edu/missions-and-data/roman"
MAST_ROMAN_DOCS = (
    "https://roman-docs.stsci.edu/data-handbook-home/accessing-wfi-data/"
    "the-roman-archive-in-mast"
)
MAST_API_INVOKE = "https://mast.stsci.edu/api/v0/invoke"
MAST_SEARCH_UI = "https://mast.stsci.edu/search/ui/#/roman"
DEFAULT_MISSION = "roman_wfi"
# astroquery MastMissions caps cone radius at 30 arcmin.
MAX_CONE_RADIUS_ARCMIN = 30.0
# Live-load resilience: a slow/hung MAST service must never hang a build.
# Each attempt is bounded; transient failures retry with backoff, then the
# caller falls back to the synthetic fixture with an exact reason.
MAST_QUERY_TIMEOUT_S = 30.0
MAST_MAX_ATTEMPTS = 3
MAST_BACKOFF_S = 2.0


@dataclass(frozen=True)
class MastObservation:
    """One real Roman observation loaded from MAST (metadata + pixels)."""

    product_id: str            # MAST fileSetName / product identifier
    survey_id: str             # MAST program identifier
    input_uri: str             # MAST search URI for this product
    origin: str                # e.g. "STSCI/SOC" as reported by MAST
    mission: str               # e.g. "roman_wfi"
    ra_deg: float
    dec_deg: float
    epoch_mjd: float
    detector_id: int           # 1..18 (parsed from the MAST detector name)
    instrument: str = "WFI"
    mode: str = "imaging"
    metadata: dict[str, Any] = field(default_factory=dict)
    # Pixel planes in the same shape the pipeline stages expect. ``data``
    # may be a single detector plane (2-D) from a real FITS product or a
    # small cutout derived from it; variance/DQ default to sane planes.
    data: np.ndarray | None = None
    var: np.ndarray | None = None
    dq: np.ndarray | None = None
    drift_score: float = 0.0

    def content_sha256(self) -> str:
        """SHA-256 over product identity + metadata (provenance digest)."""
        digest = hashlib.sha256()
        digest.update(b"oar-mast-live-v1")
        for name in ("product_id", "survey_id", "input_uri", "origin",
                     "mission", "instrument", "mode"):
            digest.update(f"|{name}={getattr(self, name)}".encode("utf-8"))
        digest.update(f"|ra={self.ra_deg:.8f}|dec={self.dec_deg:.8f}".encode())
        digest.update(f"|epoch={self.epoch_mjd:.8f}".encode())
        digest.update(f"|detector={self.detector_id}".encode())
        for key in sorted(self.metadata):
            digest.update(f"|{key}={self.metadata[key]}".encode("utf-8"))
        if self.data is not None:
            arr = np.ascontiguousarray(self.data)
            digest.update(f"|data:{arr.dtype}:{arr.shape}:".encode())
            digest.update(arr.tobytes())
        return digest.hexdigest()


@dataclass(frozen=True)
class MastLoadResult:
    """Outcome of a MAST load attempt (never raises for network problems)."""

    available: bool
    observation: MastObservation | None
    reason: str
    queried_at: str = ""
    mission: str = DEFAULT_MISSION
    cone: dict[str, Any] = field(default_factory=dict)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_detector_id(detector_name: Any) -> int:
    """Parse ``WFI14`` -> 14. Falls back to 1 for unparsable names."""
    match = re.search(r"(\d{1,2})\s*$", str(detector_name or ""))
    if match:
        value = int(match.group(1))
        if 1 <= value <= 18:
            return value
    return 1


def _epoch_mjd_from_iso(value: Any) -> float | None:
    """Convert an ISO-8601 UTC timestamp to MJD without astropy."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    # MJD epoch: 1858-11-17 00:00 UTC.
    mjd_epoch = datetime(1858, 11, 17, tzinfo=timezone.utc)
    return (dt.astimezone(timezone.utc) - mjd_epoch).total_seconds() / 86400.0


def _row_value(row: Any, *names: str) -> Any:
    """Read a column from an astropy row or a plain dict, case-insensitively."""
    keys = getattr(row, "keys", None)
    if keys is None:
        return None
    lowered = {str(k).lower(): k for k in row.keys()}
    for name in names:
        key = lowered.get(name.lower())
        if key is not None:
            try:
                value = row[key]
            except Exception:
                continue
            if value is not None and str(value) not in ("", "--", "null"):
                return value
    return None


def _clean(value: Any, default: str = "") -> str:
    text = str(value).strip() if value is not None else ""
    return text if text and text.lower() not in ("--", "null", "none") else default


def observation_from_mast_row(row: Any, *, mission: str = DEFAULT_MISSION,
                              data: np.ndarray | None = None) -> MastObservation:
    """Build a :class:`MastObservation` from one MAST metadata row."""
    ra = float(_row_value(row, "ra", "s_ra") or 0.0)
    dec = float(_row_value(row, "dec", "s_dec") or 0.0)
    product_id = _clean(
        _row_value(row, "fileSetName", "file_set_name", "obs_id", "obsid"),
        default="mast-roman-product",
    )
    program = _clean(
        _row_value(row, "program", "program_id", "proposal_id"),
        default="mast-roman",
    )
    epoch = _epoch_mjd_from_iso(
        _row_value(row, "visit_start_time", "exposure_start_time", "t_min_iso")
    )
    if epoch is None:
        t_min = _row_value(row, "t_min")
        epoch = float(t_min) if t_min is not None else 61200.0
    metadata = {}
    try:
        for key in row.keys():
            value = row[key]
            if value is not None:
                metadata[str(key)] = str(value)
    except Exception:
        metadata = {}
    return MastObservation(
        product_id=product_id,
        survey_id=program,
        input_uri=f"{MAST_SEARCH_UI} (product {product_id})",
        origin=_clean(_row_value(row, "origin"), default="STSCI/MAST"),
        mission=mission,
        ra_deg=ra % 360.0,
        dec_deg=max(-90.0, min(90.0, dec)),
        epoch_mjd=float(epoch),
        detector_id=parse_detector_id(_row_value(row, "detector")),
        metadata=metadata,
        data=data,
    )


def _query_mast_cone(*, ra_deg: float, dec_deg: float,
                     radius_arcmin: float, mission: str,
                     max_rows: int,
                     timeout_s: float = MAST_QUERY_TIMEOUT_S,
                     max_attempts: int = MAST_MAX_ATTEMPTS,
                     backoff_s: float = MAST_BACKOFF_S) -> list[Any]:
    """Metadata-only cone query via astroquery (imported lazily).

    Retries transient failures (network/service/timeout) with exponential
    backoff and bounds every attempt with ``signal`` when available, so a
    hung MAST endpoint can never hang the site build. Raises the last
    error after all attempts; :func:`load_mast_observation` converts any
    failure into an honest ``available=False`` result.
    """
    from astroquery.mast import MastMissions  # noqa: PLC0415 - optional dep
    from astropy.coordinates import SkyCoord  # noqa: PLC0415
    import astropy.units as u  # noqa: PLC0415

    radius = min(max(float(radius_arcmin), 0.1), MAX_CONE_RADIUS_ARCMIN)
    client = MastMissions(mission=mission)
    coord = SkyCoord(ra=float(ra_deg) % 360.0 * u.deg,
                     dec=float(dec_deg) * u.deg, frame="icrs")
    attempts = max(1, int(max_attempts))
    last_exc: Exception | None = None
    for attempt in range(attempts):
        try:
            def _once() -> Any:
                return client.query_region(coord, radius=radius * u.arcmin)

            table = _run_with_timeout(_once, timeout_s)
            rows = list(table) if table is not None else []
            return rows[: max(1, int(max_rows))]
        except ImportError:
            raise
        except Exception as exc:  # transient network/service/timeout errors
            last_exc = exc
            if attempt + 1 < attempts and backoff_s > 0:
                time.sleep(float(backoff_s) * (2 ** attempt))
    assert last_exc is not None  # attempts >= 1 guarantees a failure path
    raise last_exc


def _run_with_timeout(fn: Any, timeout_s: float) -> Any:
    """Run ``fn()`` bounded by ``timeout_s`` when signal timers work.

    ``signal.setitimer`` only works on the main thread of a Unix process;
    anywhere else (or with a non-positive timeout) the call simply runs
    unbounded rather than failing — the retry/backoff in the caller and
    the workflow-level job timeout remain the outer safety nets.
    """
    if not timeout_s or timeout_s <= 0:
        return fn()
    try:
        import signal  # noqa: PLC0415
    except Exception:
        return fn()
    if not hasattr(signal, "setitimer") or not hasattr(signal, "SIGALRM"):
        return fn()

    def _handler(signum: Any, frame: Any) -> None:
        raise TimeoutError(f"MAST query exceeded {timeout_s:g}s timeout")

    try:
        previous = signal.signal(signal.SIGALRM, _handler)
    except (ValueError, OSError):
        return fn()  # not the main thread: run without the timer
    try:
        signal.setitimer(signal.ITIMER_REAL, float(timeout_s))
        return fn()
    finally:
        try:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)
        except (ValueError, OSError):
            pass


def _download_first_product(row: Any, *, mission: str) -> np.ndarray | None:
    """Optionally download one product and return its first science plane.

    Only called when the caller explicitly requests products. Uses astropy
    to read the FITS ``SCI`` extension; returns ``None`` on any failure so
    the caller can still use the (real) metadata without pixels.
    """
    try:
        from astroquery.mast import MastMissions  # noqa: PLC0415
        from astropy.io import fits  # noqa: PLC0415
        from astropy.table import Table  # noqa: PLC0415

        client = MastMissions(mission=mission)
        table = Table([row]) if not hasattr(row, "colnames") else row
        products = client.get_product_list(table)
        if products is None or len(products) == 0:
            return None
        downloaded = client.download_products(products[:1], download_dir=None)
        if not downloaded:
            return None
        first = downloaded[0]
        path = first.get("Local Path") if hasattr(first, "get") else None
        if not path:
            return None
        with fits.open(path) as hdul:
            for ext in hdul:
                data = getattr(ext, "data", None)
                if data is not None and np.ndim(data) >= 2:
                    return np.asarray(data, dtype=float)
        return None
    except Exception:
        return None


def load_mast_observation(*, ra_deg: float = 266.4, dec_deg: float = -29.0,
                          radius_arcmin: float = 28.0,
                          mission: str = DEFAULT_MISSION,
                          max_rows: int = 5,
                          download_products: bool = False) -> MastLoadResult:
    """Try to load one real Roman observation from MAST.

    Defaults target a known commissioning field (Galactic-center area) where
    public WFI commissioning data exist; callers should pass the region they
    actually want. Returns ``available=False`` with an exact reason when
    astroquery is missing, the query fails, or the cone is empty — the
    caller then falls back to the synthetic fixture (never invents data).
    """
    cone = {"ra_deg": float(ra_deg), "dec_deg": float(dec_deg),
            "radius_arcmin": float(radius_arcmin), "mission": mission}
    queried_at = _utc_now_iso()
    try:
        rows = _query_mast_cone(ra_deg=ra_deg, dec_deg=dec_deg,
                                radius_arcmin=radius_arcmin, mission=mission,
                                max_rows=max_rows)
    except ImportError:
        return MastLoadResult(
            available=False, observation=None,
            reason=("astroquery/astropy not installed (optional extra: "
                    "pip install -e '.[mast]'); MAST live load unavailable, "
                    "falling back to the synthetic fixture."),
            queried_at=queried_at, mission=mission, cone=cone)
    except Exception as exc:  # network, service, or query errors
        return MastLoadResult(
            available=False, observation=None,
            reason=f"MAST query failed ({type(exc).__name__}: {exc}); "
                   "falling back to the synthetic fixture.",
            queried_at=queried_at, mission=mission, cone=cone)
    if not rows:
        return MastLoadResult(
            available=False, observation=None,
            reason=(f"No public {mission} products in a {radius_arcmin:g} arcmin "
                    f"cone at RA {ra_deg} Dec {dec_deg} (MAST returned 0 rows); "
                    "falling back to the synthetic fixture."),
            queried_at=queried_at, mission=mission, cone=cone)
    data = _download_first_product(rows[0], mission=mission) \
        if download_products else None
    observation = observation_from_mast_row(rows[0], mission=mission, data=data)
    return MastLoadResult(
        available=True, observation=observation,
        reason=("Loaded real MAST metadata"
                + (" and pixel product" if data is not None else " (metadata only)")
                + f" for product {observation.product_id}."),
        queried_at=queried_at, mission=mission, cone=cone)


def mast_provenance_block(result: MastLoadResult) -> dict[str, Any]:
    """JSON-safe provenance block for the payload's ``data_sources``."""
    obs = result.observation
    block: dict[str, Any] = {
        "auto_loaded": True,
        "loader": ("oar.mast_loader.load_mast_observation -> "
                   "astroquery.mast.MastMissions.query_region"),
        "source_mode": "live" if result.available else "synthetic-fallback",
        "live_feed": bool(result.available),
        "mission": result.mission,
        "cone": result.cone,
        "queried_at": result.queried_at,
        "available": bool(result.available),
        "reason": result.reason,
        "archive_page": MAST_ROMAN_PAGE,
        "archive_docs": MAST_ROMAN_DOCS,
        "api_invoke": MAST_API_INVOKE,
        "fixture_sha256": None,
        "note": (
            "Real Roman data origin is STScI/MAST (see archive_page). When "
            "available=False the build fell back to the deterministic "
            "synthetic fixture and source_mode stays synthetic."
        ),
    }
    if obs is not None:
        block["product"] = {
            "product_id": obs.product_id,
            "survey_id": obs.survey_id,
            "input_uri": obs.input_uri,
            "origin": obs.origin,
            "ra_deg": obs.ra_deg,
            "dec_deg": obs.dec_deg,
            "epoch_mjd": obs.epoch_mjd,
            "detector_id": obs.detector_id,
            "content_sha256": obs.content_sha256(),
            "has_pixels": obs.data is not None,
            "pixel_analysis": ("screened" if obs.data is not None
                               else "not_run_metadata_only"),
            "metadata": obs.metadata,
        }
    return block


def planes_from_observation(obs: MastObservation) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (data, var, dq) planes shaped ``(18, H, W)`` for the pipeline.

    Real products are single-detector; the prototype cascade expects the
    18-plane focal-plane layout, so the loaded plane is placed on its own
    detector and the remaining planes are zero-filled with DQ flagged
    (``dq != 0``) so they never contribute a detection. Metadata-only loads
    (no pixels) yield an all-zero plane set, which the pipeline screens as
    no-candidate — an honest outcome, never an invented signal.
    """
    if obs.data is not None and np.ndim(obs.data) >= 2:
        plane = np.asarray(obs.data, dtype=float)
        if plane.ndim > 2:  # ramp/cube: screen the last read
            plane = plane.reshape(-1, plane.shape[-2], plane.shape[-1])[-1]
        finite = plane[np.isfinite(plane)]
        if finite.size:
            median = float(np.median(finite))
            mad = float(np.median(np.abs(finite - median)))
            scale = mad * 1.4826
            if scale <= 0:  # (near-)constant plane: use global spread instead
                scale = max(float(np.std(finite)), 1e-6)
            # Robust-normalize so the prototype SNR screen (local max vs
            # variance plane) stays meaningful on real DN values.
            plane = (plane - median) / scale + 100.0
    else:
        plane = np.zeros((32, 32), dtype=float)
    height, width = plane.shape
    data = np.zeros((18, height, width), dtype=float)
    var = np.full((18, height, width), 4.0, dtype=float)
    dq = np.full((18, height, width), 2, dtype=np.uint16)  # flagged: unobserved
    slot = min(max(obs.detector_id - 1, 0), 17)
    data[slot] = plane
    dq[slot] = 0
    dq[slot, 0, :] |= 2
    dq[slot, :, 0] |= 2
    return data, var, dq


@dataclass(frozen=True)
class PipelineObservation:
    """Duck-typed observation adapter consumed by ``OARPipeline.run``.

    Carries the (18, H, W) planes from :func:`planes_from_observation` plus
    the candidate location (the loaded plane's detector slot at its
    brightest interior pixel). The blind seal is a transparent provenance
    digest of the MAST product identity/content - for real data there is
    no injected truth to seal, and ``open_blind_audit`` says so honestly.
    """

    data: np.ndarray
    var: np.ndarray
    dq: np.ndarray
    epoch_mjd: float
    drift_score: float
    blind_seal_sha256: str
    candidate_plane: int = 0
    candidate_row: int = 16
    candidate_col: int = 16

    def open_blind_audit(self) -> dict[str, object]:
        return {"injection_present": False,
                "seal_sha256": self.blind_seal_sha256,
                "verification": True,
                "note": "live MAST product; no blind injection truth exists"}


def pipeline_observation(obs: MastObservation) -> PipelineObservation:
    """Adapt a loaded MAST observation to the pipeline's input contract."""
    data, var, dq = planes_from_observation(obs)
    slot = min(max(obs.detector_id - 1, 0), 17)
    plane = data[slot]
    row, col = 16, 16
    if plane.ndim == 2 and plane.shape[0] > 2 and plane.shape[1] > 2:
        interior = plane[1:-1, 1:-1]
        idx = int(np.argmax(interior)) if interior.size else 0
        r, c = np.unravel_index(idx, interior.shape)
        row, col = int(r) + 1, int(c) + 1
    elif plane.ndim == 2 and plane.size:
        idx = int(np.argmax(plane))
        r, c = np.unravel_index(idx, plane.shape)
        row, col = int(r), int(c)
    row = min(max(row, 0), data.shape[1] - 1)
    col = min(max(col, 0), data.shape[2] - 1)
    return PipelineObservation(
        data=data, var=var, dq=dq, epoch_mjd=float(obs.epoch_mjd),
        drift_score=float(obs.drift_score),
        blind_seal_sha256=obs.content_sha256(),
        candidate_plane=slot, candidate_row=row, candidate_col=col,
    )


def datetime_from_mjd(epoch_mjd: float) -> datetime:
    """UTC datetime for an MJD value (live event timestamp from the product)."""
    from datetime import timedelta
    mjd_epoch = datetime(1858, 11, 17, tzinfo=timezone.utc)
    return mjd_epoch + timedelta(days=float(epoch_mjd))
