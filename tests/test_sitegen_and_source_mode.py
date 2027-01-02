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
    # Scope cleanup: the standalone JWST "Objects & suggested follow-up"
    # gallery was removed; the front page now leads with official Roman
    # first-images art and a numbered report sequence. The astronomy
    # images remain only as pixel-verification inputs in Report 02
    # (rendered from the payload), never as standalone gallery cards.
    assert "assets/roman/roman-first-images-collage-hero.jpg" in homepage
    assert 'id="mission-title"' in homepage
    assert "Report 01" in homepage and "Report 04" in homepage
    assert "Objects &amp; suggested follow-up" not in homepage
    assert "assets/astronomy/pillars-of-creation-nasa.jpg" not in homepage
    assert "assets/astronomy/cartwheel-galaxy-nasa.webp" not in homepage
    assert "assets/astronomy/stephans-quintet-nasa.jpg" not in homepage
    assert "Pillars of Creation" not in homepage
    assert "James Webb" not in homepage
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


def test_build_site_writes_pages_custom_domain_cname(tmp_path):
    # The hourly scheduled rebuild must keep serving the custom domain:
    # build_site injects the Pages CNAME file into every build.
    from oar.build_site import PAGES_CUSTOM_DOMAIN, main as build_site_main

    build_site_main([str(tmp_path), "--source-commit", "testsha"])
    cname = (tmp_path / "CNAME").read_text(encoding="utf-8").strip()
    assert cname == PAGES_CUSTOM_DOMAIN == "thedarkmatters.space"
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert "CNAME" in manifest["files"]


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

    assets_dir = Path(__file__).resolve().parents[1] / "assets" / "roman-fields"
    entries, asset_bytes = build_telescope_image_analysis(assets_dir)
    real = [e for e in entries if e["kind"] == "real_telescope_image"]
    assert len(real) == 6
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
        # Dense Roman fields (Carina, Milky Way core) can push the
        # median+5*MAD threshold above every smoothed pixel: bright
        # fraction 0.0 is then the honest degenerate result, not a bug.
        assert 0 <= entry["bright_pixel_fraction"] < 1
        if entry["peak_smoothed_dn"] > entry["detection_threshold_dn"]:
            assert entry["bright_pixel_fraction"] > 0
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

    assets_dir = Path(__file__).resolve().parents[1] / "assets" / "roman-fields"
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
    assert [e["kind"] for e in images].count("real_telescope_image") == 6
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


def test_vigilante_catalog_triage_matches_skybot_ephemerides():
    """The sky-watch field report triages the real SkyBoT ephemerides bundled
    in data/vigilante/: same 4 catalogued KBOs each night, V<=24.0."""
    from pathlib import Path

    from oar.vigilante import (build_vigilante_section, catalog_triage,
                               filter_by_mag_limit, load_ephemerides)

    repo_root = Path(__file__).resolve().parents[1]
    eph = filter_by_mag_limit(
        load_ephemerides(repo_root / "data" / "vigilante" /
                         "skybot_2027-02-10_12_ra02h30_dec-05d15_r1deg_v24.json"), 24.0)
    assert {d: len(rows) for d, rows in eph.items()} == {
        "2027-02-10": 38, "2027-02-11": 37, "2027-02-12": 40}
    triage = catalog_triage(eph)
    assert len(triage) == 12  # 4 KBOs x 3 nights
    by_name = {}
    for entry in triage:
        by_name.setdefault(entry["name"], []).append(entry)
    assert set(by_name) == {"2008 SP266", "2013 TJ229", "2025 VJ39", "2013 VZ71"}
    for name, entries in by_name.items():
        assert len(entries) == 3
        for entry in entries:
            assert entry["classification"] == "catalogued (a)"
            assert entry["priority"] == "Baixa"
            assert 1.0 < entry["rate_arcsec_h"] < 3.0
            assert entry["vmag"] <= 24.0
    assert by_name["2008 SP266"][0]["vmag"] == 21.5

    report, assets = build_vigilante_section(repo_root)
    assert report["state"] == "catalogue_skywatch"
    assert report["search_summary"]["mag_limit"] == 24.0
    assert report["search_summary"]["observer"] == "500"
    assert report["counts"] == {"catalogued_a": 0, "artifact_b": 0, "candidate_c": 0, "indeterminate": 0}
    # Traffic-light flag (user semantics): catalogued objects detected in
    # the field -> yellow = detected with doubts / needs reanalysis.
    assert report["report_flag"]["level"] == "yellow"
    assert "reanalysis" in report["report_flag"]["meaning"]
    assert len(report["finder_charts"]) == 3
    for chart in report["finder_charts"]:
        assert chart["image_url"] in assets
        assert assets[chart["image_url"]].startswith(b"\x89PNG")


