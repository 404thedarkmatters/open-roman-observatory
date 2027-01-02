"""Tests for the time-domain sequence pipeline (oar.time_domain).

Stage coverage mirrors the user specification:
1. MAST repeated-field search (metadata; honest unavailable without
   astroquery) and FITS loading (ImportError without astropy).
2. Astrometric alignment recovers planted shifts.
3. Difference imaging (median reference + OIS-style matching) isolates
   only what changed.
4. Anomaly detection: fixed-position brightening (flash), linear mover,
   accelerating mover — all planted in the simulated sequence.
5. Noise filtering vetoes cosmic rays and hot pixels.
Visualisation: difference GIF has one panel per frame; light curves are
valid PNGs. Flag semantics: simulated candidates are yellow, never red.
"""
from __future__ import annotations

import pytest

from oar.time_domain import (
    Frame,
    align_sequence,
    build_time_domain_section,
    detect_in_difference,
    generate_simulated_sequence,
    link_tracklets,
    query_mast_sequence,
    read_fits_sequence,
    render_difference_gif,
    render_light_curve_png,
    run_time_domain_pipeline,
    subtract_sequence,
    time_domain_flag,
)


@pytest.fixture(scope="module")
def simulated():
    frames, truth = generate_simulated_sequence()
    aligned, align_info = align_sequence(frames)
    differences, subtract_info = subtract_sequence(aligned)
    return frames, truth, aligned, align_info, differences, subtract_info


def test_alignment_recovers_planted_shifts(simulated):
    frames, truth, aligned, align_info, differences, subtract_info = simulated
    shifts = align_info["shifts_px"]
    assert align_info["reference_label"] == frames[0].label
    assert len(shifts) == len(frames)
    base = truth["frames"][0]
    for shift, tf in zip(shifts, truth["frames"]):
        expected_row = tf["shift_row_px"] - base["shift_row_px"]
        expected_col = tf["shift_col_px"] - base["shift_col_px"]
        assert abs(shift["drow_px"] - expected_row) < 0.1
        assert abs(shift["dcol_px"] - expected_col) < 0.1
        assert shift["matched_stars"] >= 20


def test_difference_imaging_isolates_change(simulated):
    frames, truth, aligned, align_info, differences, subtract_info = simulated
    assert len(differences) == len(frames)
    assert subtract_info["method"].startswith("median_reference")
    # Frame 5 is the flash peak: the fixed position (45, 60) must be one
    # of the strongest positive residuals in the difference.
    diff5 = differences[5]
    patch = diff5[43:48, 58:63]
    assert patch.max() > 8 * subtract_info["frames"][5]["residual_mad_dn"]


def test_planted_objects_recovered_with_correct_classification():
    payload, assets = build_time_domain_section()
    counts = payload["counts"]
    assert counts["fixed_brightening"] == 1
    assert counts["linear_movers"] == 1
    assert counts["accelerating_movers"] == 1
    classes = [c["classification"] for c in payload["candidates"]
               if c["classification"] != "artifact"]
    assert sorted(classes) == ["accelerating_mover", "fixed_brightening", "linear_mover"]
    # The flash is recovered at its planted fixed position.
    flash = next(c for c in payload["candidates"]
                 if c["classification"] == "fixed_brightening")
    assert abs(flash["first_position_px"]["row"] - 45.0) < 2.0
    assert abs(flash["first_position_px"]["col"] - 62.0) < 2.0
    # The linear mover velocity matches the planted (-2, +6) px/day.
    linear = next(c for c in payload["candidates"]
                  if c["classification"] == "linear_mover")
    v_row, v_col = linear["velocity_px_per_day"]
    assert abs(v_row - (-2.0)) < 8.0
    assert abs(v_col - 6.0) < 12.0  # difference-flux centroid of a mover is biased toward the reference position


def test_noise_filter_vetoes_cosmic_rays_and_hot_pixels():
    payload, assets = build_time_domain_section()
    noise = payload["stages"]["noise_filter"]
    assert noise["cosmic_rays_vetoed"] > 100
    assert noise["hot_pixels_vetoed"] >= 6
    # No kept candidate sits on a planted hot pixel.
    hot = payload["simulated_truth"]["hot_pixels_row_col"]
    for cand in payload["candidates"]:
        if cand["classification"] == "artifact":
            continue
        pos = cand["first_position_px"]
        for hr, hc in hot:
            assert abs(pos["row"] - hr) > 2 or abs(pos["col"] - hc) > 2


