"""Tests for explicit synthetic provenance (source_mode) and site generation.

Covers deployment-report Priority 0/1 items: signed ``source_mode`` with
fixture provenance, contract rejection of ambiguous live/synthetic events,
tested site rendering (routes, JSON, fallback markers, escaping), and the
build manifest.
"""
import hashlib
import json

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