def test_vigilante_crossmatch_classifies_synthetic_fixture():
    """Cross-match classification on a SYNTHETIC test fixture (never user
    data): near-ephemeris rows -> (a), linear 3-night tracklet -> (c),
    single-night unmatched -> indeterminate."""
    from pathlib import Path

    from oar.vigilante import crossmatch_detections, load_ephemerides

    repo_root = Path(__file__).resolve().parents[1]
    eph = load_ephemerides(repo_root / "data" / "vigilante" /
                           "skybot_2027-02-10_12_ra02h30_dec-05d15_r1deg_v24.json")
    dets = [
        {"det_id": "SYN01", "night": "1", "date_utc": "2027-02-10T03:00:00",
         "ra_hms": "02 31 26.2", "dec_dms": "-04 49 05.0", "mag": "21.6",
         "filter": "V", "ra_err_arcsec": "0.4"},
        {"det_id": "SYN02", "night": "2", "date_utc": "2027-02-11T03:00:00",
         "ra_hms": "02 31 28.5", "dec_dms": "-04 48 22.0", "mag": "21.6",
         "filter": "V", "ra_err_arcsec": "0.4"},
        {"det_id": "SYNX1", "night": "1", "date_utc": "2027-02-10T03:00:00",
         "ra_hms": "02 35 00.0", "dec_dms": "-05 30 00.0", "mag": "23.0",
         "filter": "V", "ra_err_arcsec": "0.5"},
        {"det_id": "SYNX2", "night": "2", "date_utc": "2027-02-11T03:00:00",
         "ra_hms": "02 35 03.5", "dec_dms": "-05 29 20.0", "mag": "23.1",
         "filter": "V", "ra_err_arcsec": "0.5"},
        {"det_id": "SYNX3", "night": "3", "date_utc": "2027-02-12T03:00:00",
         "ra_hms": "02 35 07.0", "dec_dms": "-05 28 40.0", "mag": "23.0",
         "filter": "V", "ra_err_arcsec": "0.5"},
        {"det_id": "SYNY1", "night": "1", "date_utc": "2027-02-10T04:00:00",
         "ra_hms": "02 28 00.0", "dec_dms": "-05 00 00.0", "mag": "22.0",
         "filter": "V", "ra_err_arcsec": "0.5"},
    ]
    results = {r["det_id"]: r for r in crossmatch_detections(dets, eph)}
    assert results["SYN01"]["classification"] == "catalogued (a)"
    assert results["SYN01"]["match"] == "2008 SP266"
    assert results["SYN02"]["classification"] == "catalogued (a)"
    for det_id in ("SYNX1", "SYNX2", "SYNX3"):
        assert results[det_id]["classification"] == "candidate (c)", det_id
        assert results[det_id]["tracklet_rate_arcsec_h"] == pytest.approx(2.742, abs=0.01)
    assert results["SYNY1"]["classification"].startswith("indeterminate")
    # Traffic-light flag with a candidate (c) finding -> red.
    from oar.vigilante import build_vigilante_report
    flagged = build_vigilante_report(ephemerides=eph, detections=dets)
    assert flagged["report_flag"]["level"] == "red"
    assert "new object" in flagged["report_flag"]["label"]
    assert "detailed per-object analysis" in flagged["report_flag"]["meaning"]
    # Green: only the catalogued detections -> analysed area, no novelty.
    only_known = build_vigilante_report(
        ephemerides=eph, detections=[d for d in dets if d["det_id"].startswith("SYN0")])
    assert only_known["report_flag"]["level"] == "green"
    assert "no novelty" in only_known["report_flag"]["label"]

    # Review regressions: same-night-only pair must NOT become a candidate,
    # and a stationary multi-night source is artifact (b), not a candidate.
    same_night = [
        {"det_id": "SAME1", "night": "1", "date_utc": "2027-02-10T03:00:00",
         "ra_hms": "02 36 00.0", "dec_dms": "-05 40 00.0", "mag": "23.0",
         "filter": "V", "ra_err_arcsec": "0.5"},
        {"det_id": "SAME2", "night": "1", "date_utc": "2027-02-10T04:00:00",
         "ra_hms": "02 36 00.4", "dec_dms": "-05 39 58.0", "mag": "23.0",
         "filter": "V", "ra_err_arcsec": "0.5"},
        {"det_id": "STAT1", "night": "1", "date_utc": "2027-02-10T03:00:00",
         "ra_hms": "02 40 00.0", "dec_dms": "-05 50 00.0", "mag": "22.5",
         "filter": "V", "ra_err_arcsec": "0.5"},
        {"det_id": "STAT2", "night": "2", "date_utc": "2027-02-11T03:00:00",
         "ra_hms": "02 40 00.0", "dec_dms": "-05 50 00.0", "mag": "22.5",
         "filter": "V", "ra_err_arcsec": "0.5"},
    ]
    reg = {r["det_id"]: r for r in crossmatch_detections(same_night, eph)}
    assert reg["SAME1"]["classification"].startswith("indeterminate")
    assert reg["SAME2"]["classification"].startswith("indeterminate")
    assert reg["STAT1"]["classification"] == "artifact (b)"
    assert reg["STAT2"]["classification"] == "artifact (b)"
    # RA wraparound: shortest signed delta across 0h/24h.
    from oar.vigilante import ra_delta_deg, separation_arcsec
    assert ra_delta_deg(359.999, 0.001) == pytest.approx(-0.002, abs=1e-9)
    sep, _, _ = separation_arcsec(0.001, 0.0, 359.999, 0.0)
    assert sep == pytest.approx(7.2, abs=0.1)


