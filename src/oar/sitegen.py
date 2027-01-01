"""Static site generation for the OAR-24/7 Pages deployment.

Moved out of the GitHub Actions workflow (where it was inline shell/Python)
so homepage/docs rendering is importable and unit-tested: expected routes,
JSON handling, fallback behaviour, HTML escaping, and synthetic labelling.

The generated site is a static snapshot of the deterministic synthetic
fixture. It does not poll MAST or publish live telemetry.
"""
from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path
from typing import Any

from . import __version__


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
        "<title>OAR-24/7 documentation</title><style>\n"
        + _DOCS_CSS
        + "\n</style></head><body>"
        + '<header><a href="../">\u2190 OAR-24/7 status interface</a></header>'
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

HOMEPAGE_HTML = '<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">\n<meta name="description" content="Synthetic OAR observatory status, NASA/JWST reference images, and example astronomy follow-up suggestions.">\n<title>OAR-24/7 · Synthetic status</title><style>\n:root{color-scheme:dark;--bg:#0b1020;--panel:#151e30;--ink:#edf3ff;--muted:#aab6cc;--accent:#7db2ff;--ok:#75ddb0;--line:#2e3c56;--warn:#f4c978}\n*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at top,#172746,var(--bg) 58%);color:var(--ink);font:16px/1.6 system-ui,sans-serif;min-height:100vh}\nmain{max-width:1120px;margin:0 auto;padding:clamp(1.25rem,4vw,3.5rem) 1.25rem}.eyebrow{color:var(--ok);font-weight:700;letter-spacing:.12em;text-transform:uppercase;font-size:.78rem}\nh1{font-size:clamp(2.3rem,7vw,4.5rem);line-height:1.05;margin:.5rem 0}h2,h3{line-height:1.2}p{color:var(--muted)}nav{display:flex;gap:.75rem;flex-wrap:wrap;margin:1.25rem 0}\nnav a{color:var(--accent);text-decoration:none;border:1px solid #384864;border-radius:999px;padding:.55rem 1rem}.card{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:1.25rem;margin-top:1rem}\n.badge{display:inline-block;color:var(--ok);border:1px solid #3b8e70;border-radius:999px;padding:.15rem .65rem;font-size:.85rem}.ops-dashboard{margin-top:1.5rem;padding:clamp(1rem,3vw,1.5rem);border:1px solid #405579;border-radius:20px;background:linear-gradient(145deg,rgba(28,45,72,.96),rgba(17,26,43,.98));box-shadow:0 18px 60px #0003}\n.dashboard-head{display:flex;align-items:flex-start;justify-content:space-between;gap:1rem;flex-wrap:wrap}.dashboard-head h2{font-size:1.4rem;margin:.2rem 0}.dashboard-head p{margin:.25rem 0}.connection{display:inline-flex;align-items:center;gap:.5rem;border:1px solid #3b8e70;border-radius:999px;padding:.35rem .7rem;color:var(--ok);font-size:.86rem;font-weight:700}.connection::before{content:\'\';width:.55rem;height:.55rem;border-radius:50%;background:currentColor;box-shadow:0 0 12px currentColor}.connection.offline{color:#ff9b9b;border-color:#9a5555}\n.metric-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(185px,1fr));gap:.75rem;margin:1.1rem 0}.metric{min-width:0;padding:.9rem;background:#0b1020aa;border:1px solid #34435f;border-radius:12px}.metric span,.metric small{display:block;color:var(--muted)}.metric span{font-size:.78rem;text-transform:uppercase;letter-spacing:.08em}.metric strong{display:block;margin:.25rem 0;color:var(--ink);font-size:1.1rem;overflow-wrap:anywhere}.metric small{font-size:.78rem;line-height:1.4}.stage-head{display:flex;align-items:baseline;justify-content:space-between;gap:.7rem;flex-wrap:wrap}.stage-head h3{margin:.4rem 0}.stage-head p,.dashboard-footnote{font-size:.82rem;margin:.3rem 0}\n.stage-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:.55rem;margin-top:.7rem}.stage{padding:.65rem .75rem;background:#101827;border:1px solid #34435f;border-radius:10px}.stage-title{display:flex;align-items:center;justify-content:space-between;gap:.6rem;font-size:.85rem;font-weight:700}.stage-state{font-size:.68rem;letter-spacing:.05em;text-transform:uppercase;color:var(--ok)}.stage.skipped .stage-state{color:var(--warn)}.stage p{font-size:.76rem;line-height:1.4;margin:.35rem 0 0;overflow-wrap:anywhere}.badge,.connection,.stage-state{white-space:nowrap}\n.object-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:1rem;margin-top:1rem}.object-card{overflow:hidden;border:1px solid var(--line);border-radius:16px;background:#101827}.object-card figure{margin:0}.object-card img{display:block;width:100%;height:230px;object-fit:cover;background:#070b14}.object-copy{padding:1rem}.object-copy h3{margin:.2rem 0 .4rem}.object-type{color:var(--ok);font-size:.75rem;font-weight:700;letter-spacing:.08em;text-transform:uppercase}.object-copy p{margin:.55rem 0}.suggestion{border-left:3px solid var(--accent);padding-left:.75rem;color:var(--ink)!important}.probability{display:flex;justify-content:space-between;align-items:center;gap:.75rem;padding:.65rem .75rem;border:1px solid #6b572b;border-radius:10px;background:#342a1733}.probability strong{color:var(--warn)}.image-credit{padding:.65rem .9rem;color:var(--muted);font-size:.72rem;line-height:1.4;border-top:1px solid var(--line)}.image-credit a{color:var(--accent)}.section-intro{max-width:780px}.notice{padding:.8rem 1rem;border:1px solid #6b572b;border-radius:12px;color:#f6dfa8;background:#342a1733;font-size:.88rem}details summary{color:var(--accent);cursor:pointer}pre{overflow:auto;white-space:pre-wrap;word-break:break-word;color:#d4e0f7;background:#0b1020;padding:1rem;border-radius:10px}\n@media(max-width:560px){.metric-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.metric{padding:.7rem}.metric strong{font-size:.96rem}.stage-list,.object-grid{grid-template-columns:1fr}.object-card img{height:210px}}\n</style></head><body><main><header><div class="eyebrow">Open Roman Observatory · prototype</div><h1>OAR-24/7</h1>\n<p>Reproducible synthetic observatory status and project documentation.</p>\n          <p class="notice" role="note"><strong>Synthetic demonstration:</strong> status below is generated from a deterministic synthetic fixture. It is not live Roman telemetry and reports no validated detection.</p>\n<nav><a href="docs/">Project documentation</a><a href="https://github.com/404thedarkmatters/open-roman-observatory">Source repository</a></nav></header>\n<section class="ops-dashboard" aria-labelledby="dashboard-title"><div class="dashboard-head"><div><div class="eyebrow">Operational snapshot</div><h2 id="dashboard-title">Page &amp; pipeline dashboard</h2></div><span id="page-state" class="connection" role="status" aria-live="polite">Connecting…</span></div>\n<div class="metric-grid">\n  <article class="metric"><span>Data source</span><strong id="source-mode">Checking…</strong><small id="source-detail">Synthetic fixture status</small></article>\n  <article class="metric"><span>Pipeline progress</span><strong id="pipeline-state">Waiting for snapshot</strong><small id="verification-state">Verification level pending</small></article>\n  <article class="metric"><span>Candidate screen</span><strong id="candidate-state">Pending</strong><small id="candidate-detail">Prototype triage result</small></article>\n  <article class="metric"><span>Object probability</span><strong id="candidate-probability">N/A</strong><small id="probability-detail">No calibrated object-level probability supplied</small></article>\n  <article class="metric"><span>Global FDR q-value</span><strong id="fdr-q">—</strong><small id="fdr-detail">Statistical error-control metric, not object probability</small></article>\n  <article class="metric"><span>Conformal p-value</span><strong id="conformal-p">—</strong><small id="conformal-detail">Statistical calibration metric, not object probability</small></article>\n  <article class="metric"><span>Snapshot generated</span><strong id="updated-at">—</strong><small>Refreshes when the Pages workflow runs</small></article>\n</div>\n<div class="stage-head"><h3>Pipeline stages</h3><p id="stage-summary">Loading recorded stage results…</p></div><div id="stage-list" class="stage-list" aria-live="polite"></div>\n<p class="dashboard-footnote" id="fixture-info">Fixture provenance unavailable until the status payload loads.</p>\n          <p class="dashboard-footnote">Shows stages recorded by this synthetic run; not every named agent role is invoked on each run. This is a static snapshot, not live Roman telemetry.</p></section>\n<section class="card" aria-labelledby="objects-title"><span class="badge">Real reference imagery · JWST</span><h2 id="objects-title">Objects &amp; suggested follow-up</h2>\n<p class="section-intro">These NASA/JWST images show real astronomical objects and are included as reference examples. They are not Roman observations or detections produced by OAR. Suggestions are illustrative research directions, not automated observing commands.</p>\n<div class="notice"><strong>Probability caveat:</strong> the current OAR payload is synthetic and uncalibrated. Object-level probability is therefore <strong>not available (N/A)</strong>. The displayed q and p percentages are statistical diagnostics/sentinel values, not the probability that an object is real.</div>\n<div class="object-grid">\n  <article class="object-card"><figure><img src="assets/astronomy/pillars-of-creation-nasa.jpg" alt="NASA Webb near-infrared view of the Pillars of Creation in the Eagle Nebula" loading="lazy" decoding="async"><figcaption class="image-credit"><a href="https://science.nasa.gov/asset/webb/pillars-of-creation-nircam-image/" target="_blank" rel="noopener">NASA image source &amp; object details</a> · Credit: NASA, ESA, CSA, STScI; image processing: Joseph DePasquale, Anton Koekemoer, Alyssa Pagan (STScI).</figcaption></figure><div class="object-copy"><div class="object-type">Emission nebula · M16</div><h3>Pillars of Creation</h3><p>Star-forming region within the Eagle Nebula, about 6,500 light-years away.</p><p class="suggestion"><strong>Suggested follow-up:</strong> map embedded young-star candidates and compare dust structure across infrared bands.</p><div class="probability"><span>OAR object probability</span><strong>Not calibrated</strong></div></div></article>\n  <article class="object-card"><figure><img src="assets/astronomy/cartwheel-galaxy-nasa.webp" alt="NASA Webb near- and mid-infrared composite of the ring-shaped Cartwheel Galaxy and two companion galaxies" loading="lazy" decoding="async"><figcaption class="image-credit"><a href="https://science.nasa.gov/asset/webb/cartwheel-galaxy-nircam-and-miri-composite-image/" target="_blank" rel="noopener">NASA image source &amp; object details</a> · Credit: NASA, ESA, CSA, STScI, Webb ERO Production Team.</figcaption></figure><div class="object-copy"><div class="object-type">Interacting galaxy · ESO 350-40</div><h3>Cartwheel Galaxy</h3><p>A ring galaxy shaped by a high-speed collision about 500 million light-years away.</p><p class="suggestion"><strong>Suggested follow-up:</strong> compare star-forming clumps and dust between the inner and outer rings.</p><div class="probability"><span>OAR object probability</span><strong>Not calibrated</strong></div></div></article>\n  <article class="object-card"><figure><img src="assets/astronomy/stephans-quintet-nasa.jpg" alt="NASA Webb composite image of Stephan’s Quintet, a compact group of interacting galaxies" loading="lazy" decoding="async"><figcaption class="image-credit"><a href="https://science.nasa.gov/asset/webb/stephans-quintet-nircam-and-miri-composite-image/" target="_blank" rel="noopener">NASA image source &amp; object details</a> · Credit: NASA, ESA, CSA, STScI.</figcaption></figure><div class="object-copy"><div class="object-type">Interacting galaxy group · HCG 92</div><h3>Stephan’s Quintet</h3><p>Four galaxies interact at roughly 290 million light-years; the fifth galaxy in the grouping is foreground.</p><p class="suggestion"><strong>Suggested follow-up:</strong> examine tidal features and shock-heated regions between interacting galaxies.</p><div class="probability"><span>OAR object probability</span><strong>Not calibrated</strong></div></div></article>\n</div></section>\n<section class="card"><span class="badge">Synthetic data only</span><h2>Status interface</h2><p>This demonstration does not monitor MAST, represent real Roman observations, or report validated scientific detections.</p><details><summary>Inspect the raw status payload</summary><pre id="status">Loading synthetic status…</pre></details></section></main>\n<script>\nconst byId = id => document.getElementById(id);\nconst statusEl = byId(\'status\');\nconst stageLabel = value => String(value || \'unknown\').replaceAll(\'_\', \' \');\nconst percent = value => typeof value === \'number\' && Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : \'—\';\nfetch(\'status.json\', {cache: \'no-store\'}).then(response => { if (!response.ok) throw new Error(\'Status payload unavailable\'); return response.json(); }).then(data => {\n  const event = data.event || {};\n  const stats = event.statistical_guarantees || {};\n  const stages = Array.isArray(data.stages) ? data.stages : [];\n  const completed = stages.filter(stage => stage.executed === true).length;\n  const declaredSourceMode = String(data.source_mode || event.source_mode || \'\').toLowerCase();\n  const synthetic = declaredSourceMode === \'synthetic\';\n  const calibrated = stats.calibration_status === \'calibrated\';\n  byId(\'page-state\').textContent = \'PAGE ONLINE\';\n  byId(\'source-mode\').textContent = synthetic ? \'SYNTHETIC\' : \'SOURCE UNVERIFIED\';\n  byId(\'source-detail\').textContent = synthetic ? \'Deterministic fixture · no live telescope feed\' : declaredSourceMode ? \'Declared source mode; verify provenance before operational use\' : \'No declared source mode; check provenance before operational use\';\n  byId(\'pipeline-state\').textContent = `${completed} of ${stages.length} stages executed`;\n  byId(\'verification-state\').textContent = `${event.verification_level || \'Unknown\'} · ${stats.calibration_status || \'calibration unavailable\'}`;\n  byId(\'candidate-state\').textContent = data.vetoed ? \'VETOED\' : data.candidate_detected ? \'PROVISIONAL FLAG\' : \'NO CANDIDATE\';\n  byId(\'candidate-detail\').textContent = \'Not a validated scientific detection\';\n  const objectProbability = stats.object_probability;\n  const hasObjectProbability = calibrated && typeof objectProbability === \'number\' && Number.isFinite(objectProbability) && objectProbability >= 0 && objectProbability <= 1;\n  byId(\'candidate-probability\').textContent = hasObjectProbability ? percent(objectProbability) : \'N/A\';\n  byId(\'probability-detail\').textContent = hasObjectProbability ? \'Calibrated object-level probability supplied by status payload\' : \'No calibrated object-level probability supplied\';\n  byId(\'fdr-q\').textContent = percent(stats.global_fdr_q);\n  byId(\'fdr-detail\').textContent = calibrated ? \'Global false-discovery-rate q-value · not object probability\' : \'Uncalibrated sentinel · not object probability\';\n  byId(\'conformal-p\').textContent = percent(stats.conformal_p_value);\n  byId(\'conformal-detail\').textContent = calibrated ? \'Conformal p-value · not object probability\' : \'Uncalibrated sentinel · not object probability\';\n  byId(\'updated-at\').textContent = data.generated_at || event.timestamp_utc || \'Timestamp unavailable\';\n  const fixture = data.fixture || event.fixture_provenance || {};\n  byId(\'fixture-info\').textContent = fixture.fixture_sha256 ? `Fixture ${fixture.generator_version || \'unknown version\'} \\u00b7 seed ${fixture.seed ?? \'unknown\'} \\u00b7 sha256 ${fixture.fixture_sha256}` : \'Fixture provenance unavailable in this payload.\';\n  byId(\'stage-summary\').textContent = stages.length ? `${completed} executed · ${stages.length - completed} skipped` : \'No stage records found\';\n  byId(\'stage-list\').replaceChildren(...stages.map(stage => {\n    const card = document.createElement(\'article\');\n    card.className = `stage ${stage.executed ? \'executed\' : \'skipped\'}`;\n    const title = document.createElement(\'div\'); title.className = \'stage-title\';\n    const name = document.createElement(\'span\'); name.textContent = stageLabel(stage.stage);\n    const state = document.createElement(\'span\'); state.className = \'stage-state\'; state.textContent = stage.executed ? \'Executed\' : \'Skipped\';\n    title.append(name, state); card.append(title);\n    const note = document.createElement(\'p\'); note.textContent = stage.note || \'No stage detail supplied\'; card.append(note);\n    return card;\n  }));\n  statusEl.textContent = JSON.stringify(data, null, 2);\n}).catch(() => {\n  byId(\'page-state\').textContent = \'STATUS UNAVAILABLE\';\n  byId(\'page-state\').classList.add(\'offline\');\n  byId(\'source-mode\').textContent = \'UNKNOWN\';\n  byId(\'source-detail\').textContent = \'Unable to load status.json\';\n  byId(\'pipeline-state\').textContent = \'Unavailable\';\n  byId(\'verification-state\').textContent = \'No stage status available\';\n  byId(\'candidate-state\').textContent = \'Unavailable\';\n  byId(\'candidate-detail\').textContent = \'No current payload\';\n  byId(\'candidate-probability\').textContent = \'N/A\';\n  byId(\'probability-detail\').textContent = \'No calibrated probability data available\';\n  byId(\'fdr-q\').textContent = \'—\';\n  byId(\'conformal-p\').textContent = \'—\';\n  byId(\'stage-summary\').textContent = \'Pipeline details could not be loaded\';\n  byId(\'stage-list\').textContent = \'Status payload unavailable.\';\n  statusEl.textContent = \'Synthetic status is temporarily unavailable.\';\n});\n</script></body></html>\n'


def _check(condition: bool, message: str) -> None:  # pragma: no cover - import guard
    if not condition:
        raise RuntimeError(message)


_check("status.json" in HOMEPAGE_HTML, "homepage must fetch status.json")
_check("Synthetic demonstration" in HOMEPAGE_HTML, "homepage must label synthetic data")

def _escape_html(text: str) -> str:
    """Escape untrusted text for HTML contexts (re-exported for tests/callers)."""
    return html.escape(text, quote=True)
