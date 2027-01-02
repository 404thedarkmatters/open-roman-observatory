"""Automatic daily report generated from the real status payload.

Rendered at site-build time (``oar.build_site``) from the same payload
that feeds ``status.json`` and the homepage Report 05 dashboard, so the
daily report can never drift from the analysed numbers. Every figure
below is read from ``payload["time_domain"]``; nothing is invented,
randomised or hard-coded, and the data source is labelled exactly as
the payload labels it (``simulated`` by default, ``live_metadata_only``
only for an explicit MAST metadata search).

The report is a standalone English page at
``reports/daily_report_<YYYY-MM-DD>.html`` (date taken from the payload
``generated_at`` timestamp, UTC), with relative links back to the
homepage (``../``) and to the already-published time-domain assets.
"""
from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path
from typing import Any

# Site-relative path of the daily report inside the Pages artifact.
DAILY_REPORT_DIR = "reports"


def daily_report_relpath(generated_at: str) -> str:
    """Return ``reports/daily_report_YYYY-MM-DD.html`` for a payload timestamp.

    Falls back to ``reports/daily_report.html`` when the timestamp cannot
    be parsed, so a build never fails because of the report date.
    """
    try:
        stamp = datetime.fromisoformat(str(generated_at).replace("Z", "+00:00"))
        return f"{DAILY_REPORT_DIR}/daily_report_{stamp:%Y-%m-%d}.html"
    except (ValueError, TypeError):
        return f"{DAILY_REPORT_DIR}/daily_report.html"


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _num(value: Any, digits: int = 3) -> str:
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _pair(pair: Any, digits: int = 3) -> str:
    """Format a [row, col] pair as ``row, col`` (payload axis order)."""
    if isinstance(pair, (list, tuple)) and len(pair) == 2:
        return f"{_num(pair[0], digits)}, {_num(pair[1], digits)}"
    return "—"


_CLASS_LABEL = {
    "fixed_brightening": "Fixed brightening",
    "linear_mover": "Linear mover",
    "accelerating_mover": "Accelerating mover",
    "artifact": "Artifact (vetoed tracklet)",
}