def test_homepage_shows_vigilante_instrument_section():
    homepage = render_homepage()
    for component in (
        'id="vigilante-title"',
        "Sky-watch scan",
        "skills/solar-system-vigilante/",
        'id="vigilante-state"',
        'id="vigilante-triage"',
        'id="vigilante-tests"',
        'id="vigilante-followup"',
        'id="vigilante-finders"',
        'id="vigilante-flag"',
        ".vig-flag.green",
        ".vig-flag.yellow",
        ".vig-flag.red",
        "vigilante.report_flag",
        "byId('vigilante-flag').textContent = 'STATUS UNAVAILABLE — report flag unknown.'",
        "data.vigilante",
        "vigilante.catalog_tno_triage",
        "vigilante.crossmatch",
        "vigilante.finder_charts",
        "byId('vigilante-state').textContent = 'STATUS UNAVAILABLE",
        "byId('vig-region').textContent = '—'",
        "byId('vigilante-meta').textContent = 'Instrument provenance unavailable.'",
    ):
        assert component in homepage, component
    html_ids = set(re.findall(r'id="([^"]+)"', homepage))
    js_ids = set(re.findall(r"byId\('([^']+)'\)", homepage))
    assert js_ids <= html_ids
    assert "innerHTML" not in homepage


def test_build_site_publishes_vigilante_report_and_finders(tmp_path):
    from pathlib import Path

    from oar.build_site import main as build_site_main

    out = tmp_path / "site"
    build_site_main([str(out), "--source-commit", "testsha"])
    status = json.loads((out / "status.json").read_text(encoding="utf-8"))
    vig = status["vigilante"]
    assert vig["instrument"] == "oar-vigilante"
    assert vig["state"] == "catalogue_skywatch"
    assert len(vig["catalog_tno_triage"]) == 12
    assert vig["search_summary"]["dates"] == ["2027-02-10", "2027-02-11", "2027-02-12"]
    for chart in vig["finder_charts"]:
        assert (out / chart["image_url"]).is_file(), chart["image_url"]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    for chart in vig["finder_charts"]:
        assert chart["image_url"] in manifest["files"]
    homepage = (out / "index.html").read_text(encoding="utf-8")
    assert "vigilante-title" in homepage
    assert "data.vigilante" in homepage


