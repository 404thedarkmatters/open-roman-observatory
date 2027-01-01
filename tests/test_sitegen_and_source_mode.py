"""Tests for explicit synthetic provenance (source_mode) and site generation.

Covers deployment-report Priority 0/1 items: signed ``source_mode`` with
fixture provenance, contract rejection of ambiguous live/synthetic events,
tested site rendering (routes, JSON, fallback markers, escaping), and the
build manifest.
"""
import hashlib
import json
import re

import pytest

from oar import FIXTURE_GENERATOR_VERSION, Instrument, OARPipeline, SourceMode, generate_synthetic_observation
from oar.cli import build_status_payload
from oar.contracts import EventContract
from oar.sitegen import build_manifest, render_docs_page, render_homepage, write_site


def _payload(seed=2407):
    return build_status_payload(seed=seed)


def test_event_declares_synthetic_source_mode_with_fixture_provenance():
    obs = generate_synthetic_observation(seed=2407)
    result = OARPipeline(random_seed=2407).run(obs)
    event = result.event
    assert event.source_mode == SourceMode.synthetic
    assert result.source_mode == "synthetic"
    assert event.fixture_provenance is not None
    assert event.fixture_provenance.generator_version == FIXTURE_GENERATOR_VERSION
    assert event.fixture_provenance.seed == 2407
    assert event.fixture_provenance.fixture_sha256 == obs.fixture_sha256()
    assert event.verify_signature()
    # Provenance is part of the signed canonical payload: tampering breaks it.
    tampered = event.model_copy(update={"source_mode": SourceMode.live})
    assert not tampered.verify_signature()


def test_fixture_hash_is_deterministic_and_seed_sensitive():
    first = generate_synthetic_observation(seed=41)
    again = generate_synthetic_observation(seed=41)
    other = generate_synthetic_observation(seed=42)
    assert first.fixture_sha256() == again.fixture_sha256()
    assert first.fixture_sha256() != other.fixture_sha256()
    assert len(first.fixture_sha256()) == 64


def test_contract_rejects_ambiguous_source_mode_combinations():
    obs = generate_synthetic_observation(seed=5)
    event = OARPipeline(random_seed=5).run(obs).event
    data = event.model_dump(mode="json")

    missing = dict(data, fixture_provenance=None)
    with pytest.raises(ValueError, match="synthetic events require fixture_provenance"):
        EventContract.model_validate(missing)

    live_with_fixture = dict(data, source_mode="live")
    with pytest.raises(ValueError, match="only valid for synthetic"):
        EventContract.model_validate(live_with_fixture)

    # Unknown fields (e.g. an ad-hoc live flag) remain forbidden.
    with pytest.raises(ValueError):
        EventContract.model_validate(dict(data, live_telemetry=True))

    # A well-formed live-shaped payload (no fixture provenance) validates
    # structurally; promotion gates, not this validator, govern trust.
    live = dict(data, source_mode="live", fixture_provenance=None)
    validated = EventContract.model_validate(live)
    assert validated.source_mode == SourceMode.live
    assert not validated.verify_signature()  # signature no longer matches


def test_cli_payload_declares_source_mode_and_fixture():
    payload = _payload()
    assert payload["source_mode"] == "synthetic"
    assert payload["generated_at"].endswith("Z")
    assert payload["fixture"]["generator_version"] == FIXTURE_GENERATOR_VERSION
    assert payload["fixture"]["seed"] == 2407
    assert payload["fixture"]["fixture_sha256"] == payload["event"]["fixture_provenance"]["fixture_sha256"]
    assert payload["event"]["source_mode"] == "synthetic"
    assert payload["event"]["schema_version"] == "3.1"
    assert payload["signature_valid"] is True


