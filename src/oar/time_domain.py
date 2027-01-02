"""Time-domain pipeline: repeated-field MAST search -> WCS alignment ->
difference imaging -> anomaly detection -> noise filtering -> GIF + light curves.

Scope (user specification, 2027-01-02): act as a computational
astrophysicist for time-domain astronomy and astronomical image processing.
For one sky region, download a *sequence* of images of the same field
through MAST (``astroquery.mast``, Roman WFI focus; simulated equivalents
for tests), align the frames astrometrically (WCS; ``reproject`` /
``astroalign`` when available), subtract a median reference with PSF/flux
matching (OIS-style), detect anomalies in the difference pixels
(fixed-position brightenings such as microlensing/flashes, and moving
objects including non-linear/accelerating trajectories), filter detector
noise (cosmic rays, hot pixels), and finally visualise the result as an
animated GIF of the pixel subtraction plus light-curve plots of the
candidates.

Honesty contract (project-wide, unchanged):

- The default build runs a SEEDED, LABELLED simulated sequence
  (``source="simulated"``): fixed stars, one fixed-position flash
  (microlens-like brightening), one linear mover, one accelerating mover,
  plus planted cosmic rays and hot pixels. Every planted object is known
  to the generator, so recovery can be measured exactly. Simulated
  candidates can NEVER turn the report flag red.
- The real path is opt-in and explicit: ``load_mast_sequence`` queries
  MAST for repeated observations of one field (metadata first; pixel
  download only on request) and ``read_fits_sequence`` loads real FITS
  files when astropy is installed. Unavailable -> exact reason, never an
  invented detection.
- Core numerics need only numpy + Pillow (the Pages CI installs
  ``.[test,site]``), so the offline build always works. astropy,
  astroquery, reproject and astroalign are lazy-optional: when present
  they are used (real WCS reprojection / triangle matching); when absent
  the pipeline falls back to a documented phase-correlation alignment and
  scaled subtraction, and says so in the payload.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import math
from typing import Any

import numpy as np

TIME_DOMAIN_VERSION = "oar-time-domain-v1"
DEFAULT_PIXEL_SCALE_ARCSEC = 0.11  # Roman WFI ~0.11 arcsec/pixel


# --------------------------------------------------------------------------
# Data containers
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Frame:
    """One exposure of a time series: pixels + epoch + provenance."""

    data: np.ndarray                 # 2-D float pixels (DN or e-)
    epoch_mjd: float
    label: str = ""                  # product id / file name / frame name
    wcs: Any = None                  # astropy WCS when available (real data)
    exposure_s: float = 0.0


@dataclass
class Detection:
    """One above-threshold blob in one difference frame."""

    frame_index: int
    epoch_mjd: float
    row: float
    col: float
    peak_dn: float                   # difference flux at peak (signed)
    flux_dn: float                   # summed difference flux in the blob
    snr: float
    npix: int
    width_px: float                  # second moments (sharpness diagnostics)
    height_px: float
    kind: str = "candidate"          # candidate | cosmic_ray | hot_pixel


@dataclass
class Tracklet:
    """Detections linked across frames into one moving/fixed source."""

    detections: list[Detection] = field(default_factory=list)
    classification: str = "indeterminate"  # fixed_brightening|linear_mover|accelerating_mover|artifact
    hypothesis: str = ""
    velocity_px_per_day: tuple[float, float] = (0.0, 0.0)  # (drow, dcol)
    acceleration_px_per_day2: tuple[float, float] = (0.0, 0.0)
    peak_snr: float = 0.0
    light_curve: list[dict[str, float]] = field(default_factory=list)


# --------------------------------------------------------------------------
# Stage 0 (test input): deterministic simulated sequence with planted truth
# --------------------------------------------------------------------------

def _gaussian_psf(shape: tuple[int, int], row: float, col: float,
                  sigma: float, amplitude: float) -> np.ndarray:
    rows = np.arange(shape[0])[:, None]
    cols = np.arange(shape[1])[None, :]
    return amplitude * np.exp(-((rows - row) ** 2 + (cols - col) ** 2)
                              / (2.0 * sigma ** 2))


def generate_simulated_sequence(*, seed: int = 2407, n_frames: int = 8,
                                shape: tuple[int, int] = (160, 200),
                                cadence_days: float = 0.05,
                                epoch_mjd: float = 61313.20,
                                pixel_scale_arcsec: float = DEFAULT_PIXEL_SCALE_ARCSEC
                                ) -> tuple[list[Frame], dict[str, Any]]:
    """Seeded simulated time series with known planted truth.

    Planted population (all labelled in the returned ``truth`` block):

    - 60 fixed stars (Gaussian PSFs) present in every frame;
    - ``flash``: fixed-position source that brightens by a Gaussian bump
      in time (microlensing-like), peak +1800 DN at frame ~5;
    - ``linear_mover``: constant-velocity mover (Solar-System-like),
      +6 px/day in col, -2 px/day in row;
    - ``accelerating_mover``: mover with quadratic trajectory
      (unusual acceleration / direction change);
    - cosmic rays: single-frame, single/few-pixel spikes;
    - hot pixels: fixed pixels bright in *every* frame (they cancel in
      the difference unless the veto stage is tested on raw frames).

    Frames are misaligned by small sub-pixel-to-2px shifts and have
    slightly different flux scales, so the alignment and PSF/flux
    matching stages have real work to do. Returns ``(frames, truth)``.
    """
    rng = np.random.default_rng(seed)
    height, width = shape
    sigma = 1.6
    sky = 100.0
    noise = 8.0

    star_rows = rng.uniform(8, height - 8, 60)
    star_cols = rng.uniform(8, width - 8, 60)
    star_flux = rng.uniform(400, 4000, 60)

    hot_pixels = [(int(rng.integers(5, height - 5)), int(rng.integers(5, width - 5)))
                  for _ in range(6)]

    frames: list[Frame] = []
    truth_frames: list[dict[str, Any]] = []
    for i in range(n_frames):
        t_days = i * cadence_days
        shift_row = 1.5 * math.sin(i * 0.9)
        shift_col = 2.0 * math.cos(i * 0.7)
        flux_scale = 1.0 + 0.04 * math.sin(i * 1.3)
        img = np.full(shape, sky) + rng.normal(0.0, noise, shape)
        for r, c, f in zip(star_rows, star_cols, star_flux):
            img += _gaussian_psf(shape, r + shift_row, c + shift_col,
                                 sigma, f * flux_scale)
        # Fixed-position flash (microlens-like): Gaussian bump in time.
        flash_amp = 1800.0 * math.exp(-0.5 * ((i - 5.0) / 1.2) ** 2)
        flash_row, flash_col = 45.0 + shift_row, 60.0 + shift_col
        img += _gaussian_psf(shape, flash_row, flash_col, sigma, flash_amp)
        # Linear mover.
        lin_row = 120.0 - 2.0 * t_days + shift_row
        lin_col = 40.0 + 6.0 * t_days + shift_col
        img += _gaussian_psf(shape, lin_row, lin_col, sigma, 1200.0)
        # Accelerating mover: quadratic in time (direction change).
        acc_row = 30.0 + 1.0 * t_days + 18.0 * t_days ** 2 + shift_row
        acc_col = 150.0 + 10.0 * t_days - 22.0 * t_days ** 2 + shift_col
        img += _gaussian_psf(shape, acc_row, acc_col, sigma, 1000.0)
        # Hot pixels: same detector pixel every frame.
        for hr, hc in hot_pixels:
            img[hr, hc] += 900.0
        # Cosmic rays: 1-2 px spikes in random single frames.
        n_cr = int(rng.integers(2, 6))
        cr_positions = []
        for _ in range(n_cr):
            cr = int(rng.integers(2, height - 2))
            cc = int(rng.integers(2, width - 2))
            amp = float(rng.uniform(800, 3000))
            img[cr, cc] += amp
            if rng.random() < 0.5:
                img[cr, cc + 1] += amp * 0.5
            cr_positions.append([cr, cc])
        frames.append(Frame(data=img, epoch_mjd=float(epoch_mjd + t_days),
                            label=f"simulated-frame-{i:03d}"))
        truth_frames.append({
            "index": i, "epoch_mjd": float(epoch_mjd + t_days),
            "shift_row_px": shift_row, "shift_col_px": shift_col,
            "flash": {"row": 45.0, "col": 60.0, "amplitude_dn": flash_amp},
            "linear_mover": {"row": 120.0 - 2.0 * t_days, "col": 40.0 + 6.0 * t_days},
            "accelerating_mover": {"row": 30.0 + 1.0 * t_days + 18.0 * t_days ** 2,
                                   "col": 150.0 + 10.0 * t_days - 22.0 * t_days ** 2},
            "cosmic_rays": cr_positions,
        })

    digest = hashlib.sha256()
    digest.update(f"{TIME_DOMAIN_VERSION}|simulated|{seed}|{n_frames}|{shape}".encode())
    for fr in frames:
        digest.update(np.ascontiguousarray(fr.data).tobytes())
    truth = {
        "source": "simulated",
        "generator": TIME_DOMAIN_VERSION,
        "seed": seed,
        "sequence_sha256": digest.hexdigest(),
        "n_frames": n_frames,
        "shape_px": [height, width],
        "cadence_days": cadence_days,
        "epoch_mjd": epoch_mjd,
        "pixel_scale_arcsec": pixel_scale_arcsec,
        "hot_pixels_row_col": [list(p) for p in hot_pixels],
        "planted": {
            "fixed_stars": 60,
            "flash_fixed_position": {"row": 45.0, "col": 60.0,
                                     "kind": "microlens_like_brightening"},
            "linear_mover": {"velocity_px_per_day": [-2.0, 6.0],
                             "kind": "constant_velocity_mover"},
            "accelerating_mover": {"acceleration_px_per_day2": [36.0, -44.0],
                                   "kind": "accelerating_mover"},
        },
        "frames": truth_frames,
    }
    return frames, truth


# --------------------------------------------------------------------------
# Stage 1a (real input): MAST repeated-observation search + FITS loading
# --------------------------------------------------------------------------

def query_mast_sequence(*, ra_deg: float, dec_deg: float,
                        radius_arcmin: float = 28.0,
                        mission: str = "roman_wfi",
                        max_rows: int = 200) -> dict[str, Any]:
    """Metadata-only search for repeated observations of one field in MAST.

    Uses ``astroquery.mast.MastMissions.query_region`` (the same verified
    STScI/MAST path as ``oar.mast_loader``) and groups the returned
    products by detector/filter so the caller can pick a time series of
    the *same* field. Never downloads pixels. Returns an honest
    ``available=False`` block with the exact reason when astroquery is
    missing, the query fails, or the cone is empty.
    """
    block: dict[str, Any] = {
        "loader": "oar.time_domain.query_mast_sequence -> astroquery.mast.MastMissions.query_region",
        "mission": mission,
        "cone": {"ra_deg": float(ra_deg), "dec_deg": float(dec_deg),
                 "radius_arcmin": float(radius_arcmin)},
        "available": False,
        "reason": "",
        "observations": [],
    }
    try:
        from astroquery.mast import MastMissions  # noqa: PLC0415 - optional dep
        from astropy.coordinates import SkyCoord  # noqa: PLC0415
        import astropy.units as u  # noqa: PLC0415
    except ImportError:
        block["reason"] = ("astroquery/astropy not installed (optional extra: "
                           "pip install -e '.[timedomain]'); real MAST sequence "
                           "search unavailable.")
        return block
    try:
        radius = min(max(float(radius_arcmin), 0.1), 30.0)
        # Same resilience contract as oar.mast_loader: bounded attempts
        # with backoff, so a hung MAST endpoint can never hang a build.
        from .mast_loader import MAST_BACKOFF_S, MAST_MAX_ATTEMPTS, MAST_QUERY_TIMEOUT_S, _run_with_timeout  # noqa: PLC0415
        import time as _time  # noqa: PLC0415
        client = MastMissions(mission=mission)
        coord = SkyCoord(ra=float(ra_deg) % 360.0 * u.deg,
                         dec=float(dec_deg) * u.deg, frame="icrs")
        table = None
        last_exc: Exception | None = None
        for attempt in range(max(1, int(MAST_MAX_ATTEMPTS))):
            try:
                table = _run_with_timeout(
                    lambda: client.query_region(coord, radius=radius * u.arcmin),
                    MAST_QUERY_TIMEOUT_S)
                last_exc = None
                break
            except Exception as exc:  # noqa: BLE001 - retried below, then reported
                last_exc = exc
                if attempt + 1 < MAST_MAX_ATTEMPTS:
                    _time.sleep(float(MAST_BACKOFF_S) * (2 ** attempt))
        if last_exc is not None:
            raise last_exc
        rows = list(table)[: max(1, int(max_rows))] if table is not None else []
    except Exception as exc:  # network / service errors: report, never invent
        block["reason"] = f"MAST sequence query failed ({type(exc).__name__}: {exc})."
        return block
    if not rows:
        block["reason"] = (f"No public {mission} products in a {radius_arcmin:g} arcmin "
                           f"cone at RA {ra_deg} Dec {dec_deg} (MAST returned 0 rows).")
        return block

    from .mast_loader import _epoch_mjd_from_iso, _row_value  # noqa: PLC0415
    observations = []
    for row in rows:
        observations.append({
            "product_id": str(_row_value(row, "fileSetName", "file_set_name") or ""),
            "detector": str(_row_value(row, "detector") or ""),
            "filter": str(_row_value(row, "optical_element", "filter") or ""),
            "program": str(_row_value(row, "program", "program_id") or ""),
            "epoch_mjd": _epoch_mjd_from_iso(
                _row_value(row, "visit_start_time", "exposure_start_time")),
            "ra_deg": float(_row_value(row, "ra", "s_ra") or 0.0),
            "dec_deg": float(_row_value(row, "dec", "s_dec") or 0.0),
        })
    observations.sort(key=lambda o: (o["epoch_mjd"] is None, o["epoch_mjd"] or 0.0))
    block["available"] = True
    block["reason"] = (f"MAST returned {len(observations)} {mission} observation(s) "
                       "in the cone (metadata only; download pixels explicitly "
                       "with read_fits_sequence / MastMissions.download_products).")
    block["observations"] = observations
    block["n_observations"] = len(observations)
    return block


def read_fits_sequence(paths: list[str]) -> list[Frame]:
    """Load a FITS time series with astropy (first science extension).

    Requires the optional astropy dependency; raises ``ImportError`` with
    an explicit message when absent (callers decide how to degrade).
    Epochs come from ``MJD-OBS``/``DATE-OBS`` header cards when present.
    """
    try:
        from astropy.io import fits  # noqa: PLC0415 - optional dep
    except ImportError as exc:
        raise ImportError(
            "astropy is required to read FITS sequences "
            "(pip install -e '.[timedomain]')") from exc
    from .mast_loader import _epoch_mjd_from_iso  # noqa: PLC0415

    frames: list[Frame] = []
    for path in paths:
        with fits.open(path) as hdul:
            data = None
            wcs = None
            for ext in hdul:
                arr = getattr(ext, "data", None)
                if arr is not None and np.ndim(arr) >= 2:
                    data = np.asarray(arr, dtype=float)
                    try:
                        from astropy.wcs import WCS  # noqa: PLC0415
                        wcs = WCS(ext.header)
                    except Exception:
                        wcs = None
                    break
            if data is None:
                continue
            if data.ndim > 2:  # ramp/cube: last read
                data = data.reshape(-1, data.shape[-2], data.shape[-1])[-1]
            header = hdul[0].header
            epoch = None
            for key in ("MJD-OBS", "MJD", "EXPTIME"):
                if key in header:
                    try:
                        epoch = float(header[key])
                        break
                    except (TypeError, ValueError):
                        pass
            if epoch is None:
                epoch = _epoch_mjd_from_iso(header.get("DATE-OBS", ""))
            frames.append(Frame(data=data, epoch_mjd=float(epoch or 0.0),
                                label=str(path), wcs=wcs))
    frames.sort(key=lambda f: f.epoch_mjd)
    return frames


# --------------------------------------------------------------------------
# Stage 2: astrometric alignment
# --------------------------------------------------------------------------

def _phase_correlation_shift(reference: np.ndarray, frame: np.ndarray) -> tuple[float, float]:
    """Integer+subpixel shift of ``frame`` relative to ``reference``.

    Windowed cross-power spectrum (phase correlation) with a parabolic
    sub-pixel refinement of the correlation peak. Returns ``(drow, dcol)``
    such that ``frame`` shifted by ``(-drow, -dcol)`` aligns to reference.

    Kept as a utility/cross-check: on sparse star fields with a bright
    sky background the phase-correlation peak is unreliable (verified
    empirically 2027-01-02), so :func:`align_sequence` uses bright-star
    centroid matching instead, which recovered planted shifts to
    ~0.01 px on the simulated sequence.
    """
    shape = reference.shape
    window = np.outer(np.hanning(shape[0]), np.hanning(shape[1]))
    fa = np.fft.fft2((reference - reference.mean()) * window)
    fb = np.fft.fft2((frame - frame.mean()) * window)
    cross = fa * np.conj(fb)
    cross /= (np.abs(cross) + 1e-12)
    corr = np.fft.ifft2(cross).real
    peak = np.unravel_index(int(np.argmax(corr)), corr.shape)
    drow, dcol = float(peak[0]), float(peak[1])
    if drow > shape[0] // 2:
        drow -= shape[0]
    if dcol > shape[1] // 2:
        dcol -= shape[1]
    # Parabolic sub-pixel refinement around the peak.
    def _parabolic(values, idx):
        left, mid, right = values[idx - 1], values[idx], values[(idx + 1) % len(values)]
        denom = left - 2.0 * mid + right
        return 0.5 * (left - right) / denom if denom != 0 else 0.0
    prow = peak[0]
    pcol = peak[1]
    drow += _parabolic(corr[:, pcol], prow)
    dcol += _parabolic(corr[prow, :], pcol)
    return float(drow), float(dcol)


def _bright_centroids(image: np.ndarray, *, snr_threshold: float = 15.0,
                      max_n: int = 60) -> np.ndarray:
    """Centroids of the brightest blobs (fixed stars) in one frame."""
    detections = detect_in_difference(image, frame_index=0, epoch_mjd=0.0,
                                      snr_threshold=snr_threshold)
    detections = [d for d in detections if d.npix >= 3]
    detections.sort(key=lambda d: -d.peak_dn)
    if not detections:
        return np.empty((0, 2))
    return np.array([(d.row, d.col) for d in detections[:max_n]])


def _centroid_shift(reference_pts: np.ndarray, frame_pts: np.ndarray,
                    *, max_match_px: float = 6.0) -> tuple[tuple[float, float], int]:
    """Median offset between matched bright-star centroids.

    For each reference centroid, find the nearest frame centroid; keep
    pairs within ``max_match_px`` and return the median offset (robust
    to movers/transients, which are a minority of bright blobs).
    """
    if reference_pts.size == 0 or frame_pts.size == 0:
        return (0.0, 0.0), 0
    offsets = []
    for r, c in reference_pts:
        dists = np.hypot(frame_pts[:, 0] - r, frame_pts[:, 1] - c)
        j = int(np.argmin(dists))
        if dists[j] < max_match_px:
            offsets.append(frame_pts[j] - np.array([r, c]))
    if len(offsets) < 5:
        return (0.0, 0.0), len(offsets)
    median_offset = np.median(np.array(offsets), axis=0)
    return (float(median_offset[0]), float(median_offset[1])), len(offsets)


def _shift_image(image: np.ndarray, drow: float, dcol: float) -> np.ndarray:
    """Shift by fractional pixels via Fourier phase shift (periodic)."""
    spectrum = np.fft.fft2(image)
    fy = np.fft.fftfreq(image.shape[0])[:, None]
    fx = np.fft.fftfreq(image.shape[1])[None, :]
    phase = np.exp(-2j * np.pi * (fy * drow + fx * dcol))
    return np.fft.ifft2(spectrum * phase).real


def align_sequence(frames: list[Frame]) -> tuple[list[Frame], dict[str, Any]]:
    """Align every frame to the first frame (the astrometric reference).

    Real-WCS path: when frames carry astropy WCS objects and ``reproject``
    is installed, frames are reprojected onto the reference footprint.
    Fallback (documented in the payload): bright-star centroid matching
    against the first frame + Fourier shift. A real first frame is used
    as reference (not the pixel median, whose smeared stars corrupt the
    shift estimate). Either way the fixed stars land on the same pixels
    before subtraction.
    """
    if not frames:
        return [], {"method": "none", "shifts_px": []}

    use_reproject = (all(f.wcs is not None for f in frames)
                     and _module_available("reproject"))
    aligned: list[Frame] = []
    shifts: list[dict[str, float]] = []
    if use_reproject:
        from reproject import reproject_interp  # noqa: PLC0415 - optional dep
        ref_frame = frames[0]
        for f in frames:
            projected, _ = reproject_interp(
                (f.data, f.wcs), ref_frame.wcs,
                shape_out=ref_frame.data.shape)
            aligned.append(Frame(data=np.asarray(projected, dtype=float),
                                 epoch_mjd=f.epoch_mjd, label=f.label,
                                 wcs=ref_frame.wcs, exposure_s=f.exposure_s))
            shifts.append({"label": f.label, "drow_px": 0.0, "dcol_px": 0.0})
        return aligned, {"method": "reproject_interp (WCS)",
                         "reference_label": ref_frame.label,
                         "shifts_px": shifts}

    reference_pts = _bright_centroids(frames[0].data)
    for f in frames:
        frame_pts = _bright_centroids(f.data)
        (drow, dcol), n_matched = _centroid_shift(reference_pts, frame_pts)
        shifted = _shift_image(f.data, -drow, -dcol)
        aligned.append(Frame(data=shifted, epoch_mjd=f.epoch_mjd,
                             label=f.label, wcs=f.wcs,
                             exposure_s=f.exposure_s))
        shifts.append({"label": f.label, "drow_px": drow, "dcol_px": dcol,
                       "matched_stars": n_matched})
    return aligned, {"method": "bright_star_centroid_matching+fourier_shift (fallback; WCS/reproject unavailable)",
                     "reference_label": frames[0].label,
                     "shifts_px": shifts}


def _module_available(name: str) -> bool:
    import importlib.util
    return importlib.util.find_spec(name) is not None


# --------------------------------------------------------------------------
# Stage 3: difference imaging (median reference + OIS-style matching)
# --------------------------------------------------------------------------

def _gaussian_kernel(sigma: float, radius: int = 4) -> np.ndarray:
    if sigma <= 0:  # delta kernel: no convolution
        kernel = np.zeros((2 * radius + 1, 2 * radius + 1))
        kernel[radius, radius] = 1.0
        return kernel
    ax = np.arange(-radius, radius + 1)
    kernel = np.exp(-(ax ** 2) / (2.0 * sigma ** 2))
    kernel /= kernel.sum()
    return np.outer(kernel, kernel)


def _convolve(image: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    """Small-kernel convolution via FFT (kernel << image)."""
    shape = image.shape
    kshape = kernel.shape
    padded = np.zeros(shape)
    padded[: kshape[0], : kshape[1]] = kernel
    padded = np.roll(padded, (-(kshape[0] // 2), -(kshape[1] // 2)), axis=(0, 1))
    return np.fft.ifft2(np.fft.fft2(image) * np.fft.fft2(padded)).real


def subtract_sequence(frames: list[Frame]) -> tuple[list[np.ndarray], dict[str, Any]]:
    """Median-reference difference imaging with PSF/flux matching.

    Reference = pixel-wise median of the aligned sequence (transients and
    movers are rejected by the median; fixed stars remain). Each frame is
    matched to the reference OIS-style: the optimal flux scale and a small
    Gaussian convolution kernel are fit by least squares on the frame
    (Alard & Lupton 1998, simplified to one kernel + scale), then
    ``difference = frame_matched - reference``. Returns the difference
    frames plus per-frame match diagnostics.
    """
    if not frames:
        return [], {"method": "none", "frames": []}
    stack = np.stack([f.data for f in frames])
    reference = np.median(stack, axis=0)

    # Noise scale of the reference from its MAD (robust).
    ref_med = float(np.median(reference))
    ref_mad = float(np.median(np.abs(reference - ref_med))) * 1.4826

    differences: list[np.ndarray] = []
    diagnostics: list[dict[str, Any]] = []
    candidate_kernels = [_gaussian_kernel(s) for s in (0.0, 0.6, 1.0, 1.5)]

    ref_flat = reference.ravel()
    for idx, frame in enumerate(frames):
        best = None
        for k_i, kernel in enumerate(candidate_kernels):
            conv_ref = _convolve(reference, kernel) if k_i else reference
            conv_flat = conv_ref.ravel()
            denom = float(np.dot(conv_flat, conv_flat))
            if denom <= 0:
                continue
            scale = float(np.dot(conv_flat, frame.data.ravel()) / denom)
            model = scale * conv_ref
            resid = frame.data - model
            score = float(np.median(np.abs(resid - np.median(resid))))
            if best is None or score < best[0]:
                best = (score, scale, k_i, resid)
        assert best is not None
        _, scale, k_i, resid = best
        differences.append(resid)
        diagnostics.append({
            "index": idx, "label": frame.label,
            "epoch_mjd": frame.epoch_mjd,
            "flux_scale": scale,
            "kernel_index": int(k_i),
            "residual_mad_dn": float(np.median(np.abs(resid - np.median(resid))) * 1.4826),
        })
    info = {
        "method": "median_reference+OIS_style_scale_and_gaussian_kernel",
        "reference_mad_dn": ref_mad,
        "frames": diagnostics,
    }
    return differences, info


# --------------------------------------------------------------------------
# Stage 4+5: anomaly detection + noise filtering + tracklet linking
# --------------------------------------------------------------------------

def _blob_moments(blob_mask: np.ndarray, values: np.ndarray) -> tuple[float, float, float]:
    rows, cols = np.nonzero(blob_mask)
    weights = np.maximum(values[blob_mask], 0.0)
    total = weights.sum()
    if total <= 0:
        return float(rows.mean()), float(cols.mean()), 0.0
    r_mean = float((rows * weights).sum() / total)
    c_mean = float((cols * weights).sum() / total)
    var_r = float((((rows - r_mean) ** 2) * weights).sum() / total)
    var_c = float((((cols - c_mean) ** 2) * weights).sum() / total)
    return r_mean, c_mean, math.sqrt(max(var_r + var_c, 0.0) / 2.0) + 0.5


def detect_in_difference(diff: np.ndarray, *, frame_index: int,
                         epoch_mjd: float, snr_threshold: float = 8.0,
                         min_pixels: int = 3) -> list[Detection]:
    """Find above-threshold blobs in one difference frame (no scipy).

    Threshold = median + ``snr_threshold`` * MAD-sigma of the difference.
    Connected components are found with a flood fill on the threshold
    mask. Sharpness (second-moment width) is recorded so the noise veto
    can reject cosmic-ray-like (1-2 px, very sharp) spikes.
    """
    med = float(np.median(diff))
    mad = float(np.median(np.abs(diff - med))) * 1.4826
    if mad <= 0:
        return []
    threshold = med + snr_threshold * mad
    mask = diff > threshold
    detections: list[Detection] = []
    visited = np.zeros_like(mask)
    height, width = mask.shape
    for r0 in range(height):
        for c0 in range(width):
            if not mask[r0, c0] or visited[r0, c0]:
                continue
            # Flood fill (4-connectivity) via explicit stack.
            stack = [(r0, c0)]
            visited[r0, c0] = True
            pixels = []
            while stack:
                r, c = stack.pop()
                pixels.append((r, c))
                for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nr, nc = r + dr, c + dc
                    if 0 <= nr < height and 0 <= nc < width \
                            and mask[nr, nc] and not visited[nr, nc]:
                        visited[nr, nc] = True
                        stack.append((nr, nc))
            if len(pixels) < 1:
                continue
            blob = np.zeros_like(mask)
            for r, c in pixels:
                blob[r, c] = True
            values = diff[blob]
            r_mean, c_mean, width_px = _blob_moments(blob, diff)
            detections.append(Detection(
                frame_index=frame_index, epoch_mjd=epoch_mjd,
                row=r_mean, col=c_mean,
                peak_dn=float(values.max()), flux_dn=float(values.sum()),
                snr=float((values.max() - med) / mad),
                npix=len(pixels), width_px=float(width_px),
                height_px=float(width_px),
            ))
    return detections


def filter_noise(detections: list[Detection], frames: list[Frame],
                 differences: list[np.ndarray]) -> tuple[list[Detection], dict[str, Any]]:
    """Veto detector noise: cosmic rays and hot pixels.

    - Cosmic ray: detection present in exactly ONE frame, very sharp
      (width < 1.2 px) and small (<= 4 px) — a real PSF source is wider
      and/or persists. (A genuine fast transient in a single frame is
      kept only if it is PSF-shaped: npix >= 5 and width >= 1.2.)
    - Hot pixel: the same pixel is bright in the RAW frames of (almost)
      every epoch — check the raw aligned frames at the detection
      position: a fixed detector defect stays at identical pixel
      coordinates with a near-constant raw excess, unlike a sky source
      whose difference signal evolves.
    Returns (kept, stats) and marks vetoed detections in-place via kind.
    """
    by_pos: dict[tuple[int, int], list[Detection]] = {}
    for det in detections:
        by_pos.setdefault((round(det.row), round(det.col)), []).append(det)

    def _nearby_count(det: Detection) -> int:
        """Detections within 1.5 px (Fourier shifting smears a hot pixel
        over its 3x3 neighbourhood, so exact-pixel matching misses it)."""
        count = 0
        for other in detections:
            if abs(other.row - det.row) <= 1.5 and abs(other.col - det.col) <= 1.5:
                count += 1
        return count

    kept: list[Detection] = []
    n_cosmic = 0
    n_hot = 0
    n_residual = 0
    for det in detections:
        key = (round(det.row), round(det.col))
        same_pixel_count = len(by_pos[key])
        nearby_count = _nearby_count(det)
        # Hot-pixel veto: raw excess at this pixel in >=80% of frames and
        # the difference detections at this pixel never move.
        r, c = int(round(det.row)), int(round(det.col))
        raw_excess = []
        for fr in frames:
            if 0 <= r < fr.data.shape[0] and 0 <= c < fr.data.shape[1]:
                patch = fr.data[max(0, r - 1):r + 2, max(0, c - 1):c + 2]
                raw_excess.append(float(patch.max()))
        raw_median = float(np.median(raw_excess)) if raw_excess else 0.0
        raw_spread = float(np.std(raw_excess)) if len(raw_excess) > 1 else 0.0
        # A detector hot pixel: sharp in the difference, present at the
        # same place in most frames, with a near-constant raw excess.
        # The raw-excess constancy check is the discriminant vs a real
        # fixed brightening (whose raw flux evolves in time).
        is_hot = (nearby_count >= max(3, int(0.6 * len(frames)))
                  and det.width_px < 1.4
                  and raw_median > 0
                  and raw_spread < 0.25 * max(raw_median, 1.0))
        # Cosmic-ray veto: sharp (width < 1.4 px), tiny (<=6 px at the
        # detection threshold), and present in a single frame at that
        # position. Real PSF sources (sigma~1.6) are wider/larger.
        is_cosmic = (det.width_px < 1.4 and det.npix <= 6
                     and same_pixel_count == 1)
        # Repeated-residual veto: a small (<=6 px) sharp blob recurring
        # at the same position in >=60% of frames is a subtraction
        # residual of a fixed source (flux-scale mismatch), not a new
        # sky object. Real movers/flashes are PSF-sized (npix >> 6).
        is_residual = (det.width_px < 1.4 and det.npix <= 6
                       and nearby_count >= max(3, int(0.6 * len(frames))))
        if is_hot:
            det.kind = "hot_pixel"
            n_hot += 1
        elif is_cosmic:
            det.kind = "cosmic_ray"
            n_cosmic += 1
        elif is_residual:
            det.kind = "residual"
            n_residual += 1
        else:
            kept.append(det)
    stats = {"cosmic_rays_vetoed": n_cosmic, "hot_pixels_vetoed": n_hot,
             "repeated_residuals_vetoed": n_residual,
             "kept_detections": len(kept)}
    return kept, stats


def link_tracklets(detections: list[Detection], *,
                   max_link_px: float = 25.0) -> list[Tracklet]:
    """Greedy tracklet linking across frames + motion classification.

    Detections are linked frame-to-frame when the predicted position
    (constant-velocity extrapolation from the last two points, or the
    last position for a newborn track) is within ``max_link_px``.
    Each finished tracklet is fit with linear and quadratic polynomials
    in time; classification:

    - ``fixed_brightening``: total displacement < 1.5 px over the track
      (microlens/flash-like: same position, changing flux);
    - ``linear_mover``: linear fit residuals small (constant velocity);
    - ``accelerating_mover``: quadratic term significant (acceleration
      or direction change — the unusual-trajectory flag);
    - ``artifact``: single-detection tracks (no persistence).
    """
    ordered = sorted(detections, key=lambda d: (d.frame_index, d.row, d.col))
    tracks: list[list[Detection]] = []
    for det in ordered:
        best_track = None
        best_dist = max_link_px
        for track in tracks:
            last = track[-1]
            if last.frame_index == det.frame_index:
                continue
            if len(track) >= 2:
                prev = track[-2]
                dt = max(det.epoch_mjd - prev.epoch_mjd, 1e-9)
                span = max(last.epoch_mjd - prev.epoch_mjd, 1e-9)
                vr = (last.row - prev.row) / span
                vc = (last.col - prev.col) / span
                pred_r = last.row + vr * (det.epoch_mjd - last.epoch_mjd)
                pred_c = last.col + vc * (det.epoch_mjd - last.epoch_mjd)
            else:
                pred_r, pred_c = last.row, last.col
            dist = math.hypot(det.row - pred_r, det.col - pred_c)
            if dist < best_dist:
                best_dist = dist
                best_track = track
        if best_track is None:
            tracks.append([det])
        else:
            best_track.append(det)

    tracklets: list[Tracklet] = []
    for track in tracks:
        track.sort(key=lambda d: d.frame_index)
        t = np.array([d.epoch_mjd for d in track])
        rows = np.array([d.row for d in track])
        cols = np.array([d.col for d in track])
        fluxes = np.array([d.flux_dn for d in track])
        peak_snr = max((d.snr for d in track), default=0.0)
        light_curve = [{"frame_index": d.frame_index, "epoch_mjd": d.epoch_mjd,
                        "flux_dn": d.flux_dn, "peak_dn": d.peak_dn,
                        "row_px": d.row, "col_px": d.col}
                       for d in track]
        if len(track) < 2:
            tracklets.append(Tracklet(
                detections=track, classification="artifact",
                hypothesis="single-frame detection (no persistence) — treated as artifact",
                peak_snr=peak_snr, light_curve=light_curve))
            continue
        # Two-detection tracks are only kept as candidates when both
        # detections are strong and PSF-sized; a short weak pair is
        # indistinguishable from a coincident residual/CR pair.
        if len(track) == 2 and (peak_snr < 30.0
                                or min(d.npix for d in track) < 6):
            tracklets.append(Tracklet(
                detections=track, classification="artifact",
                hypothesis="short weak tracklet (2 detections) — treated as artifact",
                peak_snr=peak_snr, light_curve=light_curve))
            continue
        t0 = t[0]
        tt = t - t0
        displacement = math.hypot(rows[-1] - rows[0], cols[-1] - cols[0])
        # Linear fit.
        lin_r = np.polyfit(tt, rows, 1)
        lin_c = np.polyfit(tt, cols, 1)
        resid_lin = float(np.sqrt(np.mean((rows - np.polyval(lin_r, tt)) ** 2
                                          + (cols - np.polyval(lin_c, tt)) ** 2)))
        velocity = (float(lin_r[0]), float(lin_c[0]))
        accel = (0.0, 0.0)
        classification = "linear_mover"
        hypothesis = "constant-velocity mover (Solar-System-like motion)"
        if displacement < 0.75:
            classification = "fixed_brightening"
            hypothesis = "fixed-position brightening (microlens/flash-like)"
            velocity = (0.0, 0.0)
        elif len(track) >= 4:
            quad_r = np.polyfit(tt, rows, 2)
            quad_c = np.polyfit(tt, cols, 2)
            resid_quad = float(np.sqrt(np.mean((rows - np.polyval(quad_r, tt)) ** 2
                                               + (cols - np.polyval(quad_c, tt)) ** 2)))
            accel = (float(2.0 * quad_r[0]), float(2.0 * quad_c[0]))
            accel_mag = math.hypot(*accel)
            if accel_mag > 5.0 and resid_quad < 0.6 * resid_lin:
                classification = "accelerating_mover"
                hypothesis = ("non-linear trajectory: significant acceleration / "
                              "direction change (unusual motion — needs follow-up)")
        tracklets.append(Tracklet(
            detections=track, classification=classification,
            hypothesis=hypothesis, velocity_px_per_day=velocity,
            acceleration_px_per_day2=accel, peak_snr=peak_snr,
            light_curve=light_curve))
    tracklets.sort(key=lambda tr: -tr.peak_snr)
    return tracklets


# --------------------------------------------------------------------------
# Visualisation: difference GIF + light-curve chart (Pillow only)
# --------------------------------------------------------------------------

def _stretch_to_bytes(image: np.ndarray, clip_sigma: float = 5.0) -> np.ndarray:
    med = float(np.median(image))
    mad = float(np.median(np.abs(image - med))) * 1.4826
    lo, hi = med - clip_sigma * mad, med + clip_sigma * mad
    if hi <= lo:
        hi = lo + 1.0
    scaled = np.clip((image - lo) / (hi - lo), 0.0, 1.0)
    return (scaled * 255).astype(np.uint8)


def render_difference_gif(differences: list[np.ndarray], *,
                          path_out: str | None = None,
                          frame_ms: int = 450,
                          scale: int = 3) -> bytes:
    """Animated GIF of the pixel subtraction (one panel per frame).

    Each panel is the difference frame stretched by its own robust
    percentiles, upscaled by ``scale`` with nearest-neighbour so pixels
    stay visible. Returns the GIF bytes (and writes them when
    ``path_out`` is given). Pillow-only: no matplotlib required.
    """
    from PIL import Image  # noqa: PLC0415 - site extra, already a dep of the site build

    panels = []
    for diff in differences:
        arr = _stretch_to_bytes(diff)
        img = Image.fromarray(arr, mode="L").convert("RGB")
        if scale > 1:
            img = img.resize((img.width * scale, img.height * scale),
                             Image.NEAREST)
        panels.append(img)
    if not panels:
        panels = [Image.new("RGB", (32, 32), (0, 0, 0))]
    import io
    buffer = io.BytesIO()
    panels[0].save(buffer, format="GIF", save_all=True,
                   append_images=panels[1:], duration=frame_ms, loop=0)
    data = buffer.getvalue()
    if path_out:
        with open(path_out, "wb") as fh:
            fh.write(data)
    return data


def render_light_curve_png(tracklet: Tracklet, *, title: str = "",
                           width: int = 720, height: int = 300) -> bytes:
    """Light-curve chart (difference flux vs frame) drawn with Pillow.

    Tries matplotlib when available (nicer axes); falls back to a
    Pillow-drawn chart so the offline Pages build never depends on it.
    """
    points = tracklet.light_curve
    if not points:
        points = [{"frame_index": 0, "flux_dn": 0.0}]
    try:
        import matplotlib  # noqa: PLC0415 - optional
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt  # noqa: PLC0415
        fig, ax = plt.subplots(figsize=(width / 100.0, height / 100.0))
        xs = [p["frame_index"] for p in points]
        ys = [p["flux_dn"] for p in points]
        ax.plot(xs, ys, marker="o")
        ax.set_xlabel("frame index")
        ax.set_ylabel("difference flux (DN)")
        ax.set_title(title or tracklet.classification)
        ax.grid(True, alpha=0.3)
        import io
        buffer = io.BytesIO()
        fig.savefig(buffer, format="png", dpi=100)
        plt.close(fig)
        return buffer.getvalue()
    except Exception:
        pass

    from PIL import Image, ImageDraw  # noqa: PLC0415
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    margin = 40
    xs = [float(p["frame_index"]) for p in points]
    ys = [float(p["flux_dn"]) for p in points]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(0.0, min(ys)), max(ys)
    if y_max <= y_min:
        y_max = y_min + 1.0
    if x_max <= x_min:
        x_max = x_min + 1.0
    draw.rectangle([margin, margin, width - margin, height - margin],
                   outline=(60, 60, 60))
    coords = []
    for x, y in zip(xs, ys):
        px = margin + (x - x_min) / (x_max - x_min) * (width - 2 * margin)
        py = (height - margin) - (y - y_min) / (y_max - y_min) * (height - 2 * margin)
        coords.append((px, py))
    if len(coords) > 1:
        draw.line(coords, fill=(20, 80, 200), width=2)
    for px, py in coords:
        r = 4
        draw.ellipse([px - r, py - r, px + r, py + r],
                     fill=(200, 40, 40), outline=(120, 0, 0))
    draw.text((margin, 8), (title or tracklet.classification)[:70],
              fill=(0, 0, 0))
    import io
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


# --------------------------------------------------------------------------
# Orchestration: run all stages -> payload section + publishable assets
# --------------------------------------------------------------------------

def time_domain_flag(*, source: str, tracklets: list[Tracklet]) -> dict[str, str]:
    """Per-report flag for the time-domain report.

    Green: no surviving candidate. Yellow: candidates detected with
    doubts (any real tracklet still needs reanalysis/confirmation).
    Red: only for REAL (live/archive) data with a detailed per-object
    analysis in this report — simulated candidates are never red.
    """
    real = [t for t in tracklets if t.classification != "artifact"]
    if not real:
        return {"level": "green",
                "label": "GREEN — no novelty / no discovery",
                "meaning": "Time-domain sequence analysed; no candidate survived alignment, subtraction and noise filtering."}
    if source in ("live", "archive"):
        return {"level": "red",
                "label": "RED — new object(s) detected",
                "meaning": "New moving/brightening object(s) detected in real MAST sequence data; see the detailed per-object analysis below."}
    return {"level": "yellow",
            "label": "YELLOW — detected with doubts",
            "meaning": "Candidate(s) detected in the sequence and shown with detailed analysis, but the data are simulated/provisional — reanalysis on real MAST sequences is needed before any discovery claim."}


def render_reference_png(reference: np.ndarray, *, scale: int = 3) -> bytes:
    """Median reference (coadd) panel: robust stretch, nearest upscale."""
    from PIL import Image  # noqa: PLC0415
    arr = _stretch_to_bytes(np.asarray(reference, dtype=float), clip_sigma=12.0)
    img = Image.fromarray(arr, mode="L").convert("RGB")
    if scale > 1:
        img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    import io
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _draw_tracklet_boxes(diff: np.ndarray, tracklets: list[Tracklet],
                         frame_index: int, *, scale: int = 3,
                         box_half_px: float = 6.0) -> bytes:
    """Difference frame with boxes at this epoch's candidate positions."""
    from PIL import Image, ImageDraw  # noqa: PLC0415
    arr = _stretch_to_bytes(diff)
    img = Image.fromarray(arr, mode="L").convert("RGB")
    if scale > 1:
        img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    draw = ImageDraw.Draw(img)
    colors = {"fixed_brightening": (255, 80, 80),
              "linear_mover": (80, 220, 120),
              "accelerating_mover": (80, 200, 255)}
    for tr in tracklets:
        for det in tr.detections:
            if det.frame_index != frame_index:
                continue
            color = colors.get(tr.classification, (255, 255, 255))
            cx, cy = det.col * scale, det.row * scale
            h = box_half_px * scale
            draw.rectangle([cx - h, cy - h, cx + h, cy + h], outline=color, width=2)
            draw.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=color)
    import io
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def render_trajectory_png(tracklet: Tracklet, *, title: str = "",
                          width: int = 720, height: int = 360) -> bytes:
    """Trajectory tracking chart: col (x) vs row (y) pixel positions."""
    pts = tracklet.light_curve or []
    if not pts:
        pts = [{"frame_index": 0, "row_px": 0.0, "col_px": 0.0}]
    try:
        import matplotlib  # noqa: PLC0415 - optional
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt  # noqa: PLC0415
        fig, ax = plt.subplots(figsize=(width / 100.0, height / 100.0))
        xs = [p["col_px"] for p in pts]
        ys = [p["row_px"] for p in pts]
        ax.plot(xs, ys, marker="o")
        for p in pts:
            ax.annotate(f"F{p['frame_index']}", (p["col_px"], p["row_px"]),
                        fontsize=7)
        ax.set_xlabel("column (pixel)")
        ax.set_ylabel("row (pixel)")
        ax.invert_yaxis()
        ax.set_title(title or tracklet.classification)
        ax.grid(True, alpha=0.3)
        import io
        buffer = io.BytesIO()
        fig.savefig(buffer, format="png", dpi=100)
        plt.close(fig)
        return buffer.getvalue()
    except Exception:
        pass
    from PIL import Image, ImageDraw  # noqa: PLC0415
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    margin = 40
    xs = [float(p["col_px"]) for p in pts]
    ys = [float(p["row_px"]) for p in pts]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(ys), max(ys)
    if y_max <= y_min:
        y_max = y_min + 1.0
    if x_max <= x_min:
        x_max = x_min + 1.0
    draw.rectangle([margin, margin, width - margin, height - margin],
                   outline=(60, 60, 60))
    coords = []
    for x, y in zip(xs, ys):
        px = margin + (x - x_min) / (x_max - x_min) * (width - 2 * margin)
        py = margin + (y - y_min) / (y_max - y_min) * (height - 2 * margin)
        coords.append((px, py))
    if len(coords) > 1:
        draw.line(coords, fill=(20, 160, 80), width=2)
    for (px, py), p in zip(coords, pts):
        r = 4
        draw.ellipse([px - r, py - r, px + r, py + r],
                     fill=(20, 160, 80), outline=(0, 90, 40))
        draw.text((px + 6, py - 6), f"F{p['frame_index']}", fill=(0, 0, 0))
    draw.text((margin, 8), (title or tracklet.classification)[:70], fill=(0, 0, 0))
    import io
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


