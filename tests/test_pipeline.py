from dataclasses import FrozenInstanceError

import numpy as np
import pytest

from oar import Instrument, OARPipeline, VerificationLevel, generate_synthetic_observation
from oar.adapters import validate_product_tree
from oar.contracts import EventContract
from oar.pipeline import AGENT_ROLES, BiosignatureSpectroscopist, KnownObjectCataloguer


def test_synthetic_fixture_is_deterministic_and_has_18_detectors():
    first = generate_synthetic_observation(seed=41)
    second = generate_synthetic_observation(seed=41)
    assert first.data.shape == (18, 32, 32)
    assert first.var.shape == first.dq.shape == first.data.shape
    assert np.array_equal(first.data, second.data)
    assert np.array_equal(first.cgi_separation_arcsec, second.cgi_separation_arcsec)
    assert first.wavelengths_um.min() == pytest.approx(0.48)
    assert first.wavelengths_um.max() == pytest.approx(2.30)
    assert len(AGENT_ROLES) == 12


def test_blind_truth_is_not_on_public_inference_record():
    obs = generate_synthetic_observation(seed=8, inject_signal=True)
    result = OARPipeline(random_seed=8).run(obs)
    assert "injection_present" not in result.event.blind_injection_audit.model_dump()
    assert result.event.blind_injection_audit.opened_post_run is False
    assert obs.open_blind_audit()["injection_present"] is True
    scored = OARPipeline(random_seed=8).blind.score_after_run(obs, result.candidate_detected)
    assert scored["recovered"] is True


def test_event_is_signed_immutable_and_detected_at_n2():
    obs = generate_synthetic_observation(seed=12)
    result = OARPipeline(random_seed=12, calibrated_global_fdr_q=0.01,
                         calibrated_conformal_p_value=0.01,
                         calibration_id="heldout-survey-cal-v1").run(obs)
    event = result.event
    assert event.verification_level == VerificationLevel.N2
    assert event.verify_signature()
    with pytest.raises((FrozenInstanceError, ValueError, TypeError)):
        event.verification_level = VerificationLevel.N4
    changed = event.model_copy(update={"verification_level": VerificationLevel.N4})
    assert not changed.verify_signature()
    serialized = event.model_dump_json()
    assert EventContract.model_validate_json(serialized).verify_signature()


def test_cascade_avoids_heavy_stage_when_fast_screen_fails():
    obs = generate_synthetic_observation(seed=17, inject_signal=False)
    result = OARPipeline(random_seed=17).run(obs)
    assert result.candidate_detected is False
    heavy = next(stage for stage in result.stages if stage.stage == "neural_or_heavy_bayes")
    assert heavy.executed is False
    assert result.event.verification_level == VerificationLevel.N0


def test_catalog_match_prevents_n2_and_n3_requires_independence():
    obs = generate_synthetic_observation(seed=19)
    result = OARPipeline(random_seed=19, catalog=[(10.0, -20.0)]).run(obs)
    assert result.event.verification_level == VerificationLevel.N1
    with pytest.raises(ValueError, match="N3 requires"):
        OARPipeline.promote_n3(result.event)

    clear = OARPipeline(random_seed=19, calibrated_global_fdr_q=0.01,
                        calibrated_conformal_p_value=0.01,
                        calibration_id="heldout-survey-cal-v1").run(obs).event
    with pytest.raises(ValueError, match="N3 requires"):
        OARPipeline.promote_n3(clear)
    with pytest.raises(ValueError, match="N3 requires"):
        OARPipeline.promote_n3(clear, independent_pipeline_id=clear.statistical_guarantees.model_card_id)
    n3 = OARPipeline.promote_n3(clear, independent_pipeline_id="independent-codebase-abc")
    assert n3.verification_level == VerificationLevel.N3
    assert n3.verify_signature()
    assert "independent-pipeline:independent-codebase-abc" in n3.verification_evidence
    with pytest.raises(ValueError, match="N4 requires"):
        OARPipeline.promote_n4(n3, external_review_id="", dossier_complete=False)
    n4 = OARPipeline.promote_n4(n3, external_review_id="review-2027-01", dossier_complete=True)
    assert n4.verification_level == VerificationLevel.N4
    assert n4.verify_signature()
    assert "external-review:review-2027-01" in n4.verification_evidence


def test_uncalibrated_local_proxy_cannot_promote_to_n2():
    obs = generate_synthetic_observation(seed=31)
    result = OARPipeline(random_seed=31).run(obs)
    assert result.candidate_detected
    assert result.event.verification_level == VerificationLevel.N1
    assert result.event.statistical_guarantees.global_fdr_q == 1.0
    assert result.event.statistical_guarantees.conformal_p_value == 1.0
    assert result.event.statistical_guarantees.calibration_status == "uncalibrated"
    assert "sentinel values" in result.report["summary"]
    with pytest.raises(ValueError, match="supplied together"):
        OARPipeline(calibrated_global_fdr_q=0.01)


def test_lazy_product_tree_validation_does_not_copy_arrays():
    data = np.zeros((4, 5, 6))
    var = np.ones_like(data)
    dq = np.zeros_like(data, dtype=np.uint16)
    view = validate_product_tree({"data": data, "var": var, "dq": dq,
                                  "wcs": {"version": "test"}, "psf_ref": "psf://ref",
                                  "epoch_mjd": 61234.5})
    assert view.data is data and view.var is var and view.dq is dq
    assert view.epoch_mjd == 61234.5
    with pytest.raises(ValueError, match="missing required fields"):
        validate_product_tree({"data": data})
    with pytest.raises(ValueError, match="shapes must match"):
        validate_product_tree({"data": data, "var": var[:, :, :1], "dq": dq,
                               "wcs": object(), "psf_ref": "ref", "epoch_mjd": 1})


def test_cgi_contract_and_separation_dependent_contrast():
    obs = generate_synthetic_observation(seed=22)
    result = OARPipeline().run(obs, instrument=Instrument.CGI)
    assert result.event.instrument == Instrument.CGI
    assert result.event.detector_id == "CGI"
    assert result.event.mode.value == "coronagraphy"
    assert len(obs.cgi_contrast_limit) == 80
    assert np.ptp(obs.cgi_contrast_limit) > 0


def test_spectral_resolution_and_cone_search():
    spec = BiosignatureSpectroscopist()
    assert spec.line_is_resolvable(1.0, 0.01, 100)
    assert not spec.line_is_resolvable(1.0, 0.001, 100)
    assert not spec.line_is_resolvable(1.0, 0.001, 460)
    cat = KnownObjectCataloguer()
    assert cat.cone_search(10.0, 20.0, [(10.0, 20.0)])
    assert not cat.cone_search(10.0, 20.0, [(10.0, 20.01)])


def test_instrument_contract_rejects_incompatible_detector_mode():
    obs = generate_synthetic_observation()
    with pytest.raises(ValueError):
        OARPipeline().run(obs, instrument=Instrument.WFI, detector_id=19)