def test_homepage_labels_synthetic_and_trusts_declared_source_mode():
    homepage = render_homepage()
    assert homepage.startswith("<!doctype html>")
    assert homepage.rstrip().endswith("</html>")
    # Persistent synthetic labelling, visible without JavaScript.
    assert "Synthetic demonstration" in homepage
    assert "not live Roman telemetry" in homepage
    assert "status.json" in homepage
    # JS must trust the declared source_mode, never infer from ID/URI substrings.
    assert "declaredSourceMode" in homepage
    assert "data.source_mode" in homepage
    assert "startsWith('synthetic:')" not in homepage
    assert "startsWith('synthetic-')" not in homepage
    # Fallback + fixture provenance wiring.
    assert "STATUS UNAVAILABLE" in homepage
    assert "fixture-info" in homepage
    assert "data.generated_at" in homepage
    # Reference imagery cards retained.
    assert homepage.count("assets/astronomy/") >= 3
    # Telescope scan-report design: verdict hero, report text, observation
    # facts, stage timeline, evidence checks, and statistics sections.
    assert "Scan report" in homepage
    assert "report-summary" in homepage
    assert "report-verdict" in homepage
    assert "What was scanned" in homepage
    assert "fact-coords" in homepage
    assert "How the scan was processed" in homepage
    assert "check-list" in homepage
    assert "Detection statistics" in homepage
    assert "fdr-bar" in homepage
    assert "conformal-bar" in homepage
    # Scan-report data is read from the payload (report/stages/checks/stats),
    # never inferred, and rendered without innerHTML.
    assert "data.report" in homepage
    assert "data.stages" in homepage
    assert "event.artifact_checks" in homepage
    assert "event.statistical_guarantees" in homepage
    assert "innerHTML" not in homepage


def test_docs_page_renders_markdown_with_backlink():
    doc = render_docs_page("# Title\n\nHello **world**\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
    assert doc.startswith("<!doctype html>")
    assert "<h1" in doc
    assert "<strong>world</strong>" in doc
    assert "<table" in doc
    assert "status interface" in doc


def test_write_site_emits_routes_manifest_and_checksums(tmp_path):
    payload = _payload()
    manifest = write_site(
        tmp_path,
        status_payload=payload,
        readme_text="# OAR\n\nDocs.\n",
        assets={"assets/astronomy/example.jpg": b"\xff\xd8fake-jpeg"},
        source_commit="deadbeefcafe",
        generated_at=payload["generated_at"],
    )
    assert (tmp_path / "index.html").is_file()
    assert (tmp_path / "docs" / "index.html").is_file()
    assert (tmp_path / "assets" / "astronomy" / "example.jpg").read_bytes() == b"\xff\xd8fake-jpeg"

    status = json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))
    assert status["source_mode"] == "synthetic"
    assert status["fixture"]["fixture_sha256"] == payload["fixture"]["fixture_sha256"]

    on_disk = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest == on_disk
    assert on_disk["source_commit"] == "deadbeefcafe"
    assert on_disk["source_mode"] == "synthetic"
    assert on_disk["fixture"]["fixture_sha256"] == payload["fixture"]["fixture_sha256"]
    assert on_disk["schema_version"] == "3.1"
    for relative, digest in on_disk["files"].items():
        assert digest == hashlib.sha256((tmp_path / relative).read_bytes()).hexdigest()
    assert "status.json" in on_disk["files"]
    assert "index.html" in on_disk["files"]
    assert "docs/index.html" in on_disk["files"]


def test_build_manifest_falls_back_to_event_provenance():
    payload = _payload()
    stripped = {"event": payload["event"]}
    manifest = build_manifest(status_payload=stripped, files={})
    assert manifest["source_mode"] == "synthetic"
    assert manifest["fixture"]["fixture_sha256"] == payload["fixture"]["fixture_sha256"]


