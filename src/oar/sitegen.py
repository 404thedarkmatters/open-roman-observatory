"""Static site generation for the OAR-24/7 Pages deployment.

Moved out of the GitHub Actions workflow (where it was inline shell/Python)
so homepage/docs rendering is importable and unit-tested: expected routes,
JSON handling, fallback behaviour, HTML escaping, and synthetic labelling.

The generated site is a static snapshot of the Roman pipeline payload:
the deterministic synthetic fixture by default, or - only when the build
explicitly requests ``--source-mode live`` - one real STScI/MAST
observation loaded by ``oar.mast_loader``. The homepage banner is
payload-driven and labels each mode honestly.
"""
from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path
from typing import Any

from . import __version__
from .daily_report import daily_report_asset


def render_docs_page(readme_text: str) -> str:
    """Render README Markdown to a standalone HTML document.

    Raises RuntimeError with an install hint if the ``markdown`` package is
    unavailable (it is a Pages-build dependency, not a runtime dependency).
    """
    try:
        import markdown
    except ImportError as exc:  # pragma: no cover - exercised via message only
        raise RuntimeError(
            "The 'markdown' package is required to render docs; "
            "install it with: python -m pip install 'Markdown>=3.7'"
        ) from exc
    body = markdown.markdown(
        readme_text, extensions=["fenced_code", "tables", "toc"]
    )
    return (
        "<!doctype html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>Roman Watch documentation</title><style>\n"
        + _DOCS_CSS
        + "\n</style></head><body>"
        + '<header><a href="../">\u2190 Roman Watch status interface</a></header>'
        + "<main>"
        + body
        + "</main></body></html>"
    )


def build_manifest(
    *,
    source_commit: str = "unknown",
    generated_at: str = "unknown",
    status_payload: dict[str, Any] | None = None,
    files: dict[str, bytes] | None = None,
) -> dict[str, Any]:
    """Machine-readable build provenance for the published Pages artifact."""
    fixture = (status_payload or {}).get("fixture") or {}
    event = (status_payload or {}).get("event") or {}
    provenance = event.get("fixture_provenance") or {}
    checksums = {
        name: hashlib.sha256(content).hexdigest()
        for name, content in sorted((files or {}).items())
    }
    return {
        "generator": "oar.sitegen",
        "package_version": __version__,
        "source_commit": source_commit,
        "generated_at": generated_at,
        "source_mode": (status_payload or {}).get("source_mode")
        or event.get("source_mode")
        or "unknown",
        "fixture": {
            "generator_version": fixture.get("generator_version")
            or provenance.get("generator_version"),
            "seed": fixture.get("seed", provenance.get("seed")),
            "fixture_sha256": fixture.get("fixture_sha256")
            or provenance.get("fixture_sha256"),
        },
        "schema_version": event.get("schema_version"),
        "files": checksums,
    }