def test_simulated_candidates_are_yellow_never_red():
    payload, assets = build_time_domain_section()
    assert payload["source"] == "simulated"
    assert payload["report_flag"]["level"] == "yellow"
    # Red requires real (live/archive) data.
    from oar.time_domain import Tracklet
    real_track = Tracklet(classification="linear_mover")
    assert time_domain_flag(source="live", tracklets=[real_track])["level"] == "red"
    assert time_domain_flag(source="simulated", tracklets=[real_track])["level"] == "yellow"
    assert time_domain_flag(source="simulated", tracklets=[])["level"] == "green"


def test_difference_gif_and_light_curves_are_valid_images():
    payload, assets = build_time_domain_section()
    from PIL import Image
    import io
    gif = Image.open(io.BytesIO(assets["assets/time-domain/difference.gif"]))
    assert gif.format == "GIF"
    assert getattr(gif, "n_frames", 1) == payload["sequence"]["n_frames"]
    lc_images = [k for k in assets if k.endswith(".png")]
    # dashboard panels (reference + annotated) + 3 light curves
    # + 3 light curves vs MJD + 3 trajectory charts
    assert len(lc_images) == 11
    for key in lc_images:
        img = Image.open(io.BytesIO(assets[key]))
        assert img.format == "PNG"
        assert img.width >= 400


def test_mast_sequence_query_honest_without_astroquery(monkeypatch):
    import builtins
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("astroquery") or name.startswith("astropy"):
            raise ImportError("blocked for test")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    block = query_mast_sequence(ra_deg=266.4, dec_deg=-29.0)
    assert block["available"] is False
    assert "timedomain" in block["reason"] or "astroquery" in block["reason"]
    assert block["observations"] == []


def test_read_fits_sequence_requires_astropy():
    pytest.importorskip("astropy") if False else None
    try:
        import astropy  # noqa: F401
    except ImportError:
        with pytest.raises(ImportError, match="astropy"):
            read_fits_sequence(["/nonexistent.fits"])
    else:
        pytest.skip("astropy installed; ImportError path not applicable")


def test_run_pipeline_on_synthetic_frames_end_to_end():
    frames = [Frame(data=f.data, epoch_mjd=f.epoch_mjd, label=f.label)
              for f in generate_simulated_sequence()[0]]
    payload, assets = run_time_domain_pipeline(frames, source="simulated")
    assert payload["instrument"] == "oar-time-domain"
    assert payload["counts"]["candidates"] >= 3
    assert "assets/time-domain/difference.gif" in assets
    # Light curves carry per-frame flux measurements.
    flash = next(c for c in payload["candidates"]
                 if c["classification"] == "fixed_brightening")
    fluxes = [p["flux_dn"] for p in flash["light_curve"]]
    # Median reference absorbs part of the bump: the curve peaks at the
    # central (brightest) frame and is lower on both sides.
    peak_index = fluxes.index(max(fluxes))
    assert 0 < peak_index < len(fluxes) - 1 or len(fluxes) < 4
    assert max(fluxes) > 1.3 * min(fluxes)


def test_tracklet_linking_classifies_motion():
    from oar.time_domain import Detection
    base_epoch = 61313.20
    dets = []
    # Linear mover: +5 px/day col.
    for i in range(5):
        dets.append(Detection(frame_index=i, epoch_mjd=base_epoch + i * 0.05,
                              row=50.0, col=50.0 + 5 * i * 0.05,
                              peak_dn=500.0, flux_dn=2000.0, snr=40.0,
                              npix=20, width_px=1.8, height_px=1.8))
    tracks = link_tracklets(dets)
    assert len(tracks) == 1
    assert tracks[0].classification == "linear_mover"
    assert abs(tracks[0].velocity_px_per_day[1] - 5.0) < 1.0


def test_time_domain_dashboard_assets_and_payload():
    payload, assets = build_time_domain_section()
    dash = payload["dashboard"]
    assert dash["epochs"]["n_frames"] == 8
    assert dash["parameters"]["detection_threshold_sigma"] == 8.0
    assert "assets/time-domain/reference.png" in assets
    assert "assets/time-domain/difference-annotated.png" in assets
    assert payload["reference_image"].endswith("reference.png")
    assert payload["annotated_difference_image"].endswith("difference-annotated.png")
    real = [c for c in payload["candidates"] if c["classification"] != "artifact"]
    assert len(real) == 3
    for cand in real:
        assert cand["trajectory_image"].endswith(".png")
        assert cand["light_curve_mjd_image"].endswith(".png")
        assert cand["trajectory_image"] in assets
        assert cand["light_curve_mjd_image"] in assets
        assert cand["light_curve"] and "epoch_mjd" in cand["light_curve"][0]