def render_daily_report(payload: dict[str, Any]) -> str:
    """Render the daily-report HTML from a status payload.

    Uses only ``payload["time_domain"]`` and ``payload["report_flags"]``.
    Missing sections degrade to honest placeholders — never to invented
    values — and the source is labelled verbatim from the payload.
    """
    td = payload.get("time_domain") or {}
    flags = payload.get("report_flags") or {}
    generated_at = str(payload.get("generated_at") or "unknown")
    source = str(td.get("source") or "unavailable")
    simulated = source != "live_metadata_only"
    dash = td.get("dashboard") or {}
    epochs = dash.get("epochs") or {}
    params = dash.get("parameters") or {}
    counts = td.get("counts") or {}
    noise = (td.get("stages") or {}).get("noise_filter") or {}
    sequence = td.get("sequence") or {}
    flag = td.get("report_flag") or flags.get("time_domain") or {}
    candidates = td.get("candidates") or []
    real = [c for c in candidates if c.get("classification") != "artifact"]
    vetoed = [c for c in candidates if c.get("classification") == "artifact"]

    source_note = (
        "Seeded simulated sequence (deterministic, seed from the payload) — "
        "method validation against planted truth, never a discovery claim."
        if simulated
        else "Real STScI/MAST metadata search (pixel stages still run on the "
        "seeded sequence unless real FITS pixels are explicitly downloaded)."
    )
    shape = sequence.get("shape_px")
    shape_text = f"{shape[0]} × {shape[1]} px" if isinstance(shape, list) and len(shape) == 2 else "—"

    rows: list[str] = []
    for cand in candidates:
        cid = _esc(cand.get("candidate_id") or "—")
        cls = str(cand.get("classification") or "—")
        label = _CLASS_LABEL.get(cls, cls.replace("_", " ").title())
        pos = cand.get("first_position_px") or {}
        pos_text = f"row {_num(pos.get('row'))}, col {_num(pos.get('col'))}"
        vel = _pair(cand.get("velocity_arcsec_per_day"))
        acc = _pair(cand.get("acceleration_px_per_day2"), digits=2)
        rows.append(
            "<tr>"
            f"<td><strong>{cid}</strong></td>"
            f"<td>{_esc(label)}</td>"
            f"<td>{_esc(pos_text)}</td>"
            f"<td>{_num(cand.get('peak_snr'))}</td>"
            f"<td>{_esc(cand.get('n_detections') if cand.get('n_detections') is not None else '—')}</td>"
            f"<td>{_esc(vel)} ″/day</td>"
            f"<td>{_esc(acc)} px/day²</td>"
            f"<td>{_esc(cand.get('hypothesis') or '—')}</td>"
            "</tr>"
        )
    if not rows:
        rows.append('<tr><td colspan="8">No candidates in this payload.</td></tr>')

    def _img(src: Any, alt: str, caption: str) -> str:
        if not src:
            return ""
        return (
            f'<figure><img src="../{_esc(src)}" alt="{_esc(alt)}" loading="lazy">'
            f"<figcaption>{_esc(caption)}</figcaption></figure>"
        )

    figures: list[str] = []
    figures.append(_img(td.get("reference_image"), "Median reference coadd",
                        "Reference frame (median coadd of the aligned sequence)"))
    figures.append(_img(td.get("annotated_difference_image"),
                        "Annotated difference image at the richest epoch",
                        f"Difference image (annotated) — peak epoch frame "
                        f"{_esc(dash.get('peak_difference_frame_index', '—'))} · "
                        f"MJD {_esc(dash.get('peak_difference_epoch_mjd', '—'))}"))
    if td.get("difference_gif"):
        figures.append(
            f'<figure><img src="../{_esc(td["difference_gif"])}" '
            f'alt="Animated difference-imaging blink sequence" loading="lazy">'
            "<figcaption>Blink player — pixel subtraction, frame by frame</figcaption></figure>"
        )
    for cand in real:
        cid = cand.get("candidate_id") or "candidate"
        figures.append(_img(cand.get("trajectory_image"),
                            f"{cid} trajectory",
                            f"{cid} — trajectory in the difference sequence"))
        figures.append(_img(cand.get("light_curve_mjd_image"),
                            f"{cid} light curve versus MJD",
                            f"{cid} — light curve versus MJD"))

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Roman Watch — Daily time-domain report · {_esc(generated_at[:10])}</title>
<style>
:root{{color-scheme:dark;--bg:#0b0f19;--panel:#111827;--ink:#e2e8f0;--muted:#94a3b8;--accent:#38bdf8;--ok:#4ade80;--warn:#f59e0b}}
body{{font-family:-apple-system,'Segoe UI',Roboto,sans-serif;background:var(--bg);color:var(--ink);margin:0;padding:25px}}
main{{max-width:1100px;margin:0 auto}}
header{{border-bottom:2px solid #1e293b;padding-bottom:16px;margin-bottom:20px}}
h1{{color:var(--accent);font-size:24px;margin:0 0 6px}}
.meta{{color:var(--muted);font-size:13px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin:18px 0}}
.stat{{background:#1e293b;border-radius:8px;padding:14px;border-left:4px solid var(--accent)}}
.stat span{{display:block;color:var(--muted);font-size:11px;text-transform:uppercase}}
.stat strong{{font-size:20px}}
table{{width:100%;border-collapse:collapse;background:#0f172a;border-radius:8px;overflow:hidden;font-size:13px}}
th,td{{padding:10px;text-align:left;border-bottom:1px solid #1e293b;vertical-align:top}}
th{{background:#1e293b;color:var(--accent)}}
figure{{background:#0f172a;border:1px solid #1e293b;border-radius:8px;padding:12px;margin:0}}
figure img{{max-width:100%;border-radius:6px}}
figcaption{{color:var(--muted);font-size:12px;margin-top:8px}}
.imgs{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px;margin:18px 0}}
.flag{{display:inline-block;padding:4px 10px;border-radius:6px;font-weight:700;background:rgba(245,158,11,.15);color:var(--warn)}}
a{{color:var(--accent)}}
footer{{color:#64748b;font-size:11px;border-top:1px solid #1e293b;padding-top:12px;margin-top:24px}}
</style></head><body><main>
<header>
<h1>Roman Watch — Daily time-domain report</h1>
<p class="meta">Generated automatically at build time from <a href="../status.json">status.json</a> · {_esc(generated_at)} UTC · <a href="../">← Back to Roman Watch</a></p>
<p><span class="flag">{_esc(flag.get('label') or 'flag unavailable')}</span> {_esc(flag.get('meaning') or '')}</p>
</header>
<section>
<h2>Explored sequence</h2>
<div class="grid">
<div class="stat"><span>Target</span><strong>{_esc(dash.get('target_name') or '—')}</strong></div>
<div class="stat"><span>Data source</span><strong>{_esc(source)}</strong></div>
<div class="stat"><span>Frames</span><strong>{_esc(epochs.get('n_frames', sequence.get('n_frames', '—')))}</strong></div>
<div class="stat"><span>Epoch span (MJD)</span><strong>{_esc(epochs.get('first_mjd', '—'))} → {_esc(epochs.get('last_mjd', '—'))}</strong></div>
<div class="stat"><span>Cadence (days)</span><strong>{_esc(epochs.get('cadence_days', '—'))}</strong></div>
<div class="stat"><span>Frame size</span><strong>{_esc(shape_text)}</strong></div>
<div class="stat"><span>Pixel scale (″/px)</span><strong>{_esc(sequence.get('pixel_scale_arcsec', '—'))}</strong></div>
<div class="stat"><span>Detection threshold</span><strong>{_esc(params.get('detection_threshold_sigma', '—'))}σ</strong></div>
</div>
<p>{_esc(source_note)}</p>
<p><strong>Alignment:</strong> {_esc(params.get('alignment') or '—')}<br>
<strong>Subtraction:</strong> {_esc(params.get('subtraction') or '—')}<br>
<strong>Noise filter:</strong> {_esc(params.get('noise_filter') or '—')}</p>
</section>
<section>
<h2>Detection accounting</h2>
<div class="grid">
<div class="stat"><span>Raw detections</span><strong>{_esc(counts.get('raw_detections', '—'))}</strong></div>
<div class="stat"><span>Cosmic rays vetoed</span><strong>{_esc(noise.get('cosmic_rays_vetoed', '—'))}</strong></div>
<div class="stat"><span>Hot pixels vetoed</span><strong>{_esc(noise.get('hot_pixels_vetoed', '—'))}</strong></div>
<div class="stat"><span>Repeated residuals vetoed</span><strong>{_esc(noise.get('repeated_residuals_vetoed', '—'))}</strong></div>
<div class="stat"><span>Kept detections</span><strong>{_esc(counts.get('kept_detections', noise.get('kept_detections', '—')))}</strong></div>
<div class="stat"><span>Tracklets</span><strong>{_esc(counts.get('tracklets', '—'))}</strong></div>
<div class="stat"><span>Candidates (non-artifact)</span><strong>{_esc(len(real))}</strong></div>
<div class="stat"><span>Artifact tracklets</span><strong>{_esc(len(vetoed))}</strong></div>
</div>
</section>
<section>
<h2>Candidates — detailed per-object analysis</h2>
<p>Positions are image pixels (row, column) in the difference sequence; velocities are arcsec/day in (row, column) axes. No sky coordinates are claimed for a simulated sequence.</p>
<table><thead><tr><th>ID</th><th>Classification</th><th>First position</th><th>Peak SNR</th><th>Detections</th><th>Velocity (″/day)</th><th>Acceleration (px/day²)</th><th>Hypothesis</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
</section>
<section>
<h2>Images</h2>
<div class="imgs">{''.join(figures) if figures else '<p>No images in this payload.</p>'}</div>
</section>
<section>
<h2>Limitations</h2>
<p>{_esc(td.get('limitations') or '—')}</p>
<p>Instrument: {_esc(td.get('instrument') or 'oar-time-domain')} {_esc(td.get('instrument_version') or '')} · Report flags: {_esc((flags.get('roman_scan') or {}).get('level', '—'))} roman, {_esc((flags.get('telescope_analysis') or {}).get('level', '—'))} telescope, {_esc((flags.get('solar_system_scans') or {}).get('level', '—'))} solar, {_esc((flags.get('time_domain') or {}).get('level', '—'))} time-domain.</p>
</section>
<footer>Roman Watch · Open Roman Observatory — automatic daily report from the build payload. Simulated candidates are never upgraded to a discovery.</footer>
</main></body></html>
"""


def daily_report_asset(payload: dict[str, Any]) -> tuple[str, bytes]:
    """Return ``(site_relative_path, utf8_bytes)`` for the daily report."""
    relpath = daily_report_relpath(str(payload.get("generated_at") or ""))
    return relpath, render_daily_report(payload).encode("utf-8")


__all__ = [
    "DAILY_REPORT_DIR",
    "daily_report_asset",
    "daily_report_relpath",
    "render_daily_report",
]