def test_homepage_mission_front_page_and_report_sequence():
    """Front page leads with official Roman art + verified mission status,
    then a numbered Report 01-04 sequence; out-of-scope standalone JWST
    gallery stays removed; sources are official NASA/STScI only."""
    homepage = render_homepage()
    for component in (
        'id="mission"',
        'id="mission-title"',
        "assets/roman/roman-first-images-collage-hero.jpg",
        "NASA release 26-101",
        "30 August 2026",
        "100 times larger than Hubble",
        "Report 01",
        "Report 02",
        "Report 03",
        "Report 04",
        'id="sources-title"',
        "https://science.nasa.gov/mission/roman-space-telescope/",
        "https://archive.stsci.edu/missions-and-data/roman",
        "Explored zone:",
    ):
        assert component in homepage, component
    assert "Objects &amp; suggested follow-up" not in homepage
    assert "Reference objects" not in homepage
    assert "pillars-of-creation-nasa.jpg" not in homepage
    html_ids = set(re.findall(r'id="([^"]+)"', homepage))
    js_ids = set(re.findall(r"byId\('([^']+)'\)", homepage))
    assert js_ids <= html_ids
    assert "innerHTML" not in homepage


def test_report_flags_per_report_and_automatic_roman_source():
    """User semantics applied in EACH report, derived automatically from the
    Roman telescope pipeline payload: the seeded synthetic provisional
    candidate (SNR screened, unvalidated) is YELLOW (detected with doubts,
    needs reanalysis) — never RED; diagnostic sections are GREEN (no
    novelty); the vigilante catalog-only state is YELLOW."""
    from oar.cli import build_status_payload
    from oar.report_flags import roman_scan_flag

    payload = build_status_payload(seed=2407)
    assert payload["candidate_detected"] is True
    assert payload["vetoed"] is False
    flags = payload["report_flags"]
    assert flags["roman_scan"]["level"] == "yellow"
    assert "detected with doubts" in flags["roman_scan"]["label"]
    assert "reanalysis" in flags["roman_scan"]["meaning"]
    assert flags["legend"]["green"] == "analysed area with no novelty / no discovery"
    assert "reanalysis" in flags["legend"]["yellow"]
    assert "detailed per-object analysis" in flags["legend"]["red"]
    # Automatic load provenance attached to the same Roman payload.
    src = payload["data_sources"]["roman_telescope"]
    assert src["auto_loaded"] is True
    assert src["source_mode"] == "synthetic"
    assert src["live_feed"] is False
    assert src["fixture_sha256"] == payload["fixture"]["fixture_sha256"]
    # Pure flag logic: no candidate -> green; vetoed -> green; a validated
    # live candidate with detailed analysis -> red.
    assert roman_scan_flag(candidate_detected=False, vetoed=False,
                           verification_level="N1", source_mode="synthetic")["level"] == "green"
    assert roman_scan_flag(candidate_detected=True, vetoed=True,
                           verification_level="N1", source_mode="synthetic")["level"] == "green"
    assert roman_scan_flag(candidate_detected=True, vetoed=False,
                           verification_level="N3", source_mode="live")["level"] == "red"
    assert roman_scan_flag(candidate_detected=True, vetoed=False,
                           verification_level="N1", source_mode="live")["level"] == "yellow"


def test_homepage_shows_per_report_flags():
    """Every report section carries its own green/yellow/red flag pill,
    rendered from report_flags with textContent only, plus UNAVAILABLE
    resets in the fetch-failure fallback."""
    homepage = render_homepage()
    for component in (
        'id="roman-flag"',
        'id="telescope-flag"',
        'id="solar-flag"',
        "reportFlags.roman_scan",
        "reportFlags.telescope_analysis",
        "reportFlags.solar_system_scans",
        "analysed area with no novelty / no discovery",
        "needing reanalysis for confirmation",
        "new object(s) detected, with detailed per-object analysis in that report",
        "byId('roman-flag').textContent = 'STATUS UNAVAILABLE — report flag unknown.'",
        "byId('telescope-flag').textContent = 'STATUS UNAVAILABLE — report flag unknown.'",
        "byId('solar-flag').textContent = 'STATUS UNAVAILABLE — report flag unknown.'",
    ):
        assert component in homepage, component
    html_ids = set(re.findall(r'id="([^"]+)"', homepage))
    js_ids = set(re.findall(r"byId\('([^']+)'\)", homepage))
    assert js_ids <= html_ids
    assert "innerHTML" not in homepage