def write_site(
    output_dir: Path,
    *,
    status_payload: dict[str, Any],
    readme_text: str,
    assets: dict[str, bytes] | None = None,
    source_commit: str = "unknown",
    generated_at: str = "unknown",
) -> dict[str, Any]:
    """Write ``index.html``, ``docs/index.html``, ``status.json`` and
    ``manifest.json`` (plus any ``assets``) under ``output_dir``.

    Returns the build manifest. ``assets`` maps site-relative paths such as
    ``assets/astronomy/pillars-of-creation-nasa.jpg`` to file bytes.
    """
    site = Path(output_dir)
    (site / "docs").mkdir(parents=True, exist_ok=True)
    written: dict[str, bytes] = {}

    def _write(relative: str, content: bytes) -> None:
        target = site / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        written[relative] = content

    for relative, content in (assets or {}).items():
        _write(relative, content)
    _write("status.json", (json.dumps(status_payload, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    # Automatic daily report rendered from this exact payload (real
    # numbers only, source labelled as supplied) at reports/daily_report_<date>.html.
    daily_relpath, daily_bytes = daily_report_asset(status_payload)
    _write(daily_relpath, daily_bytes)
    _write("docs/index.html", render_docs_page(readme_text).encode("utf-8"))
    _write("index.html", render_homepage().encode("utf-8"))
    manifest = build_manifest(
        source_commit=source_commit,
        generated_at=generated_at,
        status_payload=status_payload,
        files=written,
    )
    _write("manifest.json", (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    return manifest


def render_homepage() -> str:
    """Return the static homepage HTML (status data is fetched at runtime)."""
    return HOMEPAGE_HTML


_DOCS_CSS = """
:root{color-scheme:dark;--bg:#101522;--panel:#171f30;--ink:#e9efff;--muted:#aab6cc;--accent:#83b5ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.65 system-ui,sans-serif}
header,main{max-width:920px;margin:auto;padding:1.25rem}header{border-bottom:1px solid #34405a}a{color:var(--accent)}
main{background:var(--panel);margin-top:2rem;border-radius:16px;padding:clamp(1.2rem,4vw,3rem)}
pre{overflow:auto;background:#0b1020;padding:1rem;border-radius:8px}code{font-family:ui-monospace,monospace}
h1,h2,h3{line-height:1.25}blockquote{border-left:3px solid var(--accent);padding-left:1rem;color:var(--muted)}
""".strip()

HOMEPAGE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="Roman Watch — the open Roman Observatory: NASA Roman mission status, our own scan missions, and detailed image reports comparing real photos with study charts. Scan data synthetic by default; not live Roman telemetry.">
<title>Roman Watch · Open Roman Observatory — Missions &amp; Image Reports</title><style>
:root{color-scheme:dark;--bg:#070c18;--panel:#121b2e;--panel2:#0d1526;--ink:#eef3ff;--muted:#a8b6d1;--accent:#7db2ff;--ok:#6fe3ae;--warn:#f4c978;--bad:#ff9b9b;--line:#2c3c5c;--hero:#16294d}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:radial-gradient(1200px 600px at 50% -10%,#1c3464,var(--bg) 60%);color:var(--ink);font:16px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif;min-height:100vh}
main{max-width:1160px;margin:0 auto;padding:clamp(1.1rem,4vw,3rem) 1.25rem 3rem}
a{color:var(--accent)}p{color:var(--muted)}h1,h2,h3{line-height:1.2}
.eyebrow{color:var(--ok);font-weight:800;letter-spacing:.14em;text-transform:uppercase;font-size:.75rem}
.topbar{display:flex;justify-content:space-between;align-items:center;gap:1rem;flex-wrap:wrap}
.brand{font-weight:900;font-size:1.15rem;letter-spacing:.04em}.brand span{color:var(--accent)}
nav{display:flex;gap:.6rem;flex-wrap:wrap}nav a{color:var(--accent);text-decoration:none;border:1px solid #3a4f78;border-radius:999px;padding:.5rem 1rem;font-size:.9rem}
nav a:hover{border-color:var(--accent)}
.notice{border:1px solid #8a6a2a;border-left:5px solid var(--warn);border-radius:12px;color:#f9e7b8;background:#342a1733;padding:.85rem 1rem;font-size:.9rem;margin-top:1rem}
.notice strong{color:var(--warn)}
/* ---- Mission front page ---- */
.mission-hero{position:relative;overflow:hidden;border:1px solid #3d5a8f;border-radius:24px;margin-top:1.4rem;background:#050914;box-shadow:0 22px 60px #0007}
.mission-art{margin:0}.mission-art img{display:block;width:100%;height:clamp(300px,54vw,560px);object-fit:cover;object-position:center 38%}
.mission-shade{position:absolute;inset:0;background:linear-gradient(180deg,#05091455 0%,transparent 34%,#050914e8 88%);pointer-events:none}
.mission-copy{position:absolute;left:0;right:0;bottom:0;padding:clamp(1.1rem,3vw,2rem)}
.mission-copy h1{font-size:clamp(1.8rem,5vw,3.2rem);margin:.35rem 0 .4rem;text-shadow:0 2px 18px #000}
.mission-copy p{color:#dbe7ff;max-width:820px;margin:.25rem 0 0;text-shadow:0 1px 10px #000}
.mission-art figcaption{position:absolute;top:.7rem;right:.7rem;max-width:420px;color:#cfe0ff;background:#050914b8;border:1px solid #33497a;border-radius:10px;padding:.5rem .7rem;font-size:.72rem;line-height:1.45}
.mission-art figcaption a{color:var(--accent)}
.mission-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:.8rem;margin-top:1rem}
.sequence{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:.8rem;margin-top:1rem}
.sequence a{display:block;text-decoration:none;background:var(--panel2);border:1px solid var(--line);border-radius:14px;padding:1rem;color:var(--ink)}
.sequence a:hover{border-color:var(--accent)}
.sequence span{display:block;color:var(--ok);font-size:.72rem;font-weight:800;letter-spacing:.1em;text-transform:uppercase}
.sequence strong{display:block;margin:.3rem 0 .2rem;font-size:1.02rem}
.sequence small{display:block;color:var(--muted);line-height:1.45}
.milestones{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:.8rem;margin-top:1rem}
.milestone{background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:.9rem}
.milestone span{display:block;color:var(--accent);font-size:.75rem;font-weight:800;letter-spacing:.08em;text-transform:uppercase}
.milestone strong{display:block;margin:.3rem 0 .2rem}
.milestone p{margin:0;font-size:.88rem}
.report-kicker{display:inline-flex;align-items:center;gap:.55rem;border:1px solid #3d5a8f;border-radius:999px;padding:.3rem .8rem;color:var(--accent);font-size:.78rem;font-weight:800;letter-spacing:.08em;text-transform:uppercase;margin-bottom:.5rem}
.report-kicker::before{content:'';width:.55rem;height:.55rem;border-radius:50%;background:var(--accent);box-shadow:0 0 10px var(--accent)}
.zone-detail{border-left:3px solid var(--accent);background:var(--panel2);border-radius:0 12px 12px 0;padding:.85rem 1rem;margin-top:1rem}
.zone-detail p{margin:.2rem 0;color:var(--ink)}
/* ---- Tab navigation (Project · Our Missions · Image Reports) ---- */
.brand-name{font-size:1.35rem}.brand-name em{font-style:normal;color:var(--accent)}
.brand-sub{display:block;font-size:.68rem;font-weight:700;letter-spacing:.14em;text-transform:uppercase;color:var(--muted)}
.tabs{display:flex;gap:.5rem;flex-wrap:wrap;margin-top:1.1rem;border-bottom:2px solid var(--line);padding-bottom:.7rem}
.tab-btn{appearance:none;background:var(--panel2);color:var(--muted);border:1px solid var(--line);border-radius:999px;padding:.6rem 1.15rem;font:inherit;font-weight:800;font-size:.92rem;cursor:pointer}
.tab-btn:hover{color:var(--ink);border-color:var(--accent)}
.tab-btn[aria-selected="true"]{background:var(--hero);color:var(--ink);border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
.tab-btn:focus-visible,.subtab-btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.tab-panel[hidden]{display:none}
.subtabs{display:flex;gap:.45rem;flex-wrap:wrap;margin-top:1rem}
.subtab-btn{appearance:none;background:transparent;color:var(--muted);border:1px solid var(--line);border-radius:999px;padding:.4rem .95rem;font:inherit;font-weight:700;font-size:.85rem;cursor:pointer}
.subtab-btn:hover{color:var(--ink);border-color:var(--accent)}
.subtab-btn[aria-selected="true"]{background:#12352866;color:var(--ok);border-color:#3b8e70}
.subpanel[hidden]{display:none}
.compare-pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:1rem;margin-top:1rem}
.compare-pair figure{margin:0}
.compare-pair img{display:block;width:100%;height:320px;object-fit:contain;background:#070b14;border:1px solid var(--line);border-radius:12px}
.compare-pair figcaption{color:var(--muted);font-size:.78rem;margin-top:.45rem;line-height:1.45}
.compare-pair figcaption strong{color:var(--ink)}
.study-chart{margin-top:1rem;background:#0a1222;border:1px solid var(--line);border-radius:14px;padding:1rem 1.1rem}
.study-chart h3{margin:.1rem 0 .2rem;font-size:1rem}
.study-chart p{margin:.2rem 0;font-size:.88rem}
.chart-row{display:grid;grid-template-columns:150px 1fr 92px;gap:.7rem;align-items:center;margin-top:.55rem;font-size:.82rem}
.chart-row .clabel{color:var(--muted);overflow-wrap:anywhere}
.chart-row .cvalue{font-family:ui-monospace,monospace;color:var(--accent);text-align:right;overflow-wrap:anywhere}
.chart-track{height:.7rem;border-radius:999px;background:#22314f;overflow:hidden}
.chart-fill{display:block;height:100%;background:linear-gradient(90deg,var(--accent),var(--ok));width:0%}
.chart-fill.warm{background:linear-gradient(90deg,var(--warn),var(--bad))}
.chart-note{font-size:.78rem;color:var(--muted);margin-top:.6rem}
.detail-text{color:var(--ink);opacity:.92}
.mission-split{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:1rem;margin-top:1rem}
.mission-box{background:var(--panel2);border:1px solid var(--line);border-radius:14px;padding:1rem 1.1rem}
.mission-box h3{margin:.2rem 0 .4rem}
.mission-box p{margin:.3rem 0;font-size:.92rem}
.arch-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:.8rem;margin-top:1rem}
.arch{background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:.9rem}
.arch span{display:block;color:var(--accent);font-size:.72rem;font-weight:800;letter-spacing:.08em;text-transform:uppercase}
.arch strong{display:block;margin:.3rem 0 .2rem}
.arch p{margin:0;font-size:.88rem}
@media(max-width:560px){.chart-row{grid-template-columns:110px 1fr 76px}}
/* ---- Scan report hero ---- */
.report-hero{margin-top:1.4rem;border:1px solid #3d5a8f;border-radius:22px;background:linear-gradient(145deg,var(--hero),#0d1830 70%);box-shadow:0 22px 60px #0007;padding:clamp(1.2rem,3vw,2rem)}
.hero-top{display:flex;justify-content:space-between;align-items:flex-start;gap:1rem;flex-wrap:wrap}
.report-hero h1{font-size:clamp(1.9rem,5vw,3.1rem);margin:.4rem 0 .2rem}
.hero-sub{max-width:720px;margin:.2rem 0 0}
.connection{display:inline-flex;align-items:center;gap:.5rem;border:1px solid #3b8e70;border-radius:999px;padding:.4rem .85rem;color:var(--ok);font-size:.85rem;font-weight:800;white-space:nowrap}
.connection::before{content:'';width:.55rem;height:.55rem;border-radius:50%;background:currentColor;box-shadow:0 0 12px currentColor}
.connection.offline{color:var(--bad);border-color:#9a5555}
.verdict{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:.8rem;margin-top:1.3rem}
.verdict-card{background:#0a1222cc;border:1px solid #33497a;border-radius:14px;padding:1rem;min-width:0}
.verdict-card span{display:block;color:var(--muted);font-size:.75rem;text-transform:uppercase;letter-spacing:.09em;font-weight:700}
.verdict-card strong{display:block;font-size:1.35rem;margin:.3rem 0 .15rem;overflow-wrap:anywhere}
.verdict-card small{display:block;color:var(--muted);font-size:.82rem;line-height:1.45}
.verdict-card.hero-verdict{border-color:#6b572b;background:#241b08cc}.verdict-card.hero-verdict strong{color:var(--warn)}
.report-text{margin-top:1.1rem;background:#0a1222aa;border:1px solid #33497a;border-radius:14px;padding:1rem 1.15rem}
.report-text h2{margin:.1rem 0 .4rem;font-size:1.05rem}.report-text p{margin:.3rem 0;color:var(--ink);opacity:.92}
.meta-line{font-size:.82rem;color:var(--muted);margin-top:.6rem;overflow-wrap:anywhere}.meta-line code{color:var(--accent)}
/* ---- Sections ---- */
.card{background:var(--panel);border:1px solid var(--line);border-radius:18px;padding:clamp(1.1rem,3vw,1.6rem);margin-top:1.1rem}
.card h2{margin:.3rem 0 .4rem;font-size:1.45rem}
.section-intro{max-width:800px;margin:.2rem 0 0}
.badge{display:inline-block;color:var(--ok);border:1px solid #3b8e70;border-radius:999px;padding:.15rem .65rem;font-size:.8rem;font-weight:700}
.fact-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:.8rem;margin-top:1rem}
.fact{background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:.9rem;min-width:0}
.fact span{display:block;color:var(--muted);font-size:.75rem;text-transform:uppercase;letter-spacing:.08em;font-weight:700}
.fact strong{display:block;margin:.3rem 0 .15rem;font-size:1.05rem;overflow-wrap:anywhere}
.fact small{display:block;color:var(--muted);font-size:.8rem;line-height:1.45}
.fact code{color:var(--accent);overflow-wrap:anywhere;font-size:.82rem}
/* ---- Timeline ---- */
.timeline{list-style:none;margin:1.1rem 0 0;padding:0 0 0 1.4rem;border-left:2px solid var(--line);display:grid;gap:.7rem}
.timeline li{position:relative;background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:.8rem 1rem}
.timeline li::before{content:'';position:absolute;left:-1.92rem;top:1.05rem;width:.8rem;height:.8rem;border-radius:50%;background:var(--ok);border:2px solid var(--bg)}
.timeline li.skipped::before{background:var(--warn)}
.timeline li.skipped{opacity:.78}
.tl-head{display:flex;justify-content:space-between;gap:.7rem;flex-wrap:wrap;align-items:baseline}
.tl-head strong{font-size:.98rem;text-transform:capitalize}
.tl-state{font-size:.7rem;font-weight:800;letter-spacing:.06em;text-transform:uppercase;color:var(--ok);white-space:nowrap}
.timeline li.skipped .tl-state{color:var(--warn)}
.tl-time{color:var(--muted);font-size:.8rem;white-space:nowrap}
.timeline p{margin:.35rem 0 0;font-size:.9rem}
/* ---- Checks & stats ---- */
.check-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:.7rem;margin-top:1rem}
.check{background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:.85rem 1rem}
.check .decision{font-size:.72rem;font-weight:800;letter-spacing:.06em;text-transform:uppercase;color:var(--ok)}
.check.failed .decision{color:var(--bad)}
.check h3{margin:.25rem 0;font-size:1rem}.check p{margin:.2rem 0;font-size:.88rem}
.check .value{color:var(--accent);font-family:ui-monospace,monospace;font-size:.82rem;overflow-wrap:anywhere}
.stat-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:.8rem;margin-top:1rem}
.stat{background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:.95rem;min-width:0}
.stat span{display:block;color:var(--muted);font-size:.75rem;text-transform:uppercase;letter-spacing:.08em;font-weight:700}
.stat strong{display:block;font-size:1.3rem;margin:.3rem 0 .15rem;overflow-wrap:anywhere}
.stat small{display:block;color:var(--muted);font-size:.8rem;line-height:1.45}
.bar{height:.5rem;border-radius:999px;background:#22314f;margin-top:.55rem;overflow:hidden}
.bar i{display:block;height:100%;background:linear-gradient(90deg,var(--accent),var(--ok));width:0%}
/* ---- Telescope image analysis ---- */
.analysis-grid{display:grid;gap:1.1rem;margin-top:1rem}
.analysis-card{border:1px solid var(--line);border-radius:16px;background:var(--panel2);overflow:hidden}
.analysis-head{padding:1rem 1.1rem .2rem}
.analysis-head h3{margin:.25rem 0 .3rem;font-size:1.15rem}
.analysis-head p{margin:.2rem 0;font-size:.88rem}
.analysis-views{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:1rem;padding:.9rem 1.1rem 0}
.analysis-views figure{margin:0}
.analysis-views img{display:block;width:100%;height:320px;object-fit:contain;background:#070b14;border:1px solid var(--line);border-radius:12px}
.analysis-views figcaption{color:var(--muted);font-size:.78rem;margin-top:.45rem;line-height:1.45}
.analysis-views figcaption strong{color:var(--ink)}
.metric-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:.6rem;padding:.9rem 1.1rem 0;margin:0;list-style:none}
.metric-list li{background:#0a1222;border:1px solid #22314f;border-radius:10px;padding:.55rem .7rem}
.metric-list span{display:block;color:var(--muted);font-size:.68rem;text-transform:uppercase;letter-spacing:.07em;font-weight:700}
.metric-list strong{display:block;font-size:.92rem;margin-top:.15rem;overflow-wrap:anywhere}
.analysis-foot{padding:.8rem 1.1rem 1.05rem;color:var(--muted);font-size:.8rem;line-height:1.5}
.analysis-foot code{color:var(--accent);overflow-wrap:anywhere}
.origin-tag{display:inline-block;border-radius:999px;padding:.15rem .65rem;font-size:.72rem;font-weight:800;letter-spacing:.05em;text-transform:uppercase}
.origin-tag.real{color:#0b1020;background:var(--ok)}
.origin-tag.fixture{color:var(--warn);border:1px solid #6b572b}
.scan-label{color:#0b1020;background:var(--accent);font-size:.8rem}
/* ---- Vigilante instrument ---- */
.vig-table{overflow-x:auto;margin-top:1rem}
.vig-table table{border-collapse:collapse;width:100%;font-size:.85rem}
.vig-table th,.vig-table td{border:1px solid var(--line);padding:.45rem .6rem;text-align:left;vertical-align:top}
.vig-table th{background:var(--panel2);color:var(--muted);font-size:.72rem;text-transform:uppercase;letter-spacing:.06em}
.vig-table td{color:var(--ink)}
.vig-state{color:var(--warn);border:1px solid #6b572b}
.vig-flag{display:inline-flex;align-items:center;gap:.55rem;border-radius:999px;padding:.45rem 1rem;font-weight:800;font-size:.9rem;margin-top:.6rem;border:1px solid var(--line)}
.vig-flag::before{content:'';width:.8rem;height:.8rem;border-radius:50%;background:currentColor;box-shadow:0 0 12px currentColor}
.vig-flag.green{color:var(--ok);border-color:#3b8e70;background:#12352866}
.vig-flag.yellow{color:var(--warn);border-color:#8a6a2a;background:#342a1733}
.vig-flag.red{color:var(--bad);border-color:#9a5555;background:#3a141466}
.finder-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:1rem;margin-top:1rem}
.finder-grid figure{margin:0}.finder-grid img{display:block;width:100%;height:auto;background:#070b14;border:1px solid var(--line);border-radius:12px}
.finder-grid figcaption{color:var(--muted);font-size:.78rem;margin-top:.45rem;line-height:1.45}
/* ---- Report 05 dark dashboard (Roman-TDA mockup layout, real numbers only) ---- */
.td-app{background:#0a111f;border:1px solid #2b3d5f;border-radius:16px;margin-top:1rem;overflow:hidden;box-shadow:0 18px 44px #0006}
.td-appbar{display:flex;align-items:center;justify-content:space-between;gap:.8rem;flex-wrap:wrap;background:#101b30;border-bottom:1px solid #2b3d5f;padding:.7rem 1rem}
.td-appbar .td-brand{display:flex;align-items:center;gap:.65rem;font-weight:900;letter-spacing:.05em;color:var(--ink)}
.td-appbar .td-brand .td-mark{width:1.9rem;height:1.9rem;border:1px solid var(--accent);border-radius:8px;display:grid;place-items:center;color:var(--accent);font-size:.95rem;background:#0b1a33}
.td-appbar .td-title{font-weight:800;color:var(--ink);text-align:center;flex:1 1 260px}
.td-appbar .td-status{display:inline-flex;align-items:center;gap:.45rem;border:1px solid #3b8e70;color:var(--ok);border-radius:999px;padding:.2rem .7rem;font-size:.78rem;font-weight:700;background:#12352866}
.td-appbar .td-status::before{content:'';width:.55rem;height:.55rem;border-radius:50%;background:var(--ok);box-shadow:0 0 8px var(--ok)}
.td-appbar .td-status.live{border-color:#3d5a80;color:var(--accent);background:#12233d66}
.td-appbar .td-status.live::before{background:var(--accent);box-shadow:0 0 8px var(--accent)}
.td-nav{display:flex;gap:.4rem;flex-wrap:wrap;align-items:center;background:#0d1729;border-bottom:1px solid #22314f;padding:.55rem 1rem}
.td-nav a{color:var(--muted);text-decoration:none;border:1px solid transparent;border-radius:9px;padding:.35rem .7rem;font-size:.85rem;font-weight:600}
.td-nav a:hover{color:var(--ink);border-color:#33497a}
.td-nav a.active{color:var(--accent);border-color:#3d5a8f;background:#12233d}
.td-nav .td-compute{margin-left:auto;color:var(--muted);font-size:.8rem}
.td-dash{display:grid;grid-template-columns:minmax(200px,245px) minmax(0,1fr) minmax(225px,280px);gap:.9rem;padding:.9rem;align-items:start;background:#0a111f}
@media (max-width:1100px){.td-dash{grid-template-columns:1fr 1fr}}
@media (max-width:720px){.td-dash{grid-template-columns:1fr}.td-appbar .td-title{order:3;flex-basis:100%}}
.td-panel{background:#0e1728;border:1px solid #26385a;border-radius:12px;padding:.9rem;min-width:0}
.td-panel h3{margin:.1rem 0 .7rem;font-size:.95rem;color:var(--ink)}
.td-param{display:block;margin-top:.65rem;background:#0a1222;border:1px solid #22314f;border-radius:10px;padding:.55rem .7rem}
.td-param>span{display:block;color:var(--muted);font-size:.72rem;text-transform:uppercase;letter-spacing:.08em}
.td-param strong{display:block;margin-top:.15rem;font-size:.88rem;overflow-wrap:anywhere;color:var(--ink)}
.td-param small{display:block;color:var(--muted);font-size:.75rem;margin-top:.15rem}
.td-param .td-chip{display:inline-block;margin-top:.35rem;border:1px solid #3d5a8f;color:var(--accent);border-radius:999px;padding:.05rem .55rem;font-size:.72rem;font-weight:700}
.td-run{margin-top:.9rem;border:1px dashed #3d5a8f;border-radius:10px;padding:.7rem;text-align:center;color:var(--muted);font-size:.8rem;line-height:1.45;background:#0a1222}
.td-run strong{display:block;color:var(--ink);font-size:.88rem}
.td-viewbar{display:flex;gap:.6rem;flex-wrap:wrap;align-items:center;color:var(--muted);font-size:.8rem;margin-bottom:.7rem}
.td-viewbar .td-chip{border:1px solid #3d5a8f;color:var(--accent);border-radius:999px;padding:.1rem .6rem;font-weight:700}
.td-imgs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.8rem}
@media (max-width:860px){.td-imgs{grid-template-columns:1fr}}
.td-imgs figure{margin:0;min-width:0}
.td-imgs img{display:block;width:100%;height:auto;background:#070b14;border:1px solid #22314f;border-radius:10px}
.td-imgs figcaption{color:var(--muted);font-size:.78rem;margin-top:.4rem;line-height:1.45}
.td-imgs figcaption strong{color:var(--ink)}
.td-cand-btn{display:block;width:100%;text-align:left;margin-top:.55rem;background:#0a1222;color:inherit;border:1px solid #26385a;border-radius:10px;padding:.65rem .75rem;cursor:pointer;font:inherit}
.td-cand-btn:hover{border-color:#4da3ff}
.td-cand-btn.active{border-color:#4da3ff;background:#12233d;box-shadow:inset 3px 0 0 #4da3ff}
.td-cand-btn .cid{font-weight:800;color:var(--ink)}
.td-cand-btn .hyp{display:block;color:var(--muted);font-size:.78rem;margin-top:.15rem;line-height:1.45}
.td-cand-btn .td-badge{display:inline-block;margin-left:.4rem;border-radius:999px;padding:.05rem .5rem;font-size:.68rem;font-weight:800;letter-spacing:.05em;text-transform:uppercase}
.td-badge.fixed{background:#123528;color:var(--ok);border:1px solid #3b8e70}
.td-badge.linear{background:#12233d;color:var(--accent);border:1px solid #3d5a8f}
.td-badge.accelerating{background:#342a17;color:var(--warn);border:1px solid #8a6a2a}
.td-detail-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:1rem;margin-top:1rem}
.td-detail-charts figure{margin:0}
.td-detail-charts img{display:block;width:100%;height:auto;background:#fff;border:1px solid var(--line);border-radius:10px}
.td-detail-charts figcaption{color:var(--muted);font-size:.78rem;margin-top:.4rem;line-height:1.45}
.td-footbar{display:flex;justify-content:space-between;gap:.8rem;flex-wrap:wrap;background:#0d1729;border-top:1px solid #22314f;padding:.6rem 1rem;color:var(--muted);font-size:.8rem}
.td-footbar a{color:var(--accent);font-weight:700;text-decoration:none}
.td-footbar a:hover{text-decoration:underline}
.td-footbar .td-health{color:var(--ok);font-weight:700}
details summary{color:var(--accent);cursor:pointer}
pre{overflow:auto;white-space:pre-wrap;word-break:break-word;color:#d4e0f7;background:#0a1222;padding:1rem;border-radius:10px;font-size:.85rem}
.foot{color:var(--muted);font-size:.82rem;text-align:center;margin-top:1.6rem}
@media(max-width:640px){.mission-art figcaption{position:static;max-width:none;border:0;border-radius:0}.mission-copy{position:static;background:#050914}}
@media(max-width:560px){.verdict{grid-template-columns:repeat(2,minmax(0,1fr))}.verdict-card strong{font-size:1.05rem}.timeline{padding-left:1.1rem}.timeline li::before{left:-1.62rem}}
</style></head><body><main>
<header class="topbar"><div class="brand"><span class="brand-name">Roman <em>Watch</em></span><span class="brand-sub">Open Roman Observatory · OAR-24/7</span></div>
<nav><a href="#project" data-tab-link="project">Project details</a><a href="#missions" data-tab-link="missions">Our missions</a><a href="#image-reports" data-tab-link="images">Image reports</a><a href="docs/">Documentation</a><a href="https://github.com/404thedarkmatters/open-roman-observatory">Source repository</a></nav></header>
<div class="tabs" role="tablist" aria-label="Site sections">
  <button type="button" class="tab-btn" role="tab" id="tab-project" aria-selected="true" aria-controls="panel-project" data-tab="project">Project Details</button>
  <button type="button" class="tab-btn" role="tab" id="tab-missions" aria-selected="false" aria-controls="panel-missions" data-tab="missions">Our Missions</button>
  <button type="button" class="tab-btn" role="tab" id="tab-images" aria-selected="false" aria-controls="panel-images" data-tab="images">Image Reports</button>
</div>
<p class="notice" role="note" id="source-notice"><strong>Synthetic demonstration — Reports 01 and 05:</strong> the Report 01 Roman screen is generated from a deterministic synthetic fixture (seed 2407) by default, and Report 05 runs on a seeded simulated sequence. Neither is live Roman telemetry, and neither reports a validated detection. <strong>Real data need not be live to be real:</strong> Reports 02–04 run auditable measurement techniques on real published NASA/STScI photographs and SkyBoT/MPC catalogue data — every number can be checked against the image or catalogue it came from. This is measurement, not simulation. A real STScI/MAST observation replaces the Report 01 fixture only when the build requests <code>--source-mode live</code> — see <code>report_flags</code> and <code>data_sources</code> in the raw payload.</p>

<div class="tab-panel" role="tabpanel" id="panel-project" aria-labelledby="tab-project">
<section class="card" id="project" aria-labelledby="project-title"><span class="badge">Project details</span><h2 id="project-title">What Roman Watch is — and how it works</h2>
<p class="section-intro">Roman Watch is the public face of the Open Roman Observatory (OAR-24/7): a reproducible, signed-payload implementation of the Roman telescope scan pipeline, published as a static site so anyone can inspect exactly what the software measured, how it decided, and where every number came from.</p>
<div class="arch-list">
  <article class="arch"><span>Data source</span><strong>STScI / MAST — or honest synthetic</strong><p>By default the build screens a deterministic synthetic fixture (seed 2407) and says so on the page. With <code>--source-mode live</code> it loads one real Roman observation from STScI/MAST through <code>oar.mast_loader</code> — never labelled synthetic, never inferred from a product name.</p></article>
  <article class="arch"><span>Pipeline</span><strong>Eight signed stages</strong><p>Archive sentinel, H4RG calibration (DQ/variance), artifact skeptic, statistical guarantees and blind-injection audit. Every stage result is recorded in execution order — executed or skipped, shown, not hidden.</p></article>
  <article class="arch"><span>Trust model</span><strong>Signed events, schema 3.1</strong><p>Each payload carries its source mode, fixture provenance (generator version, seed, SHA-256) or MAST product identity, and a verifiable signature. Tampering with provenance breaks the signature.</p></article>
  <article class="arch"><span>Report flags</span><strong>Green · Yellow · Red</strong><p>Applied in every report: green = analysed area with no novelty / no discovery; yellow = object(s) detected with doubts, needing reanalysis for confirmation; red = new object(s) detected, with detailed per-object analysis in that report.</p></article>
  <article class="arch"><span>Publishing gate</span><strong>Tests before deploy</strong><p>The Pages workflow runs the full pytest suite as a hard gate before publishing. A broken build never reaches the site.</p></article>
  <article class="arch"><span>Open by design</span><strong>Code, data, credits</strong><p>Source, image credits (assets/roman/SOURCES.md) and the vigilante skill (<code>skills/solar-system-vigilante/</code>) are versioned in the repository. No hotlinks, no silent data.</p></article>
</div>
<div class="zone-detail"><p><strong>Reading order:</strong> start with the mission hero below, then <strong>Our Missions</strong> for the Roman mission and our own scan missions, then <strong>Image Reports</strong> for the detailed photo-vs-chart analyses. The signed payload appendix stays at the bottom of the Image Reports tab.</p></div>
</section>

<section class="mission-hero" id="mission" aria-labelledby="mission-title">
  <figure class="mission-art">
    <img src="assets/roman/roman-first-images-collage-hero.jpg" alt="The seven first images from NASA's Nancy Grace Roman Space Telescope: the Carina Nebula Complex, the Large Magellanic Cloud core, a coronagraph test field, the galaxy Fornax A, the galaxy cluster Abell 3128, the Milky Way core, and the Orion Nebula" fetchpriority="high">
    <figcaption>Roman first light, released 7 December 2026 (NASA release 26-101). Credit: NASA, Caltech/IPAC, STScI; image processing: Robert Hurt, Alyssa Pagan, Joseph DePasquale, Dario Fadda, Vihang Mehta, Maxime Rizzo, Garreth Ruane and Joon Seo. <a href="https://www.nasa.gov/news-release/nasa-releases-first-images-from-nancy-grace-roman-space-telescope/" target="_blank" rel="noopener">NASA release &amp; full credits</a></figcaption>
  </figure>
  <div class="mission-shade" aria-hidden="true"></div>
  <div class="mission-copy">
    <div class="eyebrow">Nancy Grace Roman Space Telescope · Active mission</div>
    <h1 id="mission-title">Seeing the universe in a single wide glance</h1>
    <p>Launched 30 August 2026, Roman carries a 300-megapixel Wide Field Instrument whose view is at least 100 times larger than Hubble's — wide enough to measure the light of a billion galaxies, block starlight to photograph planets and planet-forming disks directly, and complete a statistical census of planetary systems in our galaxy. This observatory turns that mission's pipeline into a public, reproducible scan report: every run is signed, every flag explained, every image shown next to its measurement.</p>
  </div>
</section>

<section class="card" aria-labelledby="mission-status-title"><span class="badge">Current mission status</span><h2 id="mission-status-title">The mission today — verified milestones</h2>
<p class="section-intro">Official NASA / STScI record. The OAR pipeline below runs against the same archive the mission publishes: STScI, the Roman Science Operations Center, releases all cloud-hosted Roman data publicly through the Mikulski Archive for Space Telescopes (MAST) with no exclusive-access period.</p>
<div class="milestones">
  <article class="milestone"><span>30 Aug 2026</span><strong>Launch</strong><p>Roman launches on its mission to settle essential questions in dark energy, exoplanets and astrophysics.</p></article>
  <article class="milestone"><span>7 Dec 2026</span><strong>First images</strong><p>Seven first-light fields released at AGU — including a billion-pixel Carina Nebula mosaic built in 9 hours, a 2.5 TB Large Magellanic Cloud core exposure (28 hours, all 8 filters), and a 300-million-star Milky Way core mosaic.</p></article>
  <article class="milestone"><span>11 Dec 2026</span><strong>Arrival at L2</strong><p>Orbital insertion burn complete; Roman is operating from the Sun–Earth L2 halo orbit.</p></article>
  <article class="milestone"><span>22 Dec 2026</span><strong>Coronagraph goal</strong><p>The Coronagraph Instrument achieves its key technology goal: cancelling starlight to reveal planets and disks directly.</p></article>
  <article class="milestone"><span>Archive</span><strong>Public from day one</strong><p>Commissioning data opened at MAST on 8 December 2026. Level 1 within 24 h, Level 2 within 48 h, prompt Level 3 mosaics within 5 days, Level 4 catalogs within 7 days.</p></article>
  <article class="milestone"><span>Instrument</span><strong>Wide Field Instrument</strong><p>18 H4RG detectors in a 6×3 focal plane: 0.281 deg² per pointing at 0.1″ per pixel, 0.48–2.3 µm across 8 filters plus grism and prism. One Roman image covers a patch of sky larger than the full Moon.</p></article>
</div>
<div class="zone-detail"><p><strong>How this site connects to the mission:</strong> Report 01 is the Roman pipeline screen itself — synthetic by default, or one real STScI/MAST observation when the build requests <code>--source-mode live</code>. Reports 02–04 verify the measurement method on real published imagery and catalogue data, in sequence. Report 05 then runs the full time-domain pipeline on a seeded simulated sequence by default, labelled as simulated throughout.</p></div>
</section>

<section class="card" aria-labelledby="sequence-title"><div class="eyebrow">Report sequence</div><h2 id="sequence-title">Five reports, in order</h2>
<p class="section-intro">Each report carries its own traffic-light flag — green: analysed area with no novelty / no discovery · yellow: object(s) detected with doubts, needing reanalysis for confirmation · red: new object(s) detected, with detailed per-object analysis in that report.</p>
<div class="sequence">
  <a href="#scan-report"><span>Report 01</span><strong>Roman telescope scan</strong><small>Signed pipeline screen of one observation: verdict, explored-zone facts, stage timeline, evidence checks and detection statistics.</small></a>
  <a href="#analysis-title"><span>Report 02</span><strong>Pixel verification</strong><small>The same measurement method run on real telescope images, original next to annotated copy, so every number can be checked against the pixels.</small></a>
  <a href="#solar-system-title"><span>Report 03 · Scans + 001–009</span><strong>Solar System zone scans</strong><small>Nine sequential zone reports outward from the Sun — Mercury zone scan + 001 through Neptune zone scan + 009 — each with its image pair and measurements.</small></a>
  <a href="#vigilante-title"><span>Report 04</span><strong>Vigilante field report</strong><small>Catalogue triage of the RA 02h 30m / Dec −05° 15′ field over three nights (10–12 Feb 2027): every catalogued TNO and finder charts, built from official catalogue data.</small></a>
  <a href="#time-domain-title"><span>Report 05</span><strong>Time-domain pipeline</strong><small>Repeated-field sequence analysis: MAST search, astrometric alignment, difference imaging, anomaly detection and noise filtering — with an animated subtraction GIF and candidate light curves.</small></a>
</div></section>
</div>

<div class="tab-panel" role="tabpanel" id="panel-missions" aria-labelledby="tab-missions" hidden>
<section class="card" id="missions" aria-labelledby="missions-title"><span class="badge">Our missions</span><h2 id="missions-title">Two missions, one watch</h2>
<p class="section-intro">Roman Watch follows two missions at once: NASA's Nancy Grace Roman Space Telescope — the observatory whose pipeline we implement — and our own scan missions built on top of it. The Image Reports tab carries the detailed findings of each.</p>
<div class="mission-split">
  <article class="mission-box"><div class="eyebrow">Mission A · NASA</div><h3>The Roman mission</h3><p>Launched 30 August 2026, Roman is settling essential questions in dark energy, exoplanets and astrophysics with a 300-megapixel Wide Field Instrument (18 H4RG detectors, 0.281 deg², 0.1″/pixel, 0.48–2.3 µm) and a Coronagraph Instrument that blocks starlight to image planets directly. It reached L2 on 11 December 2026, released its first images on 7 December 2026, and publishes all data immediately through STScI/MAST.</p><p><a href="#mission-status-title">Mission milestones ↓</a> · <a href="https://science.nasa.gov/mission/roman-space-telescope/" target="_blank" rel="noopener">NASA mission page</a></p></article>
  <article class="mission-box"><div class="eyebrow">Mission B · Ours</div><h3>Our scan missions</h3><p><strong>Report 01</strong> screens one Roman observation through the signed pipeline. <strong>Report 03</strong> scans the Solar System zone by zone, Mercury + 001 to Neptune + 009. <strong>Report 04</strong> keeps sky-watch over one deep field (RA 02h 30m / Dec −05° 15′, 10–12 Feb 2027) using SkyBoT/MPC catalogue data from official sources — catalogued, artifact, or candidate, never invented. <strong>Report 05</strong> is the time-domain core: repeated observations of one field through MAST, aligned and subtracted frame by frame to hunt anomalies and moving objects.</p><p><a href="#scan-report">Report 01 ↓</a> · <a href="#solar-system-title">Report 03 ↓</a> · <a href="#vigilante-title">Report 04 ↓</a> · <a href="#time-domain-title">Report 05 ↓</a></p></article>
</div></section>

<section class="report-hero" id="scan-report" aria-labelledby="report-title">
  <div class="hero-top"><div><span class="report-kicker">Report 01 · Roman telescope scan</span><div class="eyebrow">Telescope scan report · Synthetic fixture</div>
  <h1 id="report-title">Scan report</h1>
  <p class="hero-sub">What the OAR pipeline found after scanning this (synthetic) observation — verdict, evidence, and every stage it ran, in order.</p></div>
  <span id="page-state" class="connection" role="status" aria-live="polite">Connecting…</span></div>

  <div class="verdict" aria-label="Scan verdict summary">
    <article class="verdict-card hero-verdict"><span>Verdict</span><strong id="report-verdict">Waiting for report…</strong><small id="report-verdict-detail">Loads from status.json when the page opens</small></article>
    <article class="verdict-card"><span>Verification level</span><strong id="verification-level">—</strong><small id="verification-detail">Independent review still required</small></article>
    <article class="verdict-card"><span>Local signal (SNR)</span><strong id="snr-local">—</strong><small>Prototype threshold SNR ≥ 5; local proxy only, not calibrated significance</small></article>
    <article class="verdict-card"><span>Stages executed</span><strong id="stages-done">—</strong><small id="stages-done-detail">Pipeline timeline below</small></article>
  </div>

  <p><span class="vig-flag yellow" id="roman-flag" role="status" aria-live="polite">Report flag pending…</span></p>
  <p class="section-intro">Report flags — applied in <strong>each</strong> report on this page: <strong style="color:var(--ok)">green = analysed area with no novelty / no discovery</strong> · <strong style="color:var(--warn)">yellow = object(s) detected with doubts, needing reanalysis for confirmation</strong> · <strong style="color:var(--bad)">red = new object(s) detected, with detailed per-object analysis in that report</strong>.</p>

  <div class="report-text"><h2 id="report-heading">Report summary</h2>
  <p id="report-summary">Loading the scan report from status.json…</p>
  <p class="meta-line" id="fixture-info">Fixture provenance unavailable until the status payload loads.</p>
  <p class="meta-line">Report generated <span id="updated-at">—</span> · Event <code id="event-id-short">—</code> · Signature <span id="signature-state">checking…</span></p></div>
</section>

<section class="card" aria-labelledby="obs-title"><span class="badge">Observation</span><h2 id="obs-title">What was scanned</h2>
<p class="section-intro">The telescope observation behind this report. Values are read from the signed event in <code>status.json</code>; in this synthetic snapshot they describe the fixture, not a real Roman pointing.</p>
<div class="fact-grid">
  <article class="fact"><span>Instrument</span><strong id="fact-instrument">—</strong><small id="fact-mode">Mode pending</small></article>
  <article class="fact"><span>Sky position (RA · Dec)</span><strong id="fact-coords">—</strong><small id="fact-coords-detail">WCS pending</small></article>
  <article class="fact"><span>Observed at (UTC)</span><strong id="fact-time">—</strong><small id="fact-epoch">Epoch pending</small></article>
  <article class="fact"><span>Survey / product</span><strong id="fact-survey">—</strong><small><code id="fact-product">—</code></small></article>
  <article class="fact"><span>Detector</span><strong id="fact-detector">—</strong><small>Fixture detector plane</small></article>
  <article class="fact"><span>Data source</span><strong id="source-mode">Checking…</strong><small id="source-detail">Synthetic fixture status</small></article>
</div></section>

<section class="card" aria-labelledby="timeline-title"><div class="eyebrow">Pipeline timeline</div><h2 id="timeline-title">How the scan was processed</h2>
<p class="section-intro" id="stage-summary">Loading recorded stage results…</p>
<ol class="timeline" id="stage-list" aria-live="polite"></ol>
<p class="section-intro">Stages recorded by this synthetic run, in execution order. Skipped stages were not configured for this run — they are shown, not hidden. This is a static snapshot, not live Roman telemetry.</p></section>

<section class="card" aria-labelledby="checks-title"><span class="badge">Evidence checks</span><h2 id="checks-title">Artifact &amp; quality checks</h2>
<p class="section-intro">Deterministic checks applied to the candidate before any flag was raised.</p>
<div class="check-list" id="check-list"><p>Loading checks…</p></div></section>

<section class="card" aria-labelledby="stats-title"><span class="badge">Statistics</span><h2 id="stats-title">Detection statistics</h2>
<p class="section-intro">Read these carefully: this synthetic payload is <strong>uncalibrated</strong>, so the q/p values are conservative sentinel diagnostics — not the probability that anything is real.</p>
<div class="stat-grid">
  <article class="stat"><span>Object probability</span><strong id="candidate-probability">N/A</strong><small id="probability-detail">No calibrated object-level probability supplied</small></article>
  <article class="stat"><span>Global FDR q-value</span><strong id="fdr-q">—</strong><small id="fdr-detail">Statistical error-control metric, not object probability</small><div class="bar" aria-hidden="true"><i id="fdr-bar"></i></div></article>
  <article class="stat"><span>Conformal p-value</span><strong id="conformal-p">—</strong><small id="conformal-detail">Statistical calibration metric, not object probability</small><div class="bar" aria-hidden="true"><i id="conformal-bar"></i></div></article>
  <article class="stat"><span>Drift score</span><strong id="drift-score">—</strong><small>Fixture drift diagnostic from the signed event</small></article>
  <article class="stat"><span>Bayes factor vs null</span><strong id="bayes-factor">—</strong><small id="bayes-detail">No calibrated model comparison supplied</small></article>
  <article class="stat"><span>Candidate screen</span><strong id="candidate-state">Pending</strong><small id="candidate-detail">Prototype triage result</small></article>
</div>
<div class="notice" style="margin-top:1rem"><strong>Probability caveat:</strong> object-level probability is <strong>not available (N/A)</strong> for this uncalibrated synthetic payload. The q and p percentages are diagnostics/sentinel values, not the probability that an object is real.</div></section>
</div>

<div class="tab-panel" role="tabpanel" id="panel-images" aria-labelledby="tab-images" hidden>
<section class="card" id="image-reports" aria-labelledby="image-reports-title"><span class="badge">Image reports</span><h2 id="image-reports-title">Detailed image reports — real photos vs study charts</h2>
<p class="section-intro">Each report below places the <strong>real photograph</strong> next to its <strong>annotated study copy</strong> and a <strong>study chart</strong> built from the measured pixels — background median, scatter, detection threshold (median + 5σ), peak, brightest regions and bright-pixel fraction — followed by a written analysis. Nothing is drawn from imagination: every bar is a payload number, and the file SHA-256 is printed under each card.</p>
<div class="subtabs" role="tablist" aria-label="Image report sections">
  <button type="button" class="subtab-btn" role="tab" id="subtab-telescope" aria-selected="true" aria-controls="subpanel-telescope" data-subtab="telescope">Report 02 · Telescope images</button>
  <button type="button" class="subtab-btn" role="tab" id="subtab-solar" aria-selected="false" aria-controls="subpanel-solar" data-subtab="solar">Report 03 · Solar System zones</button>
  <button type="button" class="subtab-btn" role="tab" id="subtab-vigilante" aria-selected="false" aria-controls="subpanel-vigilante" data-subtab="vigilante">Report 04 · Sky-watch field</button>
  <button type="button" class="subtab-btn" role="tab" id="subtab-time-domain" aria-selected="false" aria-controls="subpanel-time-domain" data-subtab="time-domain">Report 05 · Time-domain pipeline</button>
</div></section>
<div class="subpanel" role="tabpanel" id="subpanel-telescope" aria-labelledby="subtab-telescope">

<section class="card" aria-labelledby="analysis-title"><span class="report-kicker">Report 02 · Pixel verification</span><h2 id="analysis-title">Images analysed — view the pixels behind the results</h2>
<p><span class="vig-flag yellow" id="telescope-flag" role="status" aria-live="polite">Report flag pending…</span></p>
<p class="section-intro">The Report 01 screen ran on synthetic detector data. This report runs the same measurement directly on <strong>real Roman telescope fields</strong> — the official Nancy Grace Roman Space Telescope Wide Field Instrument first-image fields (Galactic Plane, Large Magellanic Cloud calibration field, deep fields, Galactic Bulge preview and the nearby Orion field): each card places the <strong>original Roman field</strong> beside its <strong>annotated study copy</strong> (red = brightest pixel, cyan = brightest regions), then a <strong>study chart</strong> and a written analysis of what the pixels actually say. The last entry is the synthetic detector-1 plane the pipeline screened (red box = candidate pixel).</p>
<div class="zone-detail"><p><strong>Explored zone:</strong> six official Roman WFI fields analysed pixel by pixel (each card names the Roman field, instrument and credit), plus the synthetic detector-1 plane from Report 01. These are the telescope's own survey fields — the same areas its Galactic Plane, Bulge Time-Domain and deep surveys scan for transients and moving Solar System objects. Measurements are diagnostic — a method verification on published Roman imagery, not calibrated photometry.</p></div>
<div class="analysis-grid" id="telescope-analysis"><p>Loading telescope image analysis…</p></div></section>
</div>
<div class="subpanel" role="tabpanel" id="subpanel-solar" aria-labelledby="subtab-solar" hidden>

<section class="card" aria-labelledby="solar-system-title"><span class="report-kicker">Report 03 · Solar System zone scans + 001–009</span><h2 id="solar-system-title">Solar System scans — each zone reported in sequence</h2>
<p><span class="vig-flag yellow" id="solar-flag" role="status" aria-live="polite">Report flag pending…</span></p>
<p class="section-intro">Scanning outward from the Sun, every analysed zone is reported with a sequential number: <strong>Mercury zone scan + 001</strong>, Venus zone scan + 002, Earth-Moon zone scan + 003, Mars zone scan + 004, Asteroid Belt zone scan + 005, Jupiter zone scan + 006, Saturn zone scan + 007, Uranus zone scan + 008, Neptune zone scan + 009. Each zone report places the <strong>real spacecraft photograph</strong> beside its <strong>annotated study copy</strong> and a <strong>study chart</strong> of its pixel measurements, with a written analysis underneath — auditable technique on real published photos, so every result can be checked against the image itself. These are diagnostic measurements on published NASA press images, not calibrated science photometry.</p>
<div class="zone-detail"><p><strong>Explored zone:</strong> the planetary system in heliocentric order, Mercury to Neptune, as the feasible nearby reference ladder for Roman's Solar System search. The actual unknown-object search runs on the Roman-feasible ecliptic sky-watch cone (RA 02h 30m / Dec -05° 15') in Report 04 — the nearby, reachable area Roman's surveys can actually scan, cross-matched against official SkyBoT/MPC catalogues so anything new stands out. Each zone card names its source image, shows the original beside its annotated measurement copy and study chart, and closes with a detailed analysis — zone by zone, in sequence.</p></div>
<div class="analysis-grid" id="solar-system-scans"><p>Loading Solar System zone scans…</p></div></section>
</div>
<div class="subpanel" role="tabpanel" id="subpanel-vigilante" aria-labelledby="subtab-vigilante" hidden>

<section class="card" aria-labelledby="vigilante-title"><span class="report-kicker">Report 04 · Sky-watch field report</span><h2 id="vigilante-title">Sky-watch scan — catalog triage of a deep field</h2>
<p class="section-intro">“Vigilante” is only a way of saying the scans keep watch over the sky — there is no separate watcher and no missing table. The analysis data for this report come directly from the official Roman web: NASA Science and STScI/MAST mission pages supply the telescope, instruments and archive facts, and SkyBoT (IMCCE) ephemerides built on Minor Planet Center / JPL catalogs supply every catalogued object position in the field. Agents build the report from those official sources alone, list every catalogued trans-Neptunian object in the cone, and classify each entry as (a) catalogued, (b) artifact, or (c) follow-up candidate. Nothing is invented and no detection is claimed beyond what the catalogs show.</p>
<div class="zone-detail"><p><strong>Explored zone:</strong> RA 02h 30m / Dec −05° 15′ (J2000), 1.0° cone, three nights — 10, 11 and 12 February 2027 — observatory 500, magnitude limit V ≤ 24.0, focus on trans-Neptunian objects. Four catalogued Kuiper Belt objects are tracked across the window; finder charts below show the field for each night.</p></div>
<p class="section-intro" id="vigilante-state">Loading sky-watch field report…</p>
<p><span class="vig-flag yellow" id="vigilante-flag" role="status" aria-live="polite">Report flag pending…</span></p>
<p class="section-intro">Flag legend: <strong style="color:var(--ok)">green = analysed area with no novelty / no discovery</strong> (all detections matched catalogued objects) · <strong style="color:var(--warn)">yellow = object(s) detected with doubts, needing reanalysis for confirmation</strong> (indeterminate or artifact entries needing reanalysis) · <strong style="color:var(--bad)">red = new object(s) detected, with detailed per-object analysis in this report</strong> (candidate (c) entries below).</p>
<div class="fact-grid">
  <article class="fact"><span>Region (J2000)</span><strong id="vig-region">—</strong><small id="vig-region-detail">Search summary pending</small></article>
  <article class="fact"><span>Nights (UTC)</span><strong id="vig-dates">—</strong><small id="vig-dates-detail">Observer / magnitude limit pending</small></article>
  <article class="fact"><span>Catalogued TNOs in cone</span><strong id="vig-tno-count">—</strong><small>Classification (a) · SkyBoT/MPC ephemerides</small></article>
  <article class="fact"><span>Cross-match status</span><strong id="vig-det-count">—</strong><small id="vig-det-detail">Catalogue cross-match pending</small></article>
</div>
<div class="vig-table" id="vigilante-triage"><p>Loading candidate triage…</p></div>
<h3 style="margin-top:1.2rem">Rejection tests</h3>
<div class="check-list" id="vigilante-tests"><p>Loading rejection tests…</p></div>
<h3 style="margin-top:1.2rem">Follow-up plan</h3>
<p class="section-intro" id="vigilante-followup">Loading follow-up plan…</p>
<div class="finder-grid" id="vigilante-finders"><p>Loading finder charts…</p></div>
<p class="meta-line" id="vigilante-meta">Instrument provenance unavailable until the status payload loads.</p></section>
</div>
<div class="subpanel" role="tabpanel" id="subpanel-time-domain" aria-labelledby="subtab-time-domain" hidden>

<section class="card" aria-labelledby="time-domain-title"><span class="report-kicker">Report 05 · Time-domain sequence pipeline</span><h2 id="time-domain-title">Time-domain scan — anomalies and moving objects in a repeated field</h2>
<p><span class="vig-flag yellow" id="time-domain-flag" role="status" aria-live="polite">Report flag pending…</span></p>
<p class="section-intro">This is the project core: a full time-domain pipeline over a <strong>sequence of repeated observations of the same sky field</strong>. Stage 1 searches STScI/MAST (``astroquery.mast``) for repeated observations of one field — Roman WFI focus, with simulated equivalents for reproducible tests. Stage 2 aligns the frames astrometrically (WCS via ``reproject`` when available; bright-star centroid matching otherwise) so fixed stars land on the same pixels. Stage 3 subtracts a median reference with OIS-style flux/PSF matching, isolating only what changed. Stage 4 detects anomalies in the difference pixels — fixed-position brightenings (microlens/flash-like) and moving objects, including non-linear accelerating trajectories. Stage 5 vetoes cosmic rays and hot pixels. The animated GIF below plays the pixel subtraction frame by frame; each candidate carries its light curve.</p>
<div class="zone-detail"><p><strong>Explored zone:</strong> one repeated field, eight epochs. By default the build runs the seeded, labelled simulated sequence (60 fixed stars, one planted flash, one linear mover, one accelerating mover, plus planted cosmic rays and hot pixels) so recovery can be measured against known truth. Real MAST sequences are opt-in (``--time-domain-live`` metadata search; FITS pixels only when explicitly downloaded) — simulated candidates are never upgraded to a discovery.</p></div>
<p class="section-intro" id="time-domain-state">Loading time-domain pipeline report…</p>
<div class="td-app">
<div class="td-appbar">
  <span class="td-brand"><span class="td-mark" aria-hidden="true">◎</span> ROMAN-TDA</span>
  <span class="td-status" id="td-pipeline-status">Pipeline: loading…</span>
  <span class="td-title">Roman-TDA: Time-Domain Anomaly &amp; Transient Pipeline</span>
</div>
<nav class="td-nav" aria-label="Roman-TDA dashboard sections">
  <a href="#time-domain-title" data-td-target="td-params-title">Query &amp; Ingestion</a>
  <a href="#time-domain-title" data-td-target="td-analysis-title" class="active">Analysis Dashboard</a>
  <a href="#time-domain-title" data-td-target="td-cand-heading">Candidate Catalog</a>
  <a href="#time-domain-title" data-td-target="time-domain-candidates">Detailed Table</a>
  <a href="#time-domain-title" data-td-target="td-detail-title">Exports &amp; Reports</a>
  <span class="td-compute" id="td-compute">Static snapshot · no live compute on this page</span>
</nav>
<div class="td-dash">
  <aside class="td-panel" aria-label="Query and processing parameters">
    <h3 id="td-params-title">1 · Query &amp; processing parameters</h3>
    <span class="td-param"><span>Target</span><strong id="td-target">—</strong><small id="td-target-detail">Field pending</small></span>
    <span class="td-param"><span>Dataset</span><strong id="td-dataset">—</strong><small>Labelled as supplied in the payload — simulated candidates are never upgraded to a discovery.</small></span>
    <span class="td-param"><span>Epochs</span><strong id="td-epochs">—</strong><small id="td-epochs-detail">Sequence pending</small></span>
    <span class="td-param"><span>WCS alignment</span><strong id="td-param-alignment">—</strong></span>
    <span class="td-param"><span>Subtraction</span><strong id="td-param-subtraction">—</strong></span>
    <span class="td-param"><span>Noise filter</span><strong id="td-param-noise">—</strong></span>
    <span class="td-param"><span>Detection threshold</span><strong id="td-param-threshold">—</strong><small>median + N·MADσ per difference frame</small><span class="td-chip" id="td-source-chip">source: —</span></span>
    <div class="td-run"><strong>Static Pages snapshot</strong>This page does not run the pipeline in your browser. The sequence was processed at build time; a live run is available through the optional Roman-TDA API in <code>deploy/</code> when a VPS is provisioned.</div>
  </aside>
  <div class="td-panel" aria-label="Analysis panels">
    <h3 id="td-analysis-title">2 · Analysis — reference, target epoch and difference</h3>
    <div class="td-viewbar"><span class="td-chip">Blink comparator</span><span>Difference GIF plays the pixel subtraction frame by frame — fixed stars cancel, changes remain.</span></div>
    <div class="td-imgs">
      <figure><img id="td-reference" alt="Median reference coadd of the aligned sequence" loading="lazy" decoding="async"><figcaption><strong>Reference frame (median coadd)</strong> — fixed stars only; anything that moved or flashed is averaged down.</figcaption></figure>
      <figure><img id="td-gif" alt="Animated GIF of the difference-imaging subtraction across the sequence" loading="lazy" decoding="async"><figcaption><strong>Blink player — pixel subtraction, frame by frame</strong> — median reference removed (OIS-style flux/kernel match); fixed stars cancel, changes remain.</figcaption></figure>
      <figure><img id="td-annotated" alt="Annotated difference image at the richest epoch with candidate boxes" loading="lazy" decoding="async"><figcaption><strong id="td-annotated-cap">Difference image (annotated)</strong> — boxes mark each candidate detection at this epoch.</figcaption></figure>
    </div>
  </div>
  <aside class="td-panel" aria-label="Detected anomalies">
    <h3 id="td-cand-heading">3 · Detected anomalies</h3>
    <div id="td-candidate-list"><p>Loading candidates…</p></div>
  </aside>
</div>
<div class="td-footbar"><span id="td-footbar-detail">Build-time snapshot — see the raw payload for full provenance.</span><a href="reports/daily_report.html" id="td-daily-report-link">Daily report (automatic, from this payload) ↓</a><span class="td-health" id="td-health">Source: —</span></div>
</div>
<div class="fact-grid">
  <article class="fact"><span>Frames analysed</span><strong id="td-frames">—</strong><small id="td-frames-detail">Sequence pending</small></article>
  <article class="fact"><span>Raw detections</span><strong id="td-raw">—</strong><small id="td-raw-detail">Before noise filtering</small></article>
  <article class="fact"><span>Noise vetoed</span><strong id="td-vetoed">—</strong><small id="td-vetoed-detail">Cosmic rays + hot pixels + residuals</small></article>
  <article class="fact"><span>Candidates</span><strong id="td-candidates">—</strong><small id="td-candidates-detail">Fixed / linear / accelerating</small></article>
</div>
<h3 style="margin-top:1.2rem" id="td-detail-title">Candidate detail — light curve &amp; trajectory</h3>
<div class="td-detail-charts" id="td-detail-charts"><p>Select a candidate above to see its light curve and trajectory.</p></div>
<h3 style="margin-top:1.2rem">Candidates — detailed per-object analysis</h3>
<div class="vig-table" id="time-domain-candidates"><p>Loading candidates…</p></div>
<div class="finder-grid" id="time-domain-lightcurves"><p>Loading light curves…</p></div>
<p class="meta-line" id="time-domain-meta">Instrument provenance unavailable until the status payload loads.</p></section>
</div>
</div>

<section class="card"><span class="badge">Appendix · Signed payload</span><h2>Raw status payload</h2><p>This demonstration does not monitor MAST, represent real Roman observations, or report validated scientific detections. The full signed payload behind the reports above:</p><details><summary>Inspect the raw status payload</summary><pre id="status">Loading synthetic status…</pre></details></section>
<section class="card" aria-labelledby="sources-title"><span class="badge">Official sources</span><h2 id="sources-title">Sources &amp; credits</h2>
<p class="section-intro">Every mission fact and image on this page comes from an official NASA or STScI source. Image files are versioned in this repository (<code>assets/roman/SOURCES.md</code>) so the build stays offline and reproducible; nothing is hotlinked.</p>
<div class="fact-grid">
  <article class="fact"><span>Mission overview</span><strong><a href="https://science.nasa.gov/mission/roman-space-telescope/" target="_blank" rel="noopener">NASA Science — Roman Space Telescope</a></strong><small>Launch 30 August 2026 · 100× Hubble field of view · dark energy, exoplanets, astrophysics</small></article>
  <article class="fact"><span>First images</span><strong><a href="https://www.nasa.gov/news-release/nasa-releases-first-images-from-nancy-grace-roman-space-telescope/" target="_blank" rel="noopener">NASA release 26-101 (7 Dec 2026)</a></strong><small>Seven first-light fields · hero collage credit: NASA, Caltech/IPAC, STScI</small></article>
  <article class="fact"><span>Wide Field Instrument</span><strong><a href="https://science.nasa.gov/mission/roman-space-telescope/wide-field-instrument/" target="_blank" rel="noopener">300-megapixel infrared camera</a></strong><small>18 H4RG detectors · 0.281 deg² · 0.1″/pixel · 0.48–2.3 µm</small></article>
  <article class="fact"><span>Public archive</span><strong><a href="https://archive.stsci.edu/missions-and-data/roman" target="_blank" rel="noopener">STScI / MAST — Roman</a></strong><small>All Roman data public immediately via MAST · <a href="https://roman-docs.stsci.edu/data-handbook-home/accessing-wfi-data/the-roman-archive-in-mast" target="_blank" rel="noopener">archive handbook</a></small></article>
  <article class="fact"><span>Mission log</span><strong><a href="https://science.nasa.gov/blogs/roman/" target="_blank" rel="noopener">Roman blog</a></strong><small>L2 arrival 11 Dec 2026 · coronagraph key goal 22 Dec 2026</small></article>
  <article class="fact"><span>Ephemerides</span><strong>SkyBoT (IMCCE)</strong><small>Minor Planet Center / JPL catalogues via the IMCCE SkyBoT cone search — Report 04</small></article>
</div></section>
<p class="foot">Roman Watch · Open Roman Observatory (OAR-24/7) · Static snapshot refreshed by the Pages workflow (synthetic by default; live STScI/MAST only when the build requests it) · <a href="docs/">Documentation</a> · <a href="https://github.com/404thedarkmatters/open-roman-observatory">Source repository</a></p>
</main>
<script>
const byId = id => document.getElementById(id);
const statusEl = byId('status');
const stageLabel = value => String(value || 'unknown').replaceAll('_', ' ');
const percent = value => typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : '—';
const num = (value, digits=2) => typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—';
const barWidth = value => typeof value === 'number' && Number.isFinite(value) ? `${Math.max(0, Math.min(100, value * 100))}%` : '0%';
const tabNames = ['project', 'missions', 'images'];
const subtabNames = ['telescope', 'solar', 'vigilante', 'time-domain'];
const selectTab = name => {
  tabNames.forEach(key => {
    const btn = byId(`tab-${key}`);
    const panel = byId(`panel-${key}`);
    const active = key === name;
    if (btn) btn.setAttribute('aria-selected', active ? 'true' : 'false');
    if (panel) panel.hidden = !active;
  });
};
const selectSubtab = name => {
  subtabNames.forEach(key => {
    const btn = byId(`subtab-${key}`);
    const panel = byId(`subpanel-${key}`);
    const active = key === name;
    if (btn) btn.setAttribute('aria-selected', active ? 'true' : 'false');
    if (panel) panel.hidden = !active;
  });
};
const routeForHash = hash => {
  const target = (hash || '').replace(/^#/, '');
  if (['analysis-title', 'telescope-analysis'].includes(target)) return ['images', 'telescope'];
  if (['solar-system-title', 'solar-system-scans'].includes(target)) return ['images', 'solar'];
  if (['vigilante-title', 'vigilante-triage', 'vigilante-finders'].includes(target)) return ['images', 'vigilante'];
  if (['time-domain-title', 'time-domain-candidates', 'time-domain-lightcurves'].includes(target)) return ['images', 'time-domain'];
  if (target === 'image-reports' || target === 'image-reports-title') return ['images', null];
  if (['scan-report', 'report-title', 'obs-title', 'timeline-title', 'checks-title', 'stats-title'].includes(target)) return ['missions', null];
  if (['missions', 'missions-title'].includes(target)) return ['missions', null];
  return ['project', null];
};
const applyRoute = () => {
  const [tab, subtab] = routeForHash(window.location.hash);
  selectTab(tab);
  if (subtab) selectSubtab(subtab);
};
document.querySelectorAll('[data-tab]').forEach(btn => {
  btn.addEventListener('click', () => { selectTab(btn.getAttribute('data-tab')); });
});
document.querySelectorAll('[data-subtab]').forEach(btn => {
  btn.addEventListener('click', () => { selectSubtab(btn.getAttribute('data-subtab')); });
});
document.querySelectorAll('[data-tab-link]').forEach(link => {
  link.addEventListener('click', () => { selectTab(link.getAttribute('data-tab-link')); });
});
document.querySelectorAll('[data-td-target]').forEach(link => {
  link.addEventListener('click', event => {
    event.preventDefault();
    document.querySelectorAll('.td-nav a').forEach(a => a.classList.remove('active'));
    link.classList.add('active');
    const target = byId(link.getAttribute('data-td-target'));
    if (target) target.scrollIntoView({behavior: 'smooth', block: 'start'});
  });
});
document.querySelectorAll('.tabs [role="tab"], .subtabs [role="tab"]').forEach(btn => {
  btn.addEventListener('keydown', event => {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    const list = [...btn.parentElement.querySelectorAll('[role="tab"]')];
    const index = list.indexOf(btn);
    const next = list[(index + (event.key === 'ArrowRight' ? 1 : -1) + list.length) % list.length];
    if (next) next.focus();
  });
});
window.addEventListener('hashchange', applyRoute);
applyRoute();
fetch('status.json', {cache: 'no-store'}).then(response => { if (!response.ok) throw new Error('Status payload unavailable'); return response.json(); }).then(data => {
  const event = data.event || {};
  const stats = event.statistical_guarantees || {};
  const report = data.report || {};
  const stages = Array.isArray(data.stages) ? data.stages : [];
  const checks = Array.isArray(event.artifact_checks) ? event.artifact_checks : [];
  const completed = stages.filter(stage => stage.executed === true).length;
  const declaredSourceMode = String(data.source_mode || event.source_mode || '').toLowerCase();
  const synthetic = declaredSourceMode === 'synthetic';
  const calibrated = stats.calibration_status === 'calibrated';
  const level = String(event.verification_level || 'Unknown');
  const snr = stats.snr_local;
  byId('page-state').textContent = 'PAGE ONLINE';
  // Verdict hero
  byId('report-verdict').textContent = data.vetoed ? 'VETOED' : data.candidate_detected ? 'PROVISIONAL FLAG' : 'NO CANDIDATE';
  byId('report-verdict-detail').textContent = data.vetoed ? 'Vetoed by deterministic checks — not a detection' : data.candidate_detected ? 'Screened signal only — not a validated detection' : 'Nothing passed the prototype screen';
  // Per-report traffic-light flags (green/yellow/red), loaded automatically
  // from the Roman pipeline payload in report_flags; the Roman flag falls
  // back to deriving from the payload's own candidate/veto fields.
  const reportFlags = data.report_flags || {};
  const renderFlag = (id, flag, fallbackLevel, fallbackText) => {
    const el = byId(id);
    const lvl = flag && ['green', 'yellow', 'red'].includes(flag.level) ? flag.level : fallbackLevel;
    el.className = `vig-flag ${lvl}`;
    el.textContent = flag && flag.label ? `${flag.label} — ${flag.meaning || ''}` : fallbackText;
  };
  const romanFlag = reportFlags.roman_scan || {};
  if (romanFlag.level) {
    renderFlag('roman-flag', romanFlag, 'yellow', 'Report flag unavailable.');
  } else if (data.vetoed || !data.candidate_detected) {
    renderFlag('roman-flag', {label: 'GREEN — no novelty / no discovery', meaning: 'Roman scan analysed the area and found no new object.'}, 'green', '');
  } else {
    renderFlag('roman-flag', {label: 'YELLOW — detected with doubts', meaning: 'Provisional candidate needs reanalysis/confirmation; not a validated discovery.'}, 'yellow', '');
  }
  renderFlag('telescope-flag', reportFlags.telescope_analysis || {}, 'yellow', 'Report flag unavailable.');
  renderFlag('solar-flag', reportFlags.solar_system_scans || {}, 'yellow', 'Report flag unavailable.');
  byId('verification-level').textContent = level;
  byId('verification-detail').textContent = `${stats.calibration_status || 'calibration unavailable'} · independent review required`;
  byId('snr-local').textContent = num(snr);
  byId('stages-done').textContent = stages.length ? `${completed} / ${stages.length}` : '—';
  byId('stages-done-detail').textContent = stages.length ? `${stages.length - completed} skipped — see timeline` : 'No stage records in payload';
  byId('report-heading').textContent = report.title || 'Scan report';
  byId('report-summary').textContent = report.summary || 'No report summary supplied in this payload.';
  byId('updated-at').textContent = data.generated_at || event.timestamp_utc || 'Timestamp unavailable';
  byId('event-id-short').textContent = String(report.event_id || event.event_id || '—').slice(0, 12) + '…';
  byId('signature-state').textContent = data.signature_valid === true ? 'valid ✓' : data.signature_valid === false ? 'INVALID' : 'unknown';
  const fixture = data.fixture || event.fixture_provenance || {};
  byId('fixture-info').textContent = fixture.fixture_sha256 ? `Fixture ${fixture.generator_version || 'unknown version'} · seed ${fixture.seed ?? 'unknown'} · sha256 ${fixture.fixture_sha256}` : 'Fixture provenance unavailable in this payload.';
  // Observation facts
  const coords = event.sky_coords || {};
  byId('fact-instrument').textContent = event.instrument || '—';
  byId('fact-mode').textContent = event.mode ? `Mode: ${event.mode}` : 'Mode pending';
  byId('fact-coords').textContent = (typeof coords.ra_deg === 'number' && typeof coords.dec_deg === 'number') ? `RA ${coords.ra_deg}° · Dec ${coords.dec_deg}°` : '—';
  byId('fact-coords-detail').textContent = coords.wcs_version ? `WCS ${coords.wcs_version} · positional error ${coords.pos_err_arcsec ?? '—'}″` : 'WCS pending';
  byId('fact-time').textContent = event.timestamp_utc || '—';
  byId('fact-epoch').textContent = typeof event.epoch_mjd === 'number' ? `Epoch MJD ${event.epoch_mjd}` : 'Epoch pending';
  byId('fact-survey').textContent = event.survey_id || '—';
  byId('fact-product').textContent = event.mast_product_id || '—';
  byId('fact-detector').textContent = event.detector_id != null ? `Detector ${event.detector_id}` : '—';
  const mastSrc = ((data.data_sources || {}).roman_telescope || {}).mast || {};
  const mastProduct = mastSrc.product || {};
  byId('source-mode').textContent = synthetic ? 'SYNTHETIC' : declaredSourceMode === 'live' ? 'LIVE · STScI/MAST' : declaredSourceMode === 'archive' ? 'ARCHIVE · STScI/MAST' : 'SOURCE UNVERIFIED';
  byId('source-detail').textContent = synthetic ? 'Deterministic fixture · no live telescope feed' : mastProduct.product_id ? `MAST ${mastProduct.product_id} · origin ${mastProduct.origin || 'STSCI'} · pixels ${mastProduct.pixel_analysis || 'unknown'}` : declaredSourceMode ? 'Declared source mode; verify provenance before operational use' : 'No declared source mode; check provenance before operational use';
  if (!synthetic && declaredSourceMode) {
    const notice = byId('source-notice');
    if (notice) notice.textContent = mastProduct.product_id ? `Live Roman data (STScI/MAST): product ${mastProduct.product_id} · origin ${mastProduct.origin || 'STSCI'} · detector ${mastProduct.detector_id ?? 'unknown'} · pixel analysis ${mastProduct.pixel_analysis || 'unknown'}. Loaded automatically at build time by oar.mast_loader; see data_sources in the raw payload. A provisional screen is not a validated detection. Report 05 remains on its seeded simulated sequence unless a real MAST sequence is explicitly requested.` : 'Live Roman data (STScI/MAST) loaded automatically at build time by oar.mast_loader; see data_sources in the raw payload. Report 05 remains on its seeded simulated sequence unless a real MAST sequence is explicitly requested.';
  }
  // Stage timeline
  byId('stage-summary').textContent = stages.length ? `${completed} executed · ${stages.length - completed} skipped · in execution order` : 'No stage records found';
  byId('stage-list').replaceChildren(...stages.map(stage => {
    const item = document.createElement('li');
    item.className = stage.executed ? '' : 'skipped';
    const head = document.createElement('div'); head.className = 'tl-head';
    const name = document.createElement('strong'); name.textContent = stageLabel(stage.stage);
    const right = document.createElement('span');
    const state = document.createElement('span'); state.className = 'tl-state'; state.textContent = stage.executed ? 'Executed' : 'Skipped';
    const time = document.createElement('span'); time.className = 'tl-time'; time.textContent = typeof stage.elapsed_proxy_ms === 'number' ? `${stage.elapsed_proxy_ms} ms (proxy)` : '';
    right.append(state, document.createTextNode(' · '), time);
    head.append(name, right); item.append(head);
    const note = document.createElement('p'); note.textContent = stage.note || 'No stage detail supplied'; item.append(note);
    return item;
  }));
  // Evidence checks
  const checkList = byId('check-list');
  if (checks.length) {
    checkList.replaceChildren(...checks.map(check => {
      const card = document.createElement('article'); card.className = 'check';
      if (String(check.decision || '').toUpperCase() !== 'PASS') card.classList.add('failed');
      const decision = document.createElement('div'); decision.className = 'decision'; decision.textContent = check.decision || '—';
      const title = document.createElement('h3'); title.textContent = stageLabel(check.name);
      const detail = document.createElement('p'); detail.textContent = check.detail || 'No detail supplied';
      const value = document.createElement('div'); value.className = 'value';
      value.textContent = typeof check.measured_value === 'number' ? `Measured: ${check.measured_value}` : `Measured: ${String(check.measured_value ?? '—')}`;
      card.append(decision, title, detail, value);
      return card;
    }));
  } else {
    checkList.textContent = 'No artifact checks supplied in this payload.';
  }
  // Statistics
  const objectProbability = stats.object_probability;
  const hasObjectProbability = calibrated && typeof objectProbability === 'number' && Number.isFinite(objectProbability) && objectProbability >= 0 && objectProbability <= 1;
  byId('candidate-probability').textContent = hasObjectProbability ? percent(objectProbability) : 'N/A';
  byId('probability-detail').textContent = hasObjectProbability ? 'Calibrated object-level probability supplied by status payload' : 'No calibrated object-level probability supplied';
  byId('fdr-q').textContent = percent(stats.global_fdr_q);
  byId('fdr-detail').textContent = calibrated ? 'Global false-discovery-rate q-value · not object probability' : 'Uncalibrated sentinel · not object probability';
  byId('fdr-bar').style.width = barWidth(stats.global_fdr_q);
  byId('conformal-p').textContent = percent(stats.conformal_p_value);
  byId('conformal-detail').textContent = calibrated ? 'Conformal p-value · not object probability' : 'Uncalibrated sentinel · not object probability';
  byId('conformal-bar').style.width = barWidth(stats.conformal_p_value);
  byId('drift-score').textContent = num(stats.drift_score, 3);
  const bayes = stats.bayes_factor_vs_null;
  byId('bayes-factor').textContent = typeof bayes === 'number' && Number.isFinite(bayes) ? String(bayes) : '—';
  byId('bayes-detail').textContent = typeof bayes === 'number' && Number.isFinite(bayes) && bayes > 0 ? 'Model comparison supplied by payload' : 'No calibrated model comparison supplied';
  byId('candidate-state').textContent = data.vetoed ? 'VETOED' : data.candidate_detected ? 'PROVISIONAL FLAG' : 'NO CANDIDATE';
  byId('candidate-detail').textContent = 'Not a validated scientific detection';
  // Telescope image analysis: originals next to annotated copies + measurements
  // Study chart: bars scaled to the largest shown value, built only from
  // numeric payload fields; degenerate cases (threshold 0) are labelled, not hidden.
  const studyChart = entry => {
    const wrap = document.createElement('div'); wrap.className = 'study-chart';
    const heading = document.createElement('h4'); heading.textContent = 'Study chart — measured pixels';
    wrap.append(heading);
    const region = Array.isArray(entry.brightest_regions) && entry.brightest_regions.length ? entry.brightest_regions[0] : {};
    const rows = [
      ['Background median', entry.background_median_dn, false],
      ['Detection threshold', entry.detection_threshold_dn, false],
      ['Peak (smoothed)', entry.peak_smoothed_dn, true],
      ['Brightest region mean', region.mean_smoothed_dn, true],
    ].filter(row => typeof row[1] === 'number' && Number.isFinite(row[1]));
    const scale = Math.max(1, ...rows.map(row => row[1]));
    rows.forEach(([label, value, warm]) => {
      const row = document.createElement('div'); row.className = 'chart-row';
      const name = document.createElement('span'); name.textContent = label;
      const track = document.createElement('div'); track.className = 'chart-track';
      const fill = document.createElement('i'); fill.className = warm ? 'chart-fill warm' : 'chart-fill';
      fill.style.width = `${Math.max(0, Math.min(100, (value / scale) * 100))}%`;
      track.append(fill);
      const val = document.createElement('strong'); val.textContent = `${num(value)} DN`;
      row.append(name, track, val);
      wrap.append(row);
    });
    const note = document.createElement('p'); note.className = 'chart-note';
    const peak = entry.peak_position_px || {};
    const peakText = typeof peak.x === 'number' ? ` at (${peak.x}, ${peak.y})` : '';
    const snrText = typeof entry.peak_local_snr === 'number' ? ` Local peak SNR ${num(entry.peak_local_snr)}.` : '';
    const brightText = typeof entry.bright_pixel_fraction === 'number' ? ` Pixels above threshold: ${percent(entry.bright_pixel_fraction)}.` : '';
    const satText = typeof entry.saturated_pixel_fraction === 'number' ? ` Saturated: ${percent(entry.saturated_pixel_fraction)}.` : '';
    const madText = typeof entry.background_mad_sigma_dn === 'number' ? ` Background scatter (MAD σ) ${num(entry.background_mad_sigma_dn)} DN.` : '';
    note.textContent = `Analysis: peak ${num(entry.peak_smoothed_dn)} DN${peakText} against a median background of ${num(entry.background_median_dn)} DN.${madText} Detection threshold (median + 5σ) is ${num(entry.detection_threshold_dn)} DN.${entry.detection_threshold_dn === 0 ? ' A zero threshold means the published frame has a degenerate (flat) background, so threshold-based fractions are not meaningful for this image.' : ''}${snrText}${brightText}${satText} Bars share one scale (largest shown value = 100%).`;
    wrap.append(note);
    return wrap;
  };
  const telescopeImages = Array.isArray(data.telescope_images) ? data.telescope_images : [];
  const analysisGrid = byId('telescope-analysis');
  if (telescopeImages.length) {
    analysisGrid.replaceChildren(...telescopeImages.map(entry => {
      const card = document.createElement('article'); card.className = 'analysis-card';
      const head = document.createElement('div'); head.className = 'analysis-head';
      const origin = document.createElement('span');
      origin.className = entry.kind === 'real_telescope_image' ? 'origin-tag real' : 'origin-tag fixture';
      origin.textContent = entry.kind === 'real_telescope_image' ? 'Real telescope image' : 'Synthetic fixture plane';
      const title = document.createElement('h3'); title.textContent = entry.title || entry.image_id || 'Telescope image';
      const sub = document.createElement('p');
      sub.textContent = `${entry.telescope || ''} · ${entry.instrument || ''} · ${entry.credit || ''}`;
      head.append(origin, title, sub);
      const views = document.createElement('div'); views.className = 'analysis-views';
      const makeView = (src, caption) => {
        const figure = document.createElement('figure');
        const img = document.createElement('img');
        img.src = src; img.alt = caption; img.loading = 'lazy'; img.decoding = 'async';
        const cap = document.createElement('figcaption');
        const strong = document.createElement('strong'); strong.textContent = caption;
        cap.append(strong);
        figure.append(img, cap);
        return figure;
      };
      if (entry.image_url && entry.image_url !== entry.annotated_url) {
        views.append(makeView(entry.image_url, 'Original telescope image'));
      }
      views.append(makeView(entry.annotated_url, entry.kind === 'real_telescope_image' ? 'Annotated: red = brightest pixel · cyan = brightest regions' : 'Annotated: red box = screened candidate pixel'));
      const metrics = document.createElement('ul'); metrics.className = 'metric-list';
      const metricItems = (Array.isArray(entry.metrics) ? entry.metrics : []).map(metric => {
        const item = document.createElement('li');
        const label = document.createElement('span'); label.textContent = metric.label || '';
        const value = document.createElement('strong'); value.textContent = metric.value || '';
        item.append(label, value);
        return item;
      });
      metrics.replaceChildren(...metricItems);
      const foot = document.createElement('p'); foot.className = 'analysis-foot';
      foot.textContent = `Method: ${entry.method || '—'} ${entry.limitations || ''}`;
      if (entry.file_sha256) {
        const sha = document.createElement('code'); sha.textContent = ` SHA-256 ${entry.file_sha256}`;
        foot.append(sha);
      }
      if (entry.source_url) {
        const link = document.createElement('a');
        link.href = entry.source_url; link.target = '_blank'; link.rel = 'noopener';
        link.textContent = 'NASA image source';
        foot.append(document.createTextNode(' · '), link);
      }
      card.append(head, views, studyChart(entry), metrics, foot);
      return card;
    }));
  } else {
    analysisGrid.textContent = 'No telescope image analysis supplied in this payload.';
  }
  // Solar System sequential zone scans: "<zone> scan + 001" in heliocentric order
  const solarScans = Array.isArray(data.solar_system_scans) ? data.solar_system_scans : [];
  const solarGrid = byId('solar-system-scans');
  if (solarScans.length) {
    const ordered = [...solarScans].sort((a, b) => (a.scan_number || 0) - (b.scan_number || 0));
    solarGrid.replaceChildren(...ordered.map(entry => {
      const card = document.createElement('article'); card.className = 'analysis-card';
      const head = document.createElement('div'); head.className = 'analysis-head';
      const label = document.createElement('span'); label.className = 'origin-tag real scan-label';
      label.textContent = entry.scan_label || `${entry.zone_name || 'Zone'} scan + ${String(entry.scan_number || 0).padStart(3, '0')}`;
      const title = document.createElement('h3'); title.textContent = entry.title || entry.zone_name || 'Solar System zone';
      const sub = document.createElement('p');
      sub.textContent = `${entry.zone_name || ''} · ${entry.telescope || ''} · ${entry.instrument || ''} · ${entry.credit || ''}`;
      head.append(label, title, sub);
      const views = document.createElement('div'); views.className = 'analysis-views';
      const makeView = (src, caption) => {
        const figure = document.createElement('figure');
        const img = document.createElement('img');
        img.src = src; img.alt = caption; img.loading = 'lazy'; img.decoding = 'async';
        const cap = document.createElement('figcaption');
        const strong = document.createElement('strong'); strong.textContent = caption;
        cap.append(strong);
        figure.append(img, cap);
        return figure;
      };
      if (entry.image_url && entry.image_url !== entry.annotated_url) {
        views.append(makeView(entry.image_url, 'Original spacecraft image'));
      }
      views.append(makeView(entry.annotated_url, 'Annotated: red = brightest pixel · cyan = brightest regions'));
      const metrics = document.createElement('ul'); metrics.className = 'metric-list';
      const metricItems = (Array.isArray(entry.metrics) ? entry.metrics : []).map(metric => {
        const item = document.createElement('li');
        const mLabel = document.createElement('span'); mLabel.textContent = metric.label || '';
        const mValue = document.createElement('strong'); mValue.textContent = metric.value || '';
        item.append(mLabel, mValue);
        return item;
      });
      metrics.replaceChildren(...metricItems);
      const foot = document.createElement('p'); foot.className = 'analysis-foot';
      foot.textContent = `Method: ${entry.method || '—'} ${entry.limitations || ''}`;
      if (entry.file_sha256) {
        const sha = document.createElement('code'); sha.textContent = ` SHA-256 ${entry.file_sha256}`;
        foot.append(sha);
      }
      if (entry.source_url) {
        const link = document.createElement('a');
        link.href = entry.source_url; link.target = '_blank'; link.rel = 'noopener';
        link.textContent = 'NASA image source';
        foot.append(document.createTextNode(' · '), link);
      }
      card.append(head, views, studyChart(entry), metrics, foot);
      return card;
    }));
  } else {
    solarGrid.textContent = 'No Solar System zone scans supplied in this payload.';
  }
  // Solar System vigilante instrument: catalog triage + detection cross-match
  const vigilante = data.vigilante || null;
  const vigState = byId('vigilante-state');
  // Shared table builder (used by the vigilante and time-domain reports).
  const makeTable = (rows, cols) => {
    const wrap = document.createElement('div');
    const table = document.createElement('table');
    const thead = document.createElement('thead');
    const headRow = document.createElement('tr');
    cols.forEach(col => {
      const th = document.createElement('th'); th.textContent = col.label; headRow.append(th);
    });
    thead.append(headRow);
    const tbody = document.createElement('tbody');
    rows.forEach(row => {
      const tr = document.createElement('tr');
      cols.forEach(col => {
        const td = document.createElement('td');
        td.textContent = col.value(row);
        tr.append(td);
      });
      tbody.append(tr);
    });
    table.append(thead, tbody);
    wrap.append(table);
    return wrap;
  };
  if (vigilante) {
    const summary = vigilante.search_summary || {};
    const triage = Array.isArray(vigilante.catalog_tno_triage) ? vigilante.catalog_tno_triage : [];
    const crossmatch = Array.isArray(vigilante.crossmatch) ? vigilante.crossmatch : [];
    const counts = vigilante.counts || {};
    vigState.textContent = vigilante.state === 'user_table_received'
      ? 'Sources cross-matched against the SkyBoT/MPC ephemerides — every entry classified below.'
      : 'Catalogue sky-watch: every catalogued trans-Neptunian object in the cone is listed from SkyBoT/MPC ephemerides — no detection is claimed beyond the catalogues, and nothing is invented.';
    byId('vig-region').textContent = `RA ${summary.region_ra_j2000 || '—'} · Dec ${summary.region_dec_j2000 || '—'}`;
    byId('vig-region-detail').textContent = `Radius ${summary.radius_deg ?? '—'}° · ${summary.catalog_source || 'SkyBoT/MPC'}`;
    byId('vig-dates').textContent = Array.isArray(summary.dates) ? summary.dates.join(' · ') : '—';
    byId('vig-dates-detail').textContent = `Observer ${summary.observer || '—'} · V ≤ ${summary.mag_limit ?? '—'} · focus ${summary.focus || '—'}`;
    byId('vig-tno-count').textContent = String(triage.length);
    byId('vig-det-count').textContent = vigilante.state === 'user_table_received' ? String(crossmatch.length) : 'catalogue only';
    byId('vig-det-detail').textContent = vigilante.state === 'user_table_received'
      ? `(a) catalogued ${counts.catalogued_a ?? 0} · (c) candidate ${counts.candidate_c ?? 0} · indeterminate ${counts.indeterminate ?? 0}`
      : 'No new source claimed — catalogue positions only';
    const triageBox = byId('vigilante-triage');
    if (triage.length) {
      triageBox.replaceChildren(makeTable(triage, [
        {label: 'Object (catalogued)', value: r => `${r.name || '—'} · ${r.classification || ''}`},
        {label: 'Class', value: r => String(r.class || '—')},
        {label: 'Epoch (UTC)', value: r => String(r.date || '—')},
        {label: 'RA / Dec J2000', value: r => `${r.ra_hms || '—'} / ${r.dec_dms || '—'}`},
        {label: 'Motion ″/h · ″/day (PA)', value: r => `${r.rate_arcsec_h ?? '—'} · ${r.rate_arcsec_day ?? '—'} (PA ${r.pa_deg ?? '—'}°)`},
        {label: 'V mag · Δ (AU)', value: r => `${r.vmag ?? '—'} · ${r.dg_ua ?? '—'}`},
        {label: 'Catalog check', value: r => `match — ${r.name || ''}`},
        {label: 'Hypothesis', value: r => String(r.hypothesis || '—')},
        {label: 'Priority', value: r => String(r.priority || '—')},
      ]));
    } else {
      triageBox.textContent = 'No catalogued TNO/KBO found in the cone at this magnitude limit.';
    }
    if (crossmatch.length) {
      const detBox = document.createElement('div');
      detBox.className = 'vig-table';
      const heading = document.createElement('h3');
      heading.textContent = 'Cross-match classification — sources vs catalogue';
      detBox.append(heading, makeTable(crossmatch, [
        {label: 'Det. ID', value: r => String(r.det_id || '—')},
        {label: 'Epoch (UTC)', value: r => String(r.date_utc || '—')},
        {label: 'RA / Dec', value: r => `${r.ra_hms || '—'} / ${r.dec_dms || '—'}`},
        {label: 'Mag', value: r => `${r.mag ?? '—'} ${r.filter || ''}`},
        {label: 'Catalog check', value: r => r.match ? `match ${r.match} (${r.separation_arcsec ?? '—'}″)` : `no match (nearest ${r.nearest || '—'})`},
        {label: 'Motion ″/h (PA)', value: r => r.tracklet_rate_arcsec_h != null ? `${r.tracklet_rate_arcsec_h} (PA ${r.tracklet_pa_deg ?? '—'}°)` : '—'},
        {label: 'Hypothesis', value: r => String(r.hypothesis || r.classification || '—')},
        {label: 'Priority', value: r => String(r.priority || '—')},
      ]));
      triageBox.append(detBox);
    }
    const tests = Array.isArray(vigilante.rejection_tests) ? vigilante.rejection_tests : [];
    const testsBox = byId('vigilante-tests');
    if (tests.length) {
      testsBox.replaceChildren(...tests.map(test => {
        const card = document.createElement('article'); card.className = 'check';
        const status = document.createElement('div'); status.className = 'decision';
        status.textContent = String(test.status || '—').replaceAll('_', ' ');
        const title = document.createElement('h3'); title.textContent = test.test || 'Test';
        const detail = document.createElement('p'); detail.textContent = test.detail || '';
        card.append(status, title, detail);
        return card;
      }));
    } else {
      testsBox.textContent = 'No rejection tests supplied.';
    }
    const follow = vigilante.follow_up || {};
    const followNeeds = Array.isArray(follow.mpc_submission_needs) ? follow.mpc_submission_needs.join('; ') : '';
    byId('vigilante-followup').textContent = `${follow.best_window || ''} MPC/ADES data needed: ${followNeeds}${follow.awaiting ? ' Note: ' + follow.awaiting : ''}`;
    const finders = Array.isArray(vigilante.finder_charts) ? vigilante.finder_charts : [];
    const finderBox = byId('vigilante-finders');
    if (finders.length) {
      finderBox.replaceChildren(...finders.map(chart => {
        const figure = document.createElement('figure');
        const img = document.createElement('img');
        img.src = chart.image_url; img.alt = chart.caption || 'Finder chart'; img.loading = 'lazy'; img.decoding = 'async';
        const cap = document.createElement('figcaption');
        const strong = document.createElement('strong'); strong.textContent = chart.caption || chart.date || '';
        cap.append(strong);
        figure.append(img, cap);
        return figure;
      }));
    } else {
      finderBox.textContent = 'No finder charts supplied in this payload.';
    }
    const flag = vigilante.report_flag || {};
    const flagEl = byId('vigilante-flag');
    const flagLevel = ['green', 'yellow', 'red'].includes(flag.level) ? flag.level : 'yellow';
    flagEl.className = `vig-flag ${flagLevel}`;
    flagEl.textContent = flag.label ? `${flag.label} — ${flag.meaning || ''}` : 'Report flag unavailable.';
    byId('vigilante-meta').textContent = `Sky-watch instrument ${vigilante.instrument || 'oar-vigilante'} ${vigilante.instrument_version || ''} · catalogue tolerance ${vigilante.tolerance_arcsec ?? '—'}″ · ${vigilante.limitations || ''}`;
  } else {
    vigState.textContent = 'No sky-watch field report supplied in this payload.';
  }
  // Time-domain sequence pipeline: alignment, difference imaging,
  // anomaly candidates (fixed brightening / linear / accelerating),
  // subtraction GIF and light curves.
  const td = data.time_domain || null;
  const tdState = byId('time-domain-state');
  if (td) {
    const tdCounts = td.counts || {};
    const tdNoise = (td.stages || {}).noise_filter || {};
    tdState.textContent = td.source === 'live_metadata_only'
      ? 'Real MAST repeated-field metadata loaded; pixel stages run on the seeded simulated sequence until FITS products are explicitly downloaded.'
      : 'Seeded simulated sequence: every candidate below is measured by the same five stages that run on real MAST sequences — recovery against planted truth is exact, and no discovery is claimed.';
    byId('td-frames').textContent = String(tdCounts.tracklets != null ? (td.sequence || {}).n_frames ?? '—' : '—');
    byId('td-frames-detail').textContent = `${td.sequence ? td.sequence.n_frames : '—'} epochs · ${td.sequence && td.sequence.shape_px ? td.sequence.shape_px.join('×') : '—'} px · ${(td.stages || {}).alignment ? (td.stages.alignment.method || '').split(' ')[0] : '—'}`;
    byId('td-raw').textContent = String(tdCounts.raw_detections ?? '—');
    byId('td-raw-detail').textContent = `kept ${tdCounts.kept_detections ?? '—'} after filtering`;
    byId('td-vetoed').textContent = String((tdNoise.cosmic_rays_vetoed || 0) + (tdNoise.hot_pixels_vetoed || 0) + (tdNoise.repeated_residuals_vetoed || 0));
    byId('td-vetoed-detail').textContent = `CR ${tdNoise.cosmic_rays_vetoed ?? '—'} · hot ${tdNoise.hot_pixels_vetoed ?? '—'} · residuals ${tdNoise.repeated_residuals_vetoed ?? '—'}`;
    byId('td-candidates').textContent = String(tdCounts.candidates ?? '—');
    byId('td-candidates-detail').textContent = `fixed ${tdCounts.fixed_brightening ?? 0} · linear ${tdCounts.linear_movers ?? 0} · accelerating ${tdCounts.accelerating_movers ?? 0}`;
    const gifEl = byId('td-gif');
    if (td.difference_gif) { gifEl.src = td.difference_gif; } else { gifEl.removeAttribute('src'); }
    const tdDash = td.dashboard || {};
    const tdParams = tdDash.parameters || {};
    const tdEpochs = tdDash.epochs || {};
    byId('td-target').textContent = tdDash.target_name || '—';
    byId('td-target-detail').textContent = tdDash.field_label ? `field ${tdDash.field_label} · ${(td.sequence || {}).shape_px ? (td.sequence.shape_px.join('×') + ' px') : '—'}` : '—';
    byId('td-epochs').textContent = `${tdEpochs.n_frames ?? (td.sequence || {}).n_frames ?? '—'} frames`;
    byId('td-epochs-detail').textContent = `MJD ${tdEpochs.first_mjd ?? '—'} → ${tdEpochs.last_mjd ?? '—'} · cadence ${tdEpochs.cadence_days ?? '—'} d`;
    byId('td-param-alignment').textContent = tdParams.alignment || '—';
    byId('td-param-subtraction').textContent = tdParams.subtraction || '—';
    byId('td-param-noise').textContent = tdParams.noise_filter || '—';
    byId('td-param-threshold').textContent = tdParams.detection_threshold_sigma != null ? `${tdParams.detection_threshold_sigma}σ` : '—';
    const tdLive = td.source === 'live_metadata_only';
    const tdStatusEl = byId('td-pipeline-status');
    tdStatusEl.textContent = tdLive ? 'Pipeline: Active · MAST metadata loaded' : 'Pipeline: Active · seeded simulated sequence';
    tdStatusEl.classList.toggle('live', tdLive);
    byId('td-dataset').textContent = tdLive ? 'Roman (MAST metadata) / STScI' : 'Roman (SIM) — seeded simulated sequence';
    byId('td-source-chip').textContent = `source: ${td.source || '—'}`;
    byId('td-compute').textContent = tdLive ? `MAST metadata · ${tdEpochs.n_frames ?? (td.sequence || {}).n_frames ?? '—'} epochs searched` : `Static snapshot · ${tdEpochs.n_frames ?? (td.sequence || {}).n_frames ?? '—'} frames processed at build time`;
    byId('td-health').textContent = `Source: ${td.source || '—'} · flag: ${(td.report_flag || {}).level || '—'}`;
    const refEl = byId('td-reference');
    if (td.reference_image) { refEl.src = td.reference_image; } else { refEl.removeAttribute('src'); }
    const annEl = byId('td-annotated');
    if (td.annotated_difference_image) { annEl.src = td.annotated_difference_image; } else { annEl.removeAttribute('src'); }
    byId('td-annotated-cap').textContent = `Difference image (annotated) — epoch frame ${tdDash.peak_difference_frame_index ?? '—'} · MJD ${tdDash.peak_difference_epoch_mjd ?? '—'}`;
    const tdCands = Array.isArray(td.candidates) ? td.candidates : [];
    const tdReal = tdCands.filter(c => c.classification !== 'artifact');
    byId('td-footbar-detail').textContent = `Processed at build time · ${tdEpochs.n_frames ?? (td.sequence || {}).n_frames ?? '—'} frames · raw ${tdCounts.raw_detections ?? '—'} → kept ${tdCounts.kept_detections ?? '—'} → ${tdReal.length} candidates`;
    const tdDailyLink = byId('td-daily-report-link');
    if (tdDailyLink && data.generated_at) {
      const tdDailyDate = String(data.generated_at).slice(0, 10);
      if (/^\\d{4}-\\d{2}-\\d{2}$/.test(tdDailyDate)) {
        tdDailyLink.href = `reports/daily_report_${tdDailyDate}.html`;
        tdDailyLink.textContent = `Daily report ${tdDailyDate} (automatic, from this payload) ↓`;
      }
    }
    byId('td-cand-heading').textContent = `3 · Detected anomalies (${tdReal.length} candidate${tdReal.length === 1 ? '' : 's'})`;
    const tdList = byId('td-candidate-list');
    const tdDetail = byId('td-detail-charts');
    const showTdCandidate = cand => {
      tdList.querySelectorAll('.td-cand-btn').forEach(b => b.classList.toggle('active', b.dataset.cid === cand.candidate_id));
      byId('td-detail-title').textContent = `${cand.candidate_id} · ${cand.classification} — light curve & trajectory`;
      const figs = [];
      const mkFig = (srcUrl, altText, captionText) => {
        if (!srcUrl) return;
        const figure = document.createElement('figure');
        const img = document.createElement('img');
        img.src = srcUrl; img.alt = altText; img.loading = 'lazy'; img.decoding = 'async';
        const cap = document.createElement('figcaption');
        const strong = document.createElement('strong'); strong.textContent = captionText;
        cap.append(strong);
        figure.append(img, cap);
        figs.push(figure);
      };
      mkFig(cand.light_curve_mjd_image, `Light curve vs MJD of ${cand.candidate_id}`, `${cand.candidate_id} — difference flux vs epoch MJD`);
      mkFig(cand.trajectory_image, `Trajectory of ${cand.candidate_id}`, `${cand.candidate_id} — trajectory (col vs row, pixels)`);
      mkFig(cand.light_curve_image, `Light curve of ${cand.candidate_id}`, `${cand.candidate_id} — difference flux vs frame`);
      tdDetail.replaceChildren(...(figs.length ? figs : [document.createTextNode('No charts supplied for this candidate.')]));
    };
    if (tdReal.length) {
      tdList.replaceChildren(...tdReal.map(cand => {
        const btn = document.createElement('button');
        btn.type = 'button'; btn.className = 'td-cand-btn'; btn.dataset.cid = cand.candidate_id;
        const cid = document.createElement('span'); cid.className = 'cid';
        cid.textContent = `${cand.candidate_id} · ${cand.classification}`;
        const badgeClass = cand.classification === 'fixed_brightening' ? 'fixed' : cand.classification === 'linear_mover' ? 'linear' : cand.classification === 'accelerating_mover' ? 'accelerating' : '';
        if (badgeClass) {
          const badge = document.createElement('span');
          badge.className = `td-badge ${badgeClass}`;
          badge.textContent = cand.classification.replaceAll('_', ' ');
          cid.append(badge);
        }
        const hyp = document.createElement('span'); hyp.className = 'hyp';
        const vel = Array.isArray(cand.velocity_px_per_day) ? cand.velocity_px_per_day.join(', ') : '—';
        const acc = Array.isArray(cand.acceleration_px_per_day2) ? cand.acceleration_px_per_day2.join(', ') : '—';
        hyp.textContent = `${cand.hypothesis || ''} · peak SNR ${cand.peak_snr ?? '—'} · v ${vel} px/day · a ${acc} px/day²`;
        btn.append(cid, hyp);
        btn.addEventListener('click', () => showTdCandidate(cand));
        return btn;
      }));
      showTdCandidate(tdReal[0]);
    } else {
      tdList.textContent = 'No candidate survived alignment, subtraction and noise filtering.';
      tdDetail.textContent = 'No candidate detail available.';
    }
    const tdBox = byId('time-domain-candidates');
    if (tdCands.length) {
      tdBox.replaceChildren(makeTable(tdCands, [
        {label: 'Candidate', value: r => `${r.candidate_id || '—'} · ${r.classification || ''}`},
        {label: 'Hypothesis', value: r => String(r.hypothesis || '—')},
        {label: 'Detections', value: r => String(r.n_detections ?? '—')},
        {label: 'Peak SNR', value: r => String(r.peak_snr ?? '—')},
        {label: 'Velocity px/day (row, col)', value: r => Array.isArray(r.velocity_px_per_day) ? r.velocity_px_per_day.join(', ') : '—'},
        {label: 'Acceleration px/day²', value: r => Array.isArray(r.acceleration_px_per_day2) ? r.acceleration_px_per_day2.join(', ') : '—'},
        {label: 'First position px', value: r => r.first_position_px ? `${num(r.first_position_px.row, 1)}, ${num(r.first_position_px.col, 1)}` : '—'},
      ]));
    } else {
      tdBox.textContent = 'No candidate survived alignment, subtraction and noise filtering.';
    }
    const lcBox = byId('time-domain-lightcurves');
    const lcCands = tdCands.filter(c => c.light_curve_image && c.classification !== 'artifact');
    if (lcCands.length) {
      lcBox.replaceChildren(...lcCands.map(cand => {
        const figure = document.createElement('figure');
        const img = document.createElement('img');
        img.src = cand.light_curve_image; img.alt = `Light curve of ${cand.candidate_id}`; img.loading = 'lazy'; img.decoding = 'async';
        const cap = document.createElement('figcaption');
        const strong = document.createElement('strong');
        strong.textContent = `${cand.candidate_id} · ${cand.classification} — difference flux vs frame`;
        cap.append(strong);
        figure.append(img, cap);
        return figure;
      }));
    } else {
      lcBox.textContent = 'No light curves supplied in this payload.';
    }
    const tdFlag = td.report_flag || {};
    const tdFlagEl = byId('time-domain-flag');
    const tdLevel = ['green', 'yellow', 'red'].includes(tdFlag.level) ? tdFlag.level : 'yellow';
    tdFlagEl.className = `vig-flag ${tdLevel}`;
    tdFlagEl.textContent = tdFlag.label ? `${tdFlag.label} — ${tdFlag.meaning || ''}` : 'Report flag unavailable.';
    byId('time-domain-meta').textContent = `Time-domain instrument ${td.instrument || 'oar-time-domain'} ${td.instrument_version || ''} · source ${td.source || '—'} · ${td.limitations || ''}`;
  } else {
    tdState.textContent = 'No time-domain pipeline report supplied in this payload.';
  }
  statusEl.textContent = JSON.stringify(data, null, 2);
}).catch(() => {
  byId('page-state').textContent = 'STATUS UNAVAILABLE';
  byId('page-state').classList.add('offline');
  byId('report-verdict').textContent = 'UNAVAILABLE';
  byId('report-verdict-detail').textContent = 'Could not load status.json';
  byId('report-summary').textContent = 'Synthetic status is temporarily unavailable.';
  byId('verification-level').textContent = '—';
  byId('snr-local').textContent = '—';
  byId('stages-done').textContent = '—';
  byId('source-mode').textContent = 'UNKNOWN';
  byId('source-detail').textContent = 'Unable to load status.json';
  byId('fact-instrument').textContent = '—';
  byId('fact-coords').textContent = '—';
  byId('fact-time').textContent = '—';
  byId('stage-summary').textContent = 'Pipeline details could not be loaded';
  byId('stage-list').textContent = 'Status payload unavailable.';
  byId('check-list').textContent = 'Status payload unavailable.';
  byId('candidate-probability').textContent = 'N/A';
  byId('probability-detail').textContent = 'No calibrated probability data available';
  byId('fdr-q').textContent = '—';
  byId('conformal-p').textContent = '—';
  byId('drift-score').textContent = '—';
  byId('candidate-state').textContent = 'Unavailable';
  byId('candidate-detail').textContent = 'No current payload';
  byId('telescope-analysis').textContent = 'Telescope image analysis unavailable.';
  byId('solar-system-scans').textContent = 'Solar System zone scans unavailable.';
  byId('vigilante-state').textContent = 'STATUS UNAVAILABLE — sky-watch field report could not load status.json.';
  byId('vigilante-triage').textContent = 'Status payload unavailable.';
  byId('vigilante-tests').textContent = 'Status payload unavailable.';
  byId('vigilante-followup').textContent = 'Status payload unavailable.';
  byId('vigilante-finders').textContent = 'Status payload unavailable.';
  byId('vig-region').textContent = '—';
  byId('vig-region-detail').textContent = 'Search summary unavailable';
  byId('vig-dates').textContent = '—';
  byId('vig-dates-detail').textContent = 'Observer / magnitude limit unavailable';
  byId('vig-tno-count').textContent = '—';
  byId('vig-det-count').textContent = '—';
  byId('vig-det-detail').textContent = 'Status payload unavailable.';
  byId('vigilante-meta').textContent = 'Instrument provenance unavailable.';
  byId('time-domain-state').textContent = 'STATUS UNAVAILABLE — time-domain report could not load status.json.';
  byId('time-domain-candidates').textContent = 'Status payload unavailable.';
  byId('time-domain-lightcurves').textContent = 'Status payload unavailable.';
  byId('td-frames').textContent = '—';
  byId('td-frames-detail').textContent = 'Sequence unavailable';
  byId('td-raw').textContent = '—';
  byId('td-raw-detail').textContent = 'Status payload unavailable.';
  byId('td-vetoed').textContent = '—';
  byId('td-vetoed-detail').textContent = 'Status payload unavailable.';
  byId('td-candidates').textContent = '—';
  byId('td-candidates-detail').textContent = 'Status payload unavailable.';
  byId('td-target').textContent = '—';
  byId('td-target-detail').textContent = 'Field unavailable';
  byId('td-epochs').textContent = '—';
  byId('td-epochs-detail').textContent = 'Sequence unavailable';
  byId('td-param-alignment').textContent = '—';
  byId('td-param-subtraction').textContent = '—';
  byId('td-param-noise').textContent = '—';
  byId('td-param-threshold').textContent = '—';
  byId('td-pipeline-status').textContent = 'Pipeline: STATUS UNAVAILABLE';
  byId('td-dataset').textContent = '—';
  byId('td-source-chip').textContent = 'source: —';
  byId('td-compute').textContent = 'Static snapshot · no live compute on this page';
  byId('td-health').textContent = 'Source: —';
  byId('td-footbar-detail').textContent = 'Build-time snapshot — see the raw payload for full provenance.';
  const tdDailyReset = byId('td-daily-report-link');
  if (tdDailyReset) { tdDailyReset.removeAttribute('href'); tdDailyReset.textContent = 'Daily report unavailable — status payload unavailable.'; }
  byId('td-candidate-list').textContent = 'Status payload unavailable.';
  byId('td-detail-charts').textContent = 'Status payload unavailable.';
  byId('td-detail-title').textContent = 'Candidate detail — light curve & trajectory';
  byId('td-cand-heading').textContent = '3 · Detected anomalies';
  byId('td-annotated-cap').textContent = 'Difference image (annotated)';
  byId('time-domain-meta').textContent = 'Instrument provenance unavailable.';
  byId('time-domain-flag').className = 'vig-flag yellow';
  byId('time-domain-flag').textContent = 'STATUS UNAVAILABLE — report flag unknown.';
  byId('vigilante-flag').className = 'vig-flag yellow';
  byId('vigilante-flag').textContent = 'STATUS UNAVAILABLE — report flag unknown.';
  byId('roman-flag').className = 'vig-flag yellow';
  byId('roman-flag').textContent = 'STATUS UNAVAILABLE — report flag unknown.';
  byId('telescope-flag').className = 'vig-flag yellow';
  byId('telescope-flag').textContent = 'STATUS UNAVAILABLE — report flag unknown.';
  byId('solar-flag').className = 'vig-flag yellow';
  byId('solar-flag').textContent = 'STATUS UNAVAILABLE — report flag unknown.';
  byId('signature-state').textContent = 'unknown';
  statusEl.textContent = 'Synthetic status is temporarily unavailable.';
});
</script></body></html>
"""


def _check(condition: bool, message: str) -> None:  # pragma: no cover - import guard
    if not condition:
        raise RuntimeError(message)


_check("status.json" in HOMEPAGE_HTML, "homepage must fetch status.json")
_check("Synthetic demonstration" in HOMEPAGE_HTML, "homepage must label synthetic data")
_check("Scan report" in HOMEPAGE_HTML, "homepage must show the telescope scan report")
_check("data.telescope_images" in HOMEPAGE_HTML, "homepage must render telescope image analysis from the payload")
_check("telescope-analysis" in HOMEPAGE_HTML, "homepage must include the telescope image viewer")
_check("data.solar_system_scans" in HOMEPAGE_HTML, "homepage must render Solar System zone scans from the payload")
_check("solar-system-scans" in HOMEPAGE_HTML, "homepage must include the Solar System scan viewer")
_check("scan + 001" in HOMEPAGE_HTML, "homepage must show the sequential zone scan numbering")
_check("data.vigilante" in HOMEPAGE_HTML, "homepage must render the sky-watch field report from the payload")
_check("vigilante-title" in HOMEPAGE_HTML, "homepage must include the sky-watch field section")
_check("catalog_tno_triage" in HOMEPAGE_HTML, "homepage must show the catalog TNO triage table")
_check("finder_charts" in HOMEPAGE_HTML, "homepage must show the sky-watch finder charts")
_check("vigilante-flag" in HOMEPAGE_HTML, "homepage must show the sky-watch report flag (green/yellow/red)")
_check("report_flag" in HOMEPAGE_HTML, "homepage must render the sky-watch traffic-light flag from the payload")
_check("roman-flag" in HOMEPAGE_HTML, "homepage must show the Roman scan report flag (green/yellow/red)")
_check("telescope-flag" in HOMEPAGE_HTML, "homepage must show the telescope analysis report flag")
_check("solar-flag" in HOMEPAGE_HTML, "homepage must show the Solar System scans report flag")
_check("report_flags" in HOMEPAGE_HTML, "homepage must render per-report flags loaded from the Roman payload")
_check("data_sources" in HOMEPAGE_HTML, "homepage must expose the automatic Roman data source provenance")
_check("analysed area with no novelty" in HOMEPAGE_HTML, "homepage must state the green flag semantics")
_check("needing reanalysis for confirmation" in HOMEPAGE_HTML, "homepage must state the yellow flag semantics")
_check("new object(s) detected, with detailed per-object analysis" in HOMEPAGE_HTML, "homepage must state the red flag semantics")
_check("assets/roman/roman-first-images-collage-hero.jpg" in HOMEPAGE_HTML, "homepage must show the official Roman first-images mission art")
_check('id="mission-title"' in HOMEPAGE_HTML, "homepage must include the mission front page")
_check("Report 01" in HOMEPAGE_HTML and "Report 04" in HOMEPAGE_HTML, "homepage must present the numbered report sequence")
_check("Objects &amp; suggested follow-up" not in HOMEPAGE_HTML, "out-of-scope standalone object gallery must stay removed")
_check("assets/astronomy/pillars-of-creation-nasa.jpg" not in HOMEPAGE_HTML, "out-of-scope standalone reference imagery must stay removed")
_check("Roman Watch" in HOMEPAGE_HTML and "Roman Watch · Open Roman Observatory" in HOMEPAGE_HTML, "homepage must carry the Roman Watch name/title")
_check("Real data need not be live to be real" in HOMEPAGE_HTML, "homepage must state that real published data need not be live")
_check("id=\"panel-project\"" in HOMEPAGE_HTML and "id=\"panel-missions\"" in HOMEPAGE_HTML and "id=\"panel-images\"" in HOMEPAGE_HTML, "homepage must include the three main tabs")
_check("id=\"subpanel-telescope\"" in HOMEPAGE_HTML and "id=\"subpanel-solar\"" in HOMEPAGE_HTML and "id=\"subpanel-vigilante\"" in HOMEPAGE_HTML and "id=\"subpanel-time-domain\"" in HOMEPAGE_HTML, "homepage must include the image-report subtabs")
_check("data.time_domain" in HOMEPAGE_HTML and "time-domain-title" in HOMEPAGE_HTML and "time-domain-flag" in HOMEPAGE_HTML, "homepage must render the time-domain pipeline report from the payload")
_check("difference_gif" in HOMEPAGE_HTML and "light_curve_image" in HOMEPAGE_HTML, "homepage must show the subtraction GIF and candidate light curves")
_check("studyChart" in HOMEPAGE_HTML and "background_median_dn" in HOMEPAGE_HTML and "peak_smoothed_dn" in HOMEPAGE_HTML, "homepage must build study charts from measured payload fields")
_check("selectTab" in HOMEPAGE_HTML and "selectSubtab" in HOMEPAGE_HTML, "homepage must wire tab switching in JavaScript")
_check("detection table" not in HOMEPAGE_HTML and "awaiting table" not in HOMEPAGE_HTML and "your detection" not in HOMEPAGE_HTML.lower(), "homepage must not imply a missing user detection table")
_check("official Roman web" in HOMEPAGE_HTML, "homepage must name the official Roman web as the report data source")

def _escape_html(text: str) -> str:
    """Escape untrusted text for HTML contexts (re-exported for tests/callers)."""
    return html.escape(text, quote=True)