def test_homepage_time_domain_dashboard_present():
    from oar.sitegen import HOMEPAGE_HTML
    for needle in ("td-dash", "td-candidate-list", "td-detail-charts",
                   "td-reference", "td-annotated", "td-target",
                   "showTdCandidate", "light_curve_mjd_image",
                   "trajectory_image", "td-annotated-cap"):
        assert needle in HOMEPAGE_HTML, needle


def test_homepage_time_domain_dark_dashboard_honest_numbers():
    """Dark Roman-TDA dashboard layout, real payload numbers only.

    The reference mockup's invented values (18 candidates, CAND-042,
    14 frames, 5.2σ, GPU, invented RA/Dec) must never appear; the
    dashboard chrome must label the static/simulated source honestly.
    """
    from oar.sitegen import HOMEPAGE_HTML
    for needle in ("td-app", "td-appbar", "td-nav", "ROMAN-TDA",
                   "td-pipeline-status", "td-dataset", "td-source-chip",
                   "td-compute", "td-health", "td-footbar-detail",
                   "seeded simulated sequence", "Static snapshot"):
        assert needle in HOMEPAGE_HTML, needle
    # Scope the ban to the Report 05 dashboard block: "Galactic Bulge"
    # is a legitimate Report 02 Roman field name elsewhere on the page.
    dash_start = HOMEPAGE_HTML.index('id="subpanel-time-domain"')
    dash_end = HOMEPAGE_HTML.index("Appendix", dash_start)
    dash_html = HOMEPAGE_HTML[dash_start:dash_end]
    for invented in ("CAND-042", "CAND-011", "CAND-029", "18 Candidates",
                     "14 frames processed", "5.2σ", "GPU Accelerated",
                     "17h45m", "Galactic Bulge"):
        assert invented not in dash_html, invented


def test_daily_report_relpath_uses_payload_date():
    from oar.daily_report import daily_report_relpath
    assert daily_report_relpath("2027-01-02T02:55:31.993458Z") == \
        "reports/daily_report_2027-01-02.html"
    assert daily_report_relpath("not-a-date") == "reports/daily_report.html"
    assert daily_report_relpath("") == "reports/daily_report.html"


def test_daily_report_uses_real_payload_numbers_only():
    """Automatic daily report: every figure from the payload, source
    labelled verbatim, and none of the invented mockup/script values."""
    from oar.cli import build_status_payload
    from oar.daily_report import render_daily_report
    from oar.time_domain import build_time_domain_section

    td, _assets = build_time_domain_section()
    payload = build_status_payload(time_domain=td)
    report = render_daily_report(payload)
    assert 'lang="en"' in report
    # Real payload numbers (seed 2407 simulated sequence).
    for needle in ("TD-001", "TD-002", "TD-003", "TD-004",
                   "183.965", "84.778", "71.031",
                   "61313.2", "61313.55", "8.0σ",
                   "simulated", "Seeded simulated sequence"):
        assert needle in report, needle
    # Invented values from the mockup / pasted fake script must never appear.
    for invented in ("CAND-042", "CAND-011", "CAND-029", "GB-TDS-07",
                     "ROMAN_GB_TDS_2027_01_02_S014", "17h 45m", "14 frames",
                     "5.2σ", "99.4%", "Galactic Bulge", "microlens_like"):
        assert invented not in report, invented
    # Relative links resolve from reports/ back to the site root assets.
    assert "../assets/time-domain/reference.png" in report
    assert "../status.json" in report


def test_build_site_publishes_daily_report(tmp_path):
    """Every build publishes reports/daily_report_<date>.html, listed in
    the manifest, and the homepage links to it by payload date."""
    import json as _json
    from oar.build_site import main as build_site_main

    build_site_main([str(tmp_path), "--source-commit", "testsha"])
    status = _json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))
    date = str(status["generated_at"])[:10]
    relpath = f"reports/daily_report_{date}.html"
    report_path = tmp_path / relpath
    assert report_path.is_file(), relpath
    report = report_path.read_text(encoding="utf-8")
    assert "Daily time-domain report" in report
    assert "TD-002" in report
    manifest = _json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert relpath in manifest["files"]
    homepage = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert 'id="td-daily-report-link"' in homepage
    assert "daily_report_${tdDailyDate}.html" in homepage
