"""Pixel-level analysis of real Roman telescope fields.

This module runs a transparent, deterministic image stage over actual
Roman Wide Field Instrument fields (the official NASA/STScI Roman
first-image fields bundled in ``assets/roman-fields/``): robust background
estimation (median/MAD), a
5-sigma-equivalent detection threshold on 3x3-smoothed luminance, peak and
brightest-region localisation, per-channel statistics, and SHA-256 file
provenance. It also renders annotated copies of each image with the peak
and brightest regions marked, so the measurements can be visually verified
against the pixels they came from.

These are diagnostic measurements on published press-release images
(already stretched/compressed for public release), not calibrated science
photometry. The synthetic detector-plane entry is explicitly labelled as a
fixture: it is the 32x32 detector-1 plane the pipeline actually screened.
"""
from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

import numpy as np

IMAGE_ANALYSIS_VERSION = "oar-image-analysis-v1"

# Public-archive telescope images bundled with the site, with provenance.
TELESCOPE_IMAGES = (
    {
        "image_id": "carina-nebula-complex",
        "file_name": "carina-nebula-complex-roman.jpg",
        "title": "Carina Nebula Complex — Roman Galactic Plane preview field",
        "telescope": "Nancy Grace Roman Space Telescope",
        "instrument": "Wide Field Instrument (WFI)",
        "credit": "NASA, STScI, Caltech/IPAC",
        "source_url": "https://science.nasa.gov/asset/roman/carina-nebula-complex/",
    },
    {
        "image_id": "large-magellanic-cloud-core",
        "file_name": "large-magellanic-cloud-core-roman.jpg",
        "title": "Large Magellanic Cloud core — Roman calibration field",
        "telescope": "Nancy Grace Roman Space Telescope",
        "instrument": "Wide Field Instrument (WFI)",
        "credit": "NASA, STScI, Caltech/IPAC",
        "source_url": "https://science.nasa.gov/missions/roman-space-telescope/nasas-roman-captures-oddball-stars-blinking-in-large-magellanic-cloud/",
    },
    {
        "image_id": "fornax-a-galaxy",
        "file_name": "fornax-a-galaxy-roman.jpg",
        "title": "Fornax A galaxy pair (NGC 1316/1317) — Roman deep field",
        "telescope": "Nancy Grace Roman Space Telescope",
        "instrument": "Wide Field Instrument (WFI)",
        "credit": "NASA, STScI, Caltech/IPAC",
        "source_url": "https://science.nasa.gov/asset/roman/fornax-a/",
    },
    {
        "image_id": "abell-3128-cluster",
        "file_name": "abell-3128-cluster-roman.jpg",
        "title": "Abell 3128 galaxy cluster — Roman deep field",
        "telescope": "Nancy Grace Roman Space Telescope",
        "instrument": "Wide Field Instrument (WFI)",
        "credit": "NASA, STScI, Caltech/IPAC",
        "source_url": "https://science.nasa.gov/asset/roman/abell-3128/",
    },
    {
        "image_id": "milky-way-core",
        "file_name": "milky-way-core-roman.jpg",
        "title": "Milky Way core — Roman Galactic Bulge survey preview",
        "telescope": "Nancy Grace Roman Space Telescope",
        "instrument": "Wide Field Instrument (WFI)",
        "credit": "NASA, STScI, Caltech/IPAC",
        "source_url": "https://science.nasa.gov/asset/roman/galactic-center/",
    },
    {
        "image_id": "orion-nebula",
        "file_name": "orion-nebula-roman.jpg",
        "title": "Orion Nebula (M42) — Roman nearby star-forming field",
        "telescope": "Nancy Grace Roman Space Telescope",
        "instrument": "Wide Field Instrument (WFI)",
        "credit": "NASA, STScI, Caltech/IPAC",
        "source_url": "https://science.nasa.gov/asset/roman/orion-nebula/",
    },
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _smooth3x3(luminance: np.ndarray) -> np.ndarray:
    """3x3 boxcar smoothing via an integral image (edge-clamped)."""
    padded = np.pad(luminance, 1, mode="edge")
    integral = padded.cumsum(axis=0).cumsum(axis=1)
    integral = np.pad(integral, ((1, 0), (1, 0)), mode="constant")
    h, w = luminance.shape
    window_sum = (
        integral[3:3 + h, 3:3 + w] - integral[0:h, 3:3 + w]
        - integral[3:3 + h, 0:w] + integral[0:h, 0:w]
    )
    return window_sum / 9.0


def _brightest_regions(smoothed: np.ndarray, *, grid: int = 8, top: int = 3) -> list[dict[str, Any]]:
    h, w = smoothed.shape
    cells: list[tuple[float, int, int]] = []
    for row in range(grid):
        for col in range(grid):
            block = smoothed[row * h // grid:(row + 1) * h // grid,
                             col * w // grid:(col + 1) * w // grid]
            cells.append((float(block.mean()), col, row))
    cells.sort(reverse=True)
    regions = []
    for rank, (mean_dn, col, row) in enumerate(cells[:top], start=1):
        x0, x1 = col * w // grid, (col + 1) * w // grid
        y0, y1 = row * h // grid, (row + 1) * h // grid
        regions.append({
            "rank": rank,
            "col": col, "row": row,
            "x_px": int((x0 + x1) // 2), "y_px": int((y0 + y1) // 2),
            "width_px": int(x1 - x0), "height_px": int(y1 - y0),
            "mean_smoothed_dn": round(mean_dn, 3),
            "x_fraction": round(((x0 + x1) / 2) / w, 4),
            "y_fraction": round(((y0 + y1) / 2) / h, 4),
        })
    return regions


def _channel_dominance(means: dict[str, float]) -> str:
    ordered = sorted(means.items(), key=lambda kv: kv[1], reverse=True)
    top_name, top_value = ordered[0]
    if top_value <= 0 or ordered[1][1] >= 0.95 * top_value:
        return "mixed (no dominant channel)"
    return {"r": "red-dominant", "g": "green-dominant", "b": "blue-dominant"}[top_name]


def _metrics(pairs: list[tuple[str, str]]) -> list[dict[str, str]]:
    return [{"label": label, "value": value} for label, value in pairs]


def _annotate(image: Any, peak_xy: tuple[int, int], regions: list[dict[str, Any]]) -> Any:
    """Return a copy with the peak (red) and brightest regions (cyan) marked."""
    from PIL import ImageDraw

    annotated = image.copy()
    draw = ImageDraw.Draw(annotated)
    w, h = annotated.size
    line = max(2, round(min(w, h) / 300))
    radius = max(10, round(min(w, h) / 45))
    px, py = peak_xy
    draw.ellipse([px - radius, py - radius, px + radius, py + radius],
                 outline=(255, 64, 64), width=line * 2)
    draw.line([px - radius, py, px + radius, py], fill=(255, 64, 64), width=line)
    draw.line([px, py - radius, px, py + radius], fill=(255, 64, 64), width=line)
    for region in regions:
        x0 = region["x_px"] - region["width_px"] // 2
        y0 = region["y_px"] - region["height_px"] // 2
        draw.rectangle([x0, y0, x0 + region["width_px"], y0 + region["height_px"]],
                       outline=(64, 224, 255), width=line)
    return annotated


def analyze_telescope_image_file(path: Path, *, image_id: str, title: str,
                                 telescope: str, instrument: str, credit: str,
                                 source_url: str) -> tuple[dict[str, Any], bytes]:
    """Analyse one real telescope image file; return (entry, annotated JPEG bytes).

    Raises ImportError with an install hint if Pillow is unavailable.
    """
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - exercised via message only
        raise ImportError(
            "Pillow is required for telescope image analysis; "
            "install it with: python -m pip install 'Pillow>=10'"
        ) from exc

    raw = Path(path).read_bytes()
    image = Image.open(io.BytesIO(raw)).convert("RGB")
    array = np.asarray(image).astype(np.float64)
    luminance = 0.2126 * array[:, :, 0] + 0.7152 * array[:, :, 1] + 0.0722 * array[:, :, 2]
    smoothed = _smooth3x3(luminance)
    median = float(np.median(luminance))
    mad_sigma = float(np.median(np.abs(luminance - median)) * 1.4826)
    threshold = median + 5.0 * mad_sigma
    bright = smoothed > threshold
    peak_y, peak_x = np.unravel_index(int(np.argmax(smoothed)), smoothed.shape)
    ys, xs = np.where(bright)
    centroid_x = float(xs.mean()) if xs.size else 0.0
    centroid_y = float(ys.mean()) if ys.size else 0.0
    regions = _brightest_regions(smoothed)
    channel_means = {
        "r": round(float(array[:, :, 0].mean()), 3),
        "g": round(float(array[:, :, 1].mean()), 3),
        "b": round(float(array[:, :, 2].mean()), 3),
    }
    width, height = image.size
    peak_snr = float((smoothed[peak_y, peak_x] - median) / mad_sigma) if mad_sigma > 0 else 0.0

    annotated = _annotate(image, (int(peak_x), int(peak_y)), regions)
    buffer = io.BytesIO()
    annotated.save(buffer, format="JPEG", quality=88)
    annotated_bytes = buffer.getvalue()

    entry: dict[str, Any] = {
        "image_id": image_id,
        "kind": "real_telescope_image",
        "data_origin": "public_archive_image",
        "title": title,
        "telescope": telescope,
        "instrument": instrument,
        "credit": credit,
        "source_url": source_url,
        "image_url": f"assets/roman-fields/{Path(path).name}",
        "annotated_url": f"assets/analysis/{image_id}-annotated.jpg",
        "file_sha256": _sha256(raw),
        "format": image.format or Path(path).suffix.lstrip(".").upper(),
        "width_px": int(width),
        "height_px": int(height),
        "background_median_dn": round(median, 3),
        "background_mad_sigma_dn": round(mad_sigma, 3),
        "detection_threshold_dn": round(threshold, 3),
        "bright_pixel_fraction": round(float(bright.mean()), 6),
        "peak_smoothed_dn": round(float(smoothed[peak_y, peak_x]), 3),
        "peak_position_px": {"x": int(peak_x), "y": int(peak_y)},
        "peak_local_snr": round(peak_snr, 3),
        "bright_centroid_px": {"x": round(centroid_x, 1), "y": round(centroid_y, 1)},
        "channel_means_dn": channel_means,
        "channel_dominance": _channel_dominance(channel_means),
        "saturated_pixel_fraction": round(float((array >= 250).any(axis=2).mean()), 6),
        "brightest_regions": regions,
        "method": ("Rec.601 luminance, 3x3 boxcar smoothing, robust median/MAD "
                   "background, threshold = median + 5 x MAD-sigma; brightest "
                   "regions are the top cells of an 8x8 grid on the smoothed image."),
        "limitations": ("Diagnostic measurement on a published, stretched and "
                        "compressed press image; not calibrated science photometry."),
    }
    entry["metrics"] = _metrics([
        ("Image size", f"{width} x {height} px"),
        ("File SHA-256", entry["file_sha256"][:16] + "…"),
        ("Background median", f"{median:.2f} DN"),
        ("Background scatter (MAD sigma)", f"{mad_sigma:.2f} DN"),
        ("Detection threshold (median + 5 sigma)", f"{threshold:.2f} DN"),
        ("Pixels above threshold", f"{bright.mean() * 100:.2f}%"),
        ("Peak (smoothed)", f"{smoothed[peak_y, peak_x]:.1f} DN at ({int(peak_x)}, {int(peak_y)})"),
        ("Peak local SNR vs background", f"{peak_snr:.1f}"),
        ("Bright-pixel centroid", f"({centroid_x:.0f}, {centroid_y:.0f}) px"),
        ("Mean RGB", f"{channel_means['r']:.1f} / {channel_means['g']:.1f} / {channel_means['b']:.1f} DN"),
        ("Channel balance", entry["channel_dominance"]),
        ("Saturated pixels (>=250 DN)", f"{entry['saturated_pixel_fraction'] * 100:.2f}%"),
        ("Brightest region", f"grid cell ({regions[0]['col']}, {regions[0]['row']}), "
                             f"mean {regions[0]['mean_smoothed_dn']:.1f} DN"),
    ])
    return entry, annotated_bytes


def analyze_synthetic_detector_plane(data_plane: np.ndarray, var_plane: np.ndarray,
                                     *, seed: int) -> tuple[dict[str, Any], bytes]:
    """Analyse the synthetic detector-1 plane the pipeline screened.

    Returns (entry, annotated PNG bytes) with the candidate pixel marked.
    """
    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:  # pragma: no cover - exercised via message only
        raise ImportError(
            "Pillow is required for detector-plane rendering; "
            "install it with: python -m pip install 'Pillow>=10'"
        ) from exc

    plane = np.asarray(data_plane, dtype=np.float64)
    var = np.asarray(var_plane, dtype=np.float64)
    local = plane[15:18, 15:18]
    local_var = var[15:18, 15:18]
    snr = float((local.max() - 100.0) / np.sqrt(float(local_var.max())))
    peak_y, peak_x = np.unravel_index(int(np.argmax(plane)), plane.shape)
    median = float(np.median(plane))
    mad_sigma = float(np.median(np.abs(plane - median)) * 1.4826)

    lo, hi = float(plane.min()), float(plane.max())
    scaled = ((plane - lo) / (hi - lo) * 255.0) if hi > lo else np.zeros_like(plane)
    base = Image.fromarray(scaled.astype(np.uint8), mode="L").convert("RGB")
    scale = 16
    enlarged = base.resize((plane.shape[1] * scale, plane.shape[0] * scale),
                           resample=Image.NEAREST)
    draw = ImageDraw.Draw(enlarged)
    cx, cy = 16 * scale, 16 * scale
    draw.rectangle([cx, cy, cx + scale - 1, cy + scale - 1],
                   outline=(255, 64, 64), width=3)
    buffer = io.BytesIO()
    enlarged.save(buffer, format="PNG")
    annotated_bytes = buffer.getvalue()

    entry: dict[str, Any] = {
        "image_id": "synthetic-detector-1",
        "kind": "synthetic_detector_plane",
        "data_origin": "synthetic_fixture",
        "title": "Synthetic detector-1 plane screened by the pipeline",
        "telescope": "Roman WFI (synthetic fixture model)",
        "instrument": "WFI imaging, detector 1 (fixture seed %d)" % seed,
        "credit": "OAR deterministic synthetic fixture (not flight data)",
        "source_url": "",
        "image_url": "assets/analysis/synthetic-detector-1-annotated.png",
        "annotated_url": "assets/analysis/synthetic-detector-1-annotated.png",
        "file_sha256": _sha256(annotated_bytes),
        "format": "PNG (rendered from 32x32 fixture plane)",
        "width_px": int(plane.shape[1]),
        "height_px": int(plane.shape[0]),
        "background_median_dn": round(median, 3),
        "background_mad_sigma_dn": round(mad_sigma, 3),
        "peak_position_px": {"x": int(peak_x), "y": int(peak_y)},
        "candidate_pixel_px": {"x": 16, "y": 16},
        "candidate_snr_local": round(snr, 3),
        "method": ("Same 3x3 candidate window and SNR proxy as the pipeline's "
                   "deterministic triage ((max - 100) / sqrt(max variance)); "
                   "red box marks the screened candidate pixel (16, 16)."),
        "limitations": ("Synthetic fixture plane (seed %d), not a real Roman "
                        "detector readout." % seed),
    }
    entry["metrics"] = _metrics([
        ("Plane size", f"{plane.shape[1]} x {plane.shape[0]} px (fixture)"),
        ("Background median", f"{median:.2f} DN"),
        ("Background scatter (MAD sigma)", f"{mad_sigma:.2f} DN"),
        ("Candidate pixel", f"(16, 16) = {plane[16, 16]:.1f} DN (red box)"),
        ("Pipeline local SNR", f"{snr:.2f}"),
        ("Plane maximum", f"{hi:.1f} DN at ({int(peak_x)}, {int(peak_y)})"),
    ])
    return entry, annotated_bytes


def build_telescope_image_analysis(assets_dir: Path, *, seed: int = 2407) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
    """Analyse every bundled telescope image plus the synthetic detector plane.

    Returns (entries, asset_bytes) where asset_bytes maps site-relative
    paths (the annotated images) to file content for ``write_site``.
    Missing source images are skipped (the site still builds without them).
    """
    from .synthetic import generate_synthetic_observation

    entries: list[dict[str, Any]] = []
    asset_bytes: dict[str, bytes] = {}
    for spec in TELESCOPE_IMAGES:
        path = Path(assets_dir) / spec["file_name"]
        if not path.is_file():
            continue
        entry, annotated = analyze_telescope_image_file(
            path,
            image_id=spec["image_id"], title=spec["title"],
            telescope=spec["telescope"], instrument=spec["instrument"],
            credit=spec["credit"], source_url=spec["source_url"],
        )
        entries.append(entry)
        asset_bytes[entry["annotated_url"]] = annotated

    obs = generate_synthetic_observation(seed=seed)
    det_entry, det_png = analyze_synthetic_detector_plane(
        obs.data[0], obs.var[0], seed=seed)
    entries.append(det_entry)
    asset_bytes[det_entry["annotated_url"]] = det_png
    return entries, asset_bytes