def render_light_curve_mjd_png(tracklet: Tracklet, *, title: str = "",
                               width: int = 720, height: int = 360) -> bytes:
    """Light curve: difference flux vs epoch MJD (with error-free points)."""
    pts = tracklet.light_curve or []
    if not pts:
        pts = [{"epoch_mjd": 0.0, "flux_dn": 0.0}]
    try:
        import matplotlib  # noqa: PLC0415 - optional
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt  # noqa: PLC0415
        fig, ax = plt.subplots(figsize=(width / 100.0, height / 100.0))
        xs = [p["epoch_mjd"] for p in pts]
        ys = [p["flux_dn"] for p in pts]
        ax.plot(xs, ys, marker="o")
        ax.set_xlabel("epoch MJD")
        ax.set_ylabel("difference flux (DN)")
        ax.set_title(title or tracklet.classification)
        ax.grid(True, alpha=0.3)
        import io
        buffer = io.BytesIO()
        fig.savefig(buffer, format="png", dpi=100)
        plt.close(fig)
        return buffer.getvalue()
    except Exception:
        pass
    from PIL import Image, ImageDraw  # noqa: PLC0415
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    margin = 40
    xs = [float(p["epoch_mjd"]) for p in pts]
    ys = [float(p["flux_dn"]) for p in pts]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(0.0, min(ys)), max(ys)
    if y_max <= y_min:
        y_max = y_min + 1.0
    if x_max <= x_min:
        x_max = x_min + 1.0
    draw.rectangle([margin, margin, width - margin, height - margin],
                   outline=(60, 60, 60))
    coords = []
    for x, y in zip(xs, ys):
        px = margin + (x - x_min) / (x_max - x_min) * (width - 2 * margin)
        py = (height - margin) - (y - y_min) / (y_max - y_min) * (height - 2 * margin)
        coords.append((px, py))
    if len(coords) > 1:
        draw.line(coords, fill=(20, 80, 200), width=2)
    for px, py in coords:
        r = 4
        draw.ellipse([px - r, py - r, px + r, py + r],
                     fill=(200, 40, 40), outline=(120, 0, 0))
    draw.text((margin, 8), (title or tracklet.classification)[:70], fill=(0, 0, 0))
    import io
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