# ---------------------------------------------------------------------------
# Real MAST loader (source_mode="live"): opt-in, metadata-first, honest
# fallback. All network access is faked via injected loaders - CI never
# touches MAST.
# ---------------------------------------------------------------------------

def _fake_mast_row():
    """A real-shaped row captured from STScI/MAST roman_wfi (2027-01-02)."""
    return {"fileSetName": "r0101003003001001001_0001_wfi14_dark",
            "productLevel": "1", "optical_element": "DARK",
            "detector": "WFI14", "program": "1010", "program_category": "COM",
            "origin": "STSCI/SOC", "ra": 266.41276, "dec": -28.95810,
            "visit_start_time": "2026-09-30T04:51:27.9240000",
            "exposure_time": "170.7734"}


def _fake_loader_with_pixels(**_kw):
    import numpy as np
    from oar.mast_loader import MastLoadResult, observation_from_mast_row
    plane = np.full((32, 32), 100.0)
    plane[16, 16] += 60.0
    obs = observation_from_mast_row(_fake_mast_row(), data=plane)
    return MastLoadResult(available=True, observation=obs,
                          reason="fake pixel load",
                          queried_at="2027-01-02T00:00:00Z",
                          mission="roman_wfi", cone={})


def _fake_loader_metadata_only(**_kw):
    from oar.mast_loader import MastLoadResult, observation_from_mast_row
    obs = observation_from_mast_row(_fake_mast_row())
    return MastLoadResult(available=True, observation=obs,
                          reason="fake metadata load",
                          queried_at="2027-01-02T00:00:00Z",
                          mission="roman_wfi", cone={})


def _fake_loader_empty(**_kw):
    from oar.mast_loader import MastLoadResult
    return MastLoadResult(available=False, observation=None,
                          reason="No public roman_wfi products in cone (0 rows)",
                          queried_at="2027-01-02T00:00:00Z",
                          mission="roman_wfi", cone={})


def test_mast_row_parsing_detector_epoch_and_identity():
    from oar.mast_loader import observation_from_mast_row, parse_detector_id
    assert parse_detector_id("WFI14") == 14
    assert parse_detector_id("WFI03") == 3
    assert parse_detector_id("nonsense") == 1
    assert parse_detector_id(None) == 1
    obs = observation_from_mast_row(_fake_mast_row())
    assert obs.product_id == "r0101003003001001001_0001_wfi14_dark"
    assert obs.survey_id == "1010" and obs.detector_id == 14
    assert obs.origin == "STSCI/SOC"
    assert obs.ra_deg == pytest.approx(266.41276, abs=1e-6)
    assert obs.dec_deg == pytest.approx(-28.95810, abs=1e-6)
    assert obs.epoch_mjd > 60000  # converted from visit_start_time ISO


def test_archive_provenance_and_display():
    payload = build_status_payload(source_mode="archive", mast_loader=_fake_loader_metadata_only)
    origin = payload["data_sources"]["roman_telescope"]
    assert origin["source_mode"] == payload["event"]["source_mode"] == "archive"
    assert origin["live_feed"] is False
    assert "mast_loader" in origin["loader"] and "synthetic" not in origin["loader"]
    assert origin["fixture_sha256"] is None
    assert origin["mast"]["product"]["product_id"] == payload["event"]["mast_product_id"]
    html = render_homepage()
    assert "declaredSourceMode === 'archive' ? 'Archived Roman data'" in html
    assert "Telescope scan report · Synthetic fixture" not in html
    assert "Report 01 source unverified" in html