def test_scan_report_ui_components_are_wired_to_payload():
    """The telescope scan-report sections exist, bind to status.json fields,
    and degrade safely when the payload cannot be loaded."""
    homepage = render_homepage()
    payload = _payload()

    # Verdict hero + report summary components.
    for component in (
        'id="scan-report"',
        "Telescope scan report",
        'id="report-verdict"',
        'id="report-verdict-detail"',
        'id="verification-level"',
        'id="snr-local"',
        'id="stages-done"',
        'id="report-heading"',
        'id="report-summary"',
        'id="event-id-short"',
        'id="signature-state"',
    ):
        assert component in homepage, component
    # JS derives the verdict/report from payload fields, not hard-coded text.
    assert "data.candidate_detected" in homepage
    assert "data.vetoed" in homepage
    assert "report.title" in homepage
    assert "report.summary" in homepage
    assert "event.verification_level" in homepage
    assert "stats.snr_local" in homepage
    assert "data.signature_valid" in homepage
    assert payload["report"]["title"] == "OAR candidate 91b70bfced94 (N1)"
    assert payload["candidate_detected"] is True

    # "What was scanned" observation facts bind to the signed event.
    for component in (
        "What was scanned",
        'id="fact-instrument"',
        'id="fact-mode"',
        'id="fact-coords"',
        'id="fact-coords-detail"',
        'id="fact-time"',
        'id="fact-epoch"',
        'id="fact-survey"',
        'id="fact-product"',
        'id="fact-detector"',
    ):
        assert component in homepage, component
    assert "event.instrument" in homepage
    assert "event.sky_coords" in homepage
    assert "event.timestamp_utc" in homepage
    assert "event.epoch_mjd" in homepage
    assert "event.mast_product_id" in homepage
    assert "event.detector_id" in homepage

    # Pipeline timeline + evidence checks render executed/skipped and PASS/FAIL.
    assert "How the scan was processed" in homepage
    assert 'id="stage-list"' in homepage
    assert "data.stages" in homepage
    assert "stage.executed" in homepage
    assert "stage.elapsed_proxy_ms" in homepage
    assert 'id="check-list"' in homepage
    assert "event.artifact_checks" in homepage
    assert "check.decision" in homepage
    assert "check.measured_value" in homepage
    assert len(payload["stages"]) == 8
    assert len(payload["event"]["artifact_checks"]) == 2

    # Detection-statistics components, including q/p bars and caveats.
    for component in (
        "Detection statistics",
        'id="candidate-probability"',
        'id="fdr-q"',
        'id="fdr-bar"',
        'id="conformal-p"',
        'id="conformal-bar"',
        'id="drift-score"',
        'id="bayes-factor"',
        'id="candidate-state"',
        "not object probability",
        "Probability caveat",
    ):
        assert component in homepage, component
    assert "stats.global_fdr_q" in homepage
    assert "stats.conformal_p_value" in homepage
    assert "stats.drift_score" in homepage
    assert "stats.bayes_factor_vs_null" in homepage
    assert "stats.object_probability" in homepage
    assert "stats.calibration_status" in homepage

    # Every element the inline script writes to must exist in the markup,
    # and rendering stays textContent/createElement-only (no innerHTML).
    html_ids = set(re.findall(r'id="([^"]+)"', homepage))
    js_ids = set(re.findall(r"byId\('([^']+)'\)", homepage))
    assert js_ids <= html_ids
    assert "createElement" in homepage
    assert "replaceChildren" in homepage
    assert "innerHTML" not in homepage

    # Unavailable fallback resets the scan-report sections, not just metrics.
    assert "STATUS UNAVAILABLE" in homepage
    assert "byId('report-verdict').textContent = 'UNAVAILABLE'" in homepage
    assert "byId('report-summary').textContent = 'Synthetic status is temporarily unavailable.'" in homepage
    assert "byId('stage-list').textContent = 'Status payload unavailable.'" in homepage
    assert "byId('check-list').textContent = 'Status payload unavailable.'" in homepage