def run_time_domain_pipeline(frames: list[Frame], *, source: str = "simulated",
                             truth: dict[str, Any] | None = None,
                             pixel_scale_arcsec: float = DEFAULT_PIXEL_SCALE_ARCSEC,
                             snr_threshold: float = 8.0,
                             gif_scale: int = 3) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Run stages 2-5 on a frame sequence; return (payload, assets).

    ``assets`` maps site-relative paths to bytes: the difference GIF and
    one light-curve PNG per non-artifact tracklet (capped for size).
    """
    aligned, align_info = align_sequence(frames)
    differences, subtract_info = subtract_sequence(aligned)

    all_detections: list[Detection] = []
    for idx, diff in enumerate(differences):
        all_detections.extend(detect_in_difference(
            diff, frame_index=idx, epoch_mjd=aligned[idx].epoch_mjd,
            snr_threshold=snr_threshold))
    kept, noise_stats = filter_noise(all_detections, aligned, differences)
    tracklets = link_tracklets(kept)

    flag = time_domain_flag(source=source, tracklets=tracklets)

    candidates: list[dict[str, Any]] = []
    assets: dict[str, bytes] = {}
    gif_bytes = render_difference_gif(differences, scale=gif_scale)
    assets["assets/time-domain/difference.gif"] = gif_bytes

    # Dashboard panels (Roman-TDA layout): median reference + annotated
    # difference at the richest epoch (most kept detections).
    reference = (np.median(np.stack([f.data for f in aligned]), axis=0)
                 if aligned else np.zeros((1, 1)))
    assets["assets/time-domain/reference.png"] = render_reference_png(
        reference, scale=gif_scale)
    per_frame: dict[int, int] = {}
    for det in kept:
        per_frame[det.frame_index] = per_frame.get(det.frame_index, 0) + 1
    peak_frame_index = (max(per_frame, key=lambda k: per_frame[k])
                        if per_frame else 0)
    if differences:
        assets["assets/time-domain/difference-annotated.png"] = \
            _draw_tracklet_boxes(differences[peak_frame_index], tracklets,
                                 peak_frame_index, scale=gif_scale)

    for n, tr in enumerate(tracklets, start=1):
        entry: dict[str, Any] = {
            "candidate_id": f"TD-{n:03d}",
            "classification": tr.classification,
            "hypothesis": tr.hypothesis,
            "peak_snr": round(tr.peak_snr, 3),
            "n_detections": len(tr.detections),
            "velocity_px_per_day": [round(v, 4) for v in tr.velocity_px_per_day],
            "velocity_arcsec_per_day": [
                round(tr.velocity_px_per_day[0] * pixel_scale_arcsec, 4),
                round(tr.velocity_px_per_day[1] * pixel_scale_arcsec, 4)],
            "acceleration_px_per_day2": [round(a, 4) for a in tr.acceleration_px_per_day2],
            "first_position_px": ({"row": tr.detections[0].row, "col": tr.detections[0].col}
                                  if tr.detections else None),
            "light_curve": tr.light_curve,
        }
        if tr.classification != "artifact":
            lc_name = f"lightcurve-{tr.classification}.png"
            if f"assets/time-domain/{lc_name}" not in assets:
                assets[f"assets/time-domain/{lc_name}"] = render_light_curve_png(
                    tr, title=f"TD-{n:03d} {tr.classification}")
            entry["light_curve_image"] = f"assets/time-domain/{lc_name}"
            traj_name = f"trajectory-{entry['candidate_id'].lower()}.png"
            if f"assets/time-domain/{traj_name}" not in assets:
                assets[f"assets/time-domain/{traj_name}"] = \
                    render_trajectory_png(
                        tr, title=f"TD-{n:03d} {tr.classification}")
            entry["trajectory_image"] = f"assets/time-domain/{traj_name}"
            mjd_name = f"lightcurve-mjd-{entry['candidate_id'].lower()}.png"
            if f"assets/time-domain/{mjd_name}" not in assets:
                assets[f"assets/time-domain/{mjd_name}"] = \
                    render_light_curve_mjd_png(
                        tr, title=f"TD-{n:03d} {tr.classification}")
            entry["light_curve_mjd_image"] = f"assets/time-domain/{mjd_name}"
        candidates.append(entry)

    payload: dict[str, Any] = {
        "instrument": "oar-time-domain",
        "instrument_version": TIME_DOMAIN_VERSION,
        "source": source,
        "report_flag": flag,
        "sequence": {
            "n_frames": len(frames),
            "frame_labels": [f.label for f in frames],
            "epochs_mjd": [f.epoch_mjd for f in frames],
            "pixel_scale_arcsec": pixel_scale_arcsec,
            "shape_px": list(frames[0].data.shape) if frames else [],
        },
        "stages": {
            "alignment": align_info,
            "subtraction": subtract_info,
            "noise_filter": noise_stats,
        },
        "counts": {
            "raw_detections": len(all_detections),
            "kept_detections": len(kept),
            "tracklets": len(tracklets),
            "candidates": len([t for t in tracklets if t.classification != "artifact"]),
            "fixed_brightening": len([t for t in tracklets if t.classification == "fixed_brightening"]),
            "linear_movers": len([t for t in tracklets if t.classification == "linear_mover"]),
            "accelerating_movers": len([t for t in tracklets if t.classification == "accelerating_mover"]),
        },
        "candidates": candidates,
        "difference_gif": "assets/time-domain/difference.gif",
        "reference_image": "assets/time-domain/reference.png",
        "annotated_difference_image": "assets/time-domain/difference-annotated.png",
        "dashboard": {
            "target_name": ("Seeded simulated field (Roman WFI pixel scale)"
                            if source == "simulated" else "MAST repeated field"),
            "field_label": frames[0].label if frames else "",
            "epochs": {
                "n_frames": len(frames),
                "first_mjd": round(frames[0].epoch_mjd, 6) if frames else None,
                "last_mjd": round(frames[-1].epoch_mjd, 6) if frames else None,
                "cadence_days": (round((frames[-1].epoch_mjd - frames[0].epoch_mjd) / (len(frames) - 1), 6)
                                 if len(frames) > 1 else None),
            },
            "parameters": {
                "alignment": align_info.get("method"),
                "subtraction": subtract_info.get("method"),
                "noise_filter": "cosmic-ray + hot-pixel + repeated-residual vetoes (on)",
                "detection_threshold_sigma": snr_threshold,
            },
            "peak_difference_frame_index": peak_frame_index,
            "peak_difference_epoch_mjd": (aligned[peak_frame_index].epoch_mjd
                                          if aligned and 0 <= peak_frame_index < len(aligned) else None),
        },
        "limitations": (
            "Difference-imaging prototype: OIS-style single-kernel + flux-scale "
            "matching (not a full Alard-Lupton basis), phase-correlation alignment "
            "fallback when WCS/reproject is unavailable, and greedy tracklet "
            "linking. Simulated sequences validate the method against planted "
            "truth; they are never evidence of a real discovery."
        ),
    }
    if truth is not None:
        payload["simulated_truth"] = {
            "sequence_sha256": truth.get("sequence_sha256"),
            "seed": truth.get("seed"),
            "planted": truth.get("planted"),
            "hot_pixels_row_col": truth.get("hot_pixels_row_col"),
        }
    return payload, assets


def build_time_domain_section(repo_root: Any = None, *, seed: int = 2407,
                              live: bool = False,
                              ra_deg: float = 266.4, dec_deg: float = -29.0,
                              mast_radius_arcmin: float = 28.0) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Build the homepage time-domain section.

    Default (offline, deterministic): the seeded simulated sequence —
    this is what the Pages workflow publishes. With ``live=True`` the
    pipeline first searches MAST for repeated observations of the field
    (metadata); pixel sequences require an explicit FITS download via
    ``read_fits_sequence`` and are never fetched silently by the site
    build, so a live metadata-only result is reported honestly with the
    simulated sequence used for the pixel stages.
    """
    frames, truth = generate_simulated_sequence(seed=seed)
    source = "simulated"
    mast_block = None
    if live:
        mast_block = query_mast_sequence(ra_deg=ra_deg, dec_deg=dec_deg,
                                         radius_arcmin=mast_radius_arcmin)
        if mast_block.get("available"):
            source = "live_metadata_only"
    payload, assets = run_time_domain_pipeline(frames, source=source, truth=truth)
    if mast_block is not None:
        payload["mast_sequence_search"] = mast_block
    return payload, assets