def test_live_payload_from_real_mast_metadata_only():
    """source_mode=live with a real MAST row: live event, no fixture
    provenance, signature valid, honest metadata-only screen (no candidate,
    no invented pixels), green Roman flag, full MAST provenance block."""
    payload = build_status_payload(seed=2407, source_mode="live",
                                   mast_loader=_fake_loader_metadata_only)
    assert payload["source_mode"] == "live"
    assert payload["fixture"] == {"generator_version": None, "seed": None,
                                  "fixture_sha256": None}
    event = payload["event"]
    assert event["source_mode"] == "live"
    assert event["fixture_provenance"] is None
    assert event["mast_product_id"] == "r0101003003001001001_0001_wfi14_dark"
    assert event["survey_id"] == "1010"
    assert event["detector_id"] == 14
    assert event["sky_coords"]["ra_deg"] == pytest.approx(266.41276, abs=1e-6)
    assert event["sky_coords"]["wcs_version"] == "mast-wcs-1"
    assert payload["signature_valid"] is True
    # Metadata-only: pixels were never loaded, so nothing is screened in.
    assert payload["candidate_detected"] is False
    assert event["verification_level"] == "N0"
    assert payload["report_flags"]["roman_scan"]["level"] == "green"
    src = payload["data_sources"]["roman_telescope"]
    assert src["live_feed"] is True and src["source_mode"] == "live"
    assert src["fixture_sha256"] is None
    mast = src["mast"]
    assert mast["available"] is True
    assert mast["archive_page"] == "https://archive.stsci.edu/missions-and-data/roman"
    assert mast["product"]["product_id"] == event["mast_product_id"]
    assert mast["product"]["origin"] == "STSCI/SOC"
    assert mast["product"]["pixel_analysis"] == "not_run_metadata_only"
    assert len(mast["product"]["content_sha256"]) == 64


def test_live_payload_with_pixels_screens_candidate_but_stays_yellow():
    """Downloaded pixels feed the same screen: a bright peak is a
    provisional candidate at N1 -> YELLOW (never RED without calibration)."""
    payload = build_status_payload(seed=2407, source_mode="live",
                                   mast_loader=_fake_loader_with_pixels)
    assert payload["source_mode"] == "live"
    assert payload["candidate_detected"] is True
    assert payload["event"]["verification_level"] == "N1"
    assert payload["report_flags"]["roman_scan"]["level"] == "yellow"
    assert payload["data_sources"]["roman_telescope"]["mast"]["product"]["pixel_analysis"] == "screened"
    snr = payload["event"]["statistical_guarantees"]["snr_local"]
    assert 5.0 <= snr < 1e6  # robust-normalized, no MAD==0 explosion


def test_live_request_falls_back_honestly_when_mast_unavailable():
    """Empty cone / unreachable archive: payload stays synthetic and says
    why - synthetic data is never labelled live."""
    payload = build_status_payload(seed=2407, source_mode="live",
                                   mast_loader=_fake_loader_empty)
    assert payload["source_mode"] == "synthetic"
    assert payload["fixture"]["fixture_sha256"] is not None
    src = payload["data_sources"]["roman_telescope"]
    assert src["live_feed"] is False
    assert src["mast"]["available"] is False
    assert "0 rows" in src["mast"]["reason"]


def _fake_loader_raises(**_kw):
    raise ConnectionError("MAST endpoint unreachable (simulated outage)")


def test_live_request_never_breaks_when_loader_raises():
    """Resilience contract: even a loader that RAISES (network down, DNS
    failure, service 500) must fall back to the synthetic fixture with
    the reason recorded - the live site build can never crash on MAST."""
    payload = build_status_payload(seed=2407, source_mode="live",
                                   mast_loader=_fake_loader_raises)
    assert payload["source_mode"] == "synthetic"
    assert payload["fixture"]["fixture_sha256"] is not None
    src = payload["data_sources"]["roman_telescope"]
    assert src["live_feed"] is False
    assert src["mast"]["available"] is False
    assert "failed safely" in src["mast"]["reason"]
    assert "ConnectionError" in src["mast"]["reason"]