def test_telescope_image_analysis_runs_on_real_image_pixels():
    """The image stage measures the actual bundled telescope-image pixels
    (not fixture numbers) and produces annotated copies to view them with."""
    import io
    from pathlib import Path

    from PIL import Image

    from oar.image_analysis import build_telescope_image_analysis

    assets_dir = Path(__file__).resolve().parents[1] / "assets" / "astronomy"
    entries, asset_bytes = build_telescope_image_analysis(assets_dir)
    real = [e for e in entries if e["kind"] == "real_telescope_image"]
    assert len(real) == 3
    for entry in real:
        source = assets_dir / Path(entry["image_url"]).name
        assert entry["file_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
        image = Image.open(source)
        assert entry["width_px"] == image.width
        assert entry["height_px"] == image.height
        # Measurements are derived from the pixels: threshold follows the
        # median + 5*MAD-sigma rule and the peak sits inside the image.
        assert entry["detection_threshold_dn"] == pytest.approx(
            entry["background_median_dn"] + 5 * entry["background_mad_sigma_dn"], abs=0.01)
        assert 0 <= entry["peak_position_px"]["x"] < image.width
        assert 0 <= entry["peak_position_px"]["y"] < image.height
        assert 0 < entry["bright_pixel_fraction"] < 1
        assert len(entry["brightest_regions"]) == 3
        assert entry["metrics"]
        # Annotated copy exists, decodes as an image of the same size, and
        # differs from the original (the markers were actually drawn).
        annotated = asset_bytes[entry["annotated_url"]]
        rendered = Image.open(io.BytesIO(annotated))
        assert rendered.size == image.size
        assert annotated != source.read_bytes()


def test_telescope_image_analysis_includes_screened_detector_plane():
    from pathlib import Path

    from oar.image_analysis import build_telescope_image_analysis

    assets_dir = Path(__file__).resolve().parents[1] / "assets" / "astronomy"
    entries, asset_bytes = build_telescope_image_analysis(assets_dir, seed=2407)
    planes = [e for e in entries if e["kind"] == "synthetic_detector_plane"]
    assert len(planes) == 1
    plane = planes[0]
    assert plane["data_origin"] == "synthetic_fixture"
    assert plane["candidate_pixel_px"] == {"x": 16, "y": 16}
    # The annotated plane reports the same local SNR the pipeline triage uses.
    payload = _payload()
    assert plane["candidate_snr_local"] == pytest.approx(
        payload["event"]["statistical_guarantees"]["snr_local"], abs=0.01)
    assert asset_bytes[plane["annotated_url"]].startswith(b"\x89PNG")


def test_homepage_shows_telescope_images_with_analysis_results():
    homepage = render_homepage()
    for component in (
        'id="telescope-analysis"',
        "Images analysed",
        "data.telescope_images",
        "entry.annotated_url",
        "entry.metrics",
        "Real telescope image",
        "brightest pixel",
        "byId('telescope-analysis').textContent = 'Telescope image analysis unavailable.'",
    ):
        assert component in homepage, component
    # Viewer targets must exist in markup and rendering stays innerHTML-free.
    html_ids = set(re.findall(r'id="([^"]+)"', homepage))
    js_ids = set(re.findall(r"byId\('([^']+)'\)", homepage))
    assert js_ids <= html_ids
    assert "innerHTML" not in homepage


def test_build_site_publishes_annotated_images_and_payload(tmp_path):
    from pathlib import Path

    from oar.build_site import main as build_site_main

    out = tmp_path / "site"
    build_site_main([str(out), "--source-commit", "testsha"])
    status = json.loads((out / "status.json").read_text(encoding="utf-8"))
    images = status["telescope_images"]
    assert [e["kind"] for e in images].count("real_telescope_image") == 3
    for entry in images:
        assert (out / entry["annotated_url"]).is_file(), entry["annotated_url"]
        if entry["kind"] == "real_telescope_image":
            assert (out / entry["image_url"]).is_file()
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    for entry in images:
        assert entry["annotated_url"] in manifest["files"]
    homepage = (out / "index.html").read_text(encoding="utf-8")
    assert "telescope-analysis" in homepage
    assert "data.telescope_images" in homepage


def test_solar_system_scans_are_sequential_and_labelled():
    """Each analysed zone is reported as "<zone> scan + NNN", numbered
    sequentially in heliocentric order starting at 001."""
    from pathlib import Path

    from oar.solar_system import SOLAR_SYSTEM_ZONES, build_solar_system_scans, scan_label

    assert scan_label("Mercury zone", 1) == "Mercury zone scan + 001"
    assert scan_label("Neptune zone", 9) == "Neptune zone scan + 009"

    assets_dir = Path(__file__).resolve().parents[1] / "assets" / "solar-system"
    entries, asset_bytes = build_solar_system_scans(assets_dir)
    assert len(entries) == len(SOLAR_SYSTEM_ZONES) == 9
    assert [e["scan_number"] for e in entries] == list(range(1, 10))
    assert [e["zone_name"] for e in entries] == [z["zone_name"] for z in SOLAR_SYSTEM_ZONES]
    assert entries[0]["scan_label"] == "Mercury zone scan + 001"
    assert entries[2]["scan_label"] == "Earth-Moon zone scan + 003"
    assert entries[-1]["scan_label"] == "Neptune zone scan + 009"
    for entry in entries:
        assert entry["scan_label"] == f'{entry["zone_name"]} scan + {entry["scan_number"]:03d}'
        assert entry["metrics"][0] == {"label": "Scan report", "value": entry["scan_label"]}
        assert entry["annotated_url"] in asset_bytes


def test_solar_system_scan_analysis_runs_on_real_spacecraft_pixels():
    """Zone measurements are derived from the actual bundled spacecraft
    image pixels (hash, threshold rule, in-bounds peak, annotated copy)."""
    import io
    from pathlib import Path

    from PIL import Image

    from oar.solar_system import build_solar_system_scans

    assets_dir = Path(__file__).resolve().parents[1] / "assets" / "solar-system"
    entries, asset_bytes = build_solar_system_scans(assets_dir)
    assert len(entries) == 9
    for entry in entries:
        source = assets_dir / Path(entry["image_url"]).name
        assert entry["file_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
        image = Image.open(source)
        assert entry["width_px"] == image.width
        assert entry["height_px"] == image.height
        assert entry["detection_threshold_dn"] == pytest.approx(
            entry["background_median_dn"] + 5 * entry["background_mad_sigma_dn"], abs=0.01)
        assert 0 <= entry["peak_position_px"]["x"] < image.width
        assert 0 <= entry["peak_position_px"]["y"] < image.height
        assert entry["source_url"].startswith("https://images.nasa.gov/details/")
        annotated = asset_bytes[entry["annotated_url"]]
        rendered = Image.open(io.BytesIO(annotated))
        assert rendered.size == image.size
        assert annotated != source.read_bytes()


def test_homepage_shows_sequential_solar_system_zone_scans():
    homepage = render_homepage()
    for component in (
        'id="solar-system-scans"',
        'id="solar-system-title"',
        "Mercury zone scan + 001",
        "Neptune zone scan + 009",
        "data.solar_system_scans",
        "entry.scan_label",
        "entry.scan_number",
        "byId('solar-system-scans').textContent = 'Solar System zone scans unavailable.'",
    ):
        assert component in homepage, component
    html_ids = set(re.findall(r'id="([^"]+)"', homepage))
    js_ids = set(re.findall(r"byId\('([^']+)'\)", homepage))
    assert js_ids <= html_ids
    assert "innerHTML" not in homepage


def test_build_site_publishes_solar_system_scans(tmp_path):
    from pathlib import Path

    from oar.build_site import main as build_site_main

    out = tmp_path / "site"
    build_site_main([str(out), "--source-commit", "testsha"])
    status = json.loads((out / "status.json").read_text(encoding="utf-8"))
    scans = status["solar_system_scans"]
    assert [e["scan_number"] for e in scans] == list(range(1, 10))
    assert scans[0]["scan_label"] == "Mercury zone scan + 001"
    assert scans[-1]["scan_label"] == "Neptune zone scan + 009"
    for entry in scans:
        assert (out / entry["image_url"]).is_file(), entry["image_url"]
        assert (out / entry["annotated_url"]).is_file(), entry["annotated_url"]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    for entry in scans:
        assert entry["annotated_url"] in manifest["files"]
        assert entry["image_url"] in manifest["files"]
    homepage = (out / "index.html").read_text(encoding="utf-8")
    assert "solar-system-scans" in homepage
    assert "Mercury zone scan + 001" in homepage