def test_mast_cone_query_retries_transient_failures(monkeypatch):
    """Transient MAST failures are retried with backoff (bounded attempts),
    and a success on a later attempt is returned normally."""
    _am = pytest.importorskip("astroquery.mast")
    import oar.mast_loader as loader_mod

    calls = {"n": 0}

    class _FlakyClient:
        def __init__(self, **_kw):
            pass

        def query_region(self, coord, radius=None):
            calls["n"] += 1
            if calls["n"] < 3:
                raise ConnectionError("transient outage")
            return [_fake_mast_row()]

    monkeypatch.setattr(_am, "MastMissions", _FlakyClient)
    monkeypatch.setattr(loader_mod.time, "sleep", lambda _s: None)
    rows = loader_mod._query_mast_cone(ra_deg=266.4, dec_deg=-29.0,
                                       radius_arcmin=28.0,
                                       mission="roman_wfi", max_rows=5,
                                       timeout_s=0, backoff_s=0.01)
    assert calls["n"] == 3
    assert len(rows) == 1


def test_mast_cone_query_gives_up_after_bounded_attempts(monkeypatch):
    """A permanently down MAST raises after MAST_MAX_ATTEMPTS - it never
    loops forever and never hangs the build."""
    _am = pytest.importorskip("astroquery.mast")
    import oar.mast_loader as loader_mod

    calls = {"n": 0}

    class _DownClient:
        def __init__(self, **_kw):
            pass

        def query_region(self, coord, radius=None):
            calls["n"] += 1
            raise TimeoutError("MAST hung")

    monkeypatch.setattr(_am, "MastMissions", _DownClient)
    monkeypatch.setattr(loader_mod.time, "sleep", lambda _s: None)
    with pytest.raises(TimeoutError):
        loader_mod._query_mast_cone(ra_deg=266.4, dec_deg=-29.0,
                                    radius_arcmin=28.0, mission="roman_wfi",
                                    max_rows=5, timeout_s=0, backoff_s=0.01)
    assert calls["n"] == loader_mod.MAST_MAX_ATTEMPTS


def test_publish_workflow_mast_healthcheck_is_non_blocking():
    """The GitHub workflow verifies the MAST connection on every build,
    but the check can never gate or break publication (continue-on-error),
    and the published build itself stays offline/synthetic."""
    from pathlib import Path
    workflow = (Path(__file__).resolve().parents[1]
                / ".github" / "workflows" / "publish-live.yml").read_text(encoding="utf-8")
    assert "Verify STScI/MAST connection" in workflow
    assert "continue-on-error: true" in workflow
    assert "load_mast_observation()" in workflow
    assert "python -m oar.build_site site" in workflow  # offline default build
    assert "--source-mode live" not in workflow  # site never depends on MAST


def test_homepage_labels_live_mast_payload():
    """The static banner keeps the synthetic default wording, while the JS
    switches to a payload-driven LIVE notice naming the MAST product."""
    homepage = render_homepage()
    assert "Synthetic demonstration" in homepage
    assert "source-notice" in homepage
    assert "LIVE · STScI/MAST" in homepage
    assert "mastProduct.product_id" in homepage
    assert "data_sources" in homepage
    html_ids = set(re.findall(r'id="([^"]+)"', homepage))
    js_ids = set(re.findall(r"byId\('([^']+)'\)", homepage))
    assert js_ids <= html_ids
    assert "innerHTML" not in homepage


def test_homepage_tabs_and_study_charts():
    """Roman Watch tabs (Project Details / Our Missions / Image Reports with
    Report 02-04 subtabs), the real!=live notice, and payload-driven study
    charts in both image builders. Rendering stays textContent-only."""
    homepage = render_homepage()
    # Name/title + honest-data notice (user wording: real published data
    # need not be live; analyses are auditable, not a simulation).
    assert "<title>Roman Watch" in homepage
    assert "Roman Watch · Open Roman Observatory" in homepage
    assert "Real data need not be live to be real" in homepage
    assert "auditable measurement techniques" in homepage
    assert "This is measurement, not simulation." in homepage
    assert "Synthetic demonstration" in homepage
    assert "not live Roman telemetry" in homepage
    # The banner must stay honest about BOTH simulated reports (01 fixture
    # and 05 seeded sequence) — the pre-Report-05 wording is wrong.
    assert "Synthetic demonstration — Reports 01 and 05" in homepage
    assert "seeded simulated sequence" in homepage
    assert "one report only" not in homepage
    # Three main tabs + panels; missions/images start hidden, project visible.
    for component in (
        'id="tab-project"', 'id="tab-missions"', 'id="tab-images"',
        'data-tab="project"', 'data-tab="missions"', 'data-tab="images"',
        'id="panel-project"', 'id="panel-missions"', 'id="panel-images"',
        'id="project-title"', 'id="missions-title"', 'id="image-reports-title"',
        'data-tab-link="project"', 'data-tab-link="missions"', 'data-tab-link="images"',
    ):
        assert component in homepage, component
    assert 'id="panel-missions" aria-labelledby="tab-missions" hidden' in homepage
    assert 'id="panel-images" aria-labelledby="tab-images" hidden' in homepage
    # Image-report subtabs: telescope visible, solar/vigilante hidden.
    for component in (
        'id="subtab-telescope"', 'id="subtab-solar"', 'id="subtab-vigilante"', 'id="subtab-time-domain"',
        'data-subtab="telescope"', 'data-subtab="solar"', 'data-subtab="vigilante"', 'data-subtab="time-domain"',
        'id="subpanel-telescope"', 'id="subpanel-solar"', 'id="subpanel-vigilante"', 'id="subpanel-time-domain"',
    ):
        assert component in homepage, component
    assert 'id="subpanel-solar" aria-labelledby="subtab-solar" hidden' in homepage
    assert 'id="subpanel-vigilante" aria-labelledby="subtab-vigilante" hidden' in homepage
    assert 'id="subpanel-time-domain" aria-labelledby="subtab-time-domain" hidden' in homepage
    # Panel contents are in the right tabs (order-based).
    i = homepage.index
    assert i('id="panel-missions"') < i('id="stats-title"') < i('id="panel-images"')
    assert i('id="subpanel-telescope"') < i('id="analysis-title"') < i('id="subpanel-solar"')
    assert i('id="subpanel-solar"') < i('id="solar-system-title"') < i('id="subpanel-vigilante"')
    assert i('id="subpanel-vigilante"') < i('id="vigilante-title"') < i('id="subpanel-time-domain"')
    assert i('id="subpanel-time-domain"') < i('id="time-domain-title"') < i('Appendix')
    # Tab JS: switching, keyboard arrows, hash deep-link routing.
    for component in (
        "selectTab", "selectSubtab", "routeForHash", "applyRoute",
        "hashchange", "ArrowRight", "data-tab-link",
        "'solar-system-title'", "'vigilante-title'", "'scan-report'",
    ):
        assert component in homepage, component
    # Study charts built from numeric payload fields in BOTH builders,
    # with the degenerate-threshold caveat labelled, never hidden.
    for component in (
        "studyChart", "entry.background_median_dn", "entry.detection_threshold_dn",
        "entry.peak_smoothed_dn", "entry.brightest_regions", "entry.peak_local_snr",
        "entry.bright_pixel_fraction", "entry.peak_position_px",
        "Study chart — measured pixels", "degenerate (flat) background",
        "card.append(head, views, studyChart(entry), metrics, foot);",
    ):
        assert component in homepage, component
    assert homepage.count("studyChart(entry)") == 2
    # Sky-watch wording (user correction): no missing user table is implied;
    # report data come from the official Roman web / catalogues.
    assert "detection table" not in homepage.lower()
    assert "awaiting table" not in homepage.lower()
    assert "official Roman web" in homepage
    assert "Sky-watch scan" in homepage
    assert "Roman Galactic" in homepage or "Roman WFI" in homepage or "Carina Nebula" in homepage
    assert "Pillars of Creation" not in homepage
    # Docs page carries the new name too (backlink text preserved).
    doc = render_docs_page("# T\n")
    assert "Roman Watch documentation" in doc
    assert "status interface" in doc
    # Safety invariants unchanged.
    html_ids = set(re.findall(r'id="([^"]+)"', homepage))
    js_ids = set(re.findall(r"byId\('([^']+)'\)", homepage))
    assert js_ids <= html_ids
    assert "innerHTML" not in homepage
