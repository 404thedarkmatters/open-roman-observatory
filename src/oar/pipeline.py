"""Deterministic OAR-24/7 prototype cascade.

The included estimators are transparent fixture-level statistics, not validated
Roman science pipelines. No LLM or neural inference is invoked here.

Input observations are duck-typed (``data``/``var``/``dq`` planes plus
``epoch_mjd``, ``drift_score`` and ``blind_seal_sha256``): the synthetic
fixture (``source_mode=synthetic``, the default) and real MAST loads
produced by ``oar.mast_loader`` (``source_mode=live``) run through the same
stages. The mode is always explicit - never inferred from a product ID or
URI substring - and live events carry no fixture provenance (the contract
validator enforces this).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
import re
from typing import Any

import numpy as np

from .contracts import (
    ArtifactCheck, ArtifactDecision, BlindInjectionAudit, EventContract,
    FixtureProvenance, Instrument, Mode, Reproducibility, SkyCoordinates,
    SourceMode, StatisticalGuarantees, VerificationLevel, deterministic_event_id,
)
from .synthetic import FIXTURE_GENERATOR_VERSION


@dataclass(frozen=True)
class StageRecord:
    stage: str
    executed: bool
    elapsed_proxy_ms: float
    note: str


@dataclass(frozen=True)
class PipelineResult:
    event: EventContract
    stages: tuple[StageRecord, ...]
    candidate_detected: bool
    vetoed: bool
    report: dict[str, Any]

    @property
    def source_mode(self) -> str:
        """Explicit provenance class (never inferred from ID/URI substrings)."""
        return self.event.source_mode.value


class MastSentinel:
    """Read-only intake gate for already-fetched product metadata."""
    def inspect(self, product_id: str, input_uri: str) -> bool:
        return bool(product_id.strip() and input_uri.strip())


class H4RGCalibrator:
    """Apply DQ/variance-aware checks across all detector planes.

    ``target_clean`` is evaluated at the candidate plane/pixel recorded on
    the observation (``candidate_plane``/``candidate_row``/``candidate_col``
    when present, else the historical synthetic default plane 0 at
    (16, 16)), so a real single-detector MAST plane placed on its own
    detector slot is screened where its data actually are.
    """
    @staticmethod
    def candidate_location(obs: Any) -> tuple[int, int, int]:
        plane = int(getattr(obs, "candidate_plane", 0) or 0)
        row = int(getattr(obs, "candidate_row", 16) or 16)
        col = int(getattr(obs, "candidate_col", 16) or 16)
        return plane, row, col

    def inspect(self, obs: Any) -> dict[str, float | int | bool]:
        valid = np.isfinite(obs.data) & np.isfinite(obs.var) & (obs.var > 0) & (obs.dq == 0)
        plane, row, col = self.candidate_location(obs)
        target_clean = bool(obs.dq[plane, row, col] == 0)
        return {"detector_count": int(obs.data.shape[0]),
                "valid_fraction": float(valid.mean()),
                "target_clean": target_clean}


class BlindInjectionDriftAgent:
    """Expose only the seal during inference; truth is read after the run."""
    def inference_seal(self, obs: Any) -> str:
        return obs.blind_seal_sha256

    def monitor_drift(self, obs: Any) -> float:
        return obs.drift_score

    def score_after_run(self, obs: Any, detected: bool) -> dict[str, object]:
        truth = obs.open_blind_audit()
        return {**truth, "detected": detected,
                "recovered": bool(truth["injection_present"] and detected)}


class DarkMatterMapper:
    """Produce a diagnostic shape-noise/PSF gate; no cosmological map is claimed."""
    def assess(self, psf_ref_available: bool, ellipticity_residual: float) -> dict[str, object]:
        return {"psf_conditioned": psf_ref_available,
                "ellipticity_residual": float(ellipticity_residual),
                "eligible_for_science": bool(psf_ref_available and ellipticity_residual < 0.05)}


class ExoplanetHunter:
    """Summarize WFI/CGI fixture sensitivity without declaring a planet."""
    def assess_cgi(self, obs: Any) -> dict[str, float]:
        return {"inner_working_angle_arcsec": float(obs.cgi_separation_arcsec.min()),
                "outer_working_angle_arcsec": float(obs.cgi_separation_arcsec.max()),
                "median_contrast_limit": float(np.median(obs.cgi_contrast_limit))}


class BiosignatureSpectroscopist:
    """Block unresolved narrow-line inferences using the supplied resolving power."""
    def line_is_resolvable(self, wavelength_um: float, line_width_um: float,
                           resolving_power: float) -> bool:
        if wavelength_um <= 0 or line_width_um <= 0 or resolving_power <= 0:
            return False
        return line_width_um >= wavelength_um / resolving_power

    def compare_hypotheses(self, log_evidence_candidate: float,
                           log_evidence_abiotic: float) -> float:
        """Compute an explicitly provisional log Bayes factor from supplied values."""
        return float(log_evidence_candidate - log_evidence_abiotic)


class AnomalyDetector:
    """Transparent OOD proxy; real deployment requires calibrated held-out data."""
    def score(self, features: list[float], center: list[float], scale: list[float]) -> float:
        if not (len(features) == len(center) == len(scale)) or not features:
            raise ValueError("features, center and scale must have equal nonzero length")
        z = [abs((x - m) / max(abs(s), 1e-12)) for x, m, s in zip(features, center, scale)]
        return float(min(1.0, max(z) / 10.0))


class ArtifactSkeptic:
    """Deterministic local artifact veto; may veto, never upgrade a candidate."""
    def evaluate(self, obs: Any, snr: float) -> tuple[ArtifactCheck, ...]:
        plane, row, col = H4RGCalibrator.candidate_location(obs)
        target_clean = bool(obs.dq[plane, row, col] == 0)
        snr_pass = bool(snr >= 5.0)
        return (
            ArtifactCheck(name="target_dq_clear", measured_value=target_clean,
                          decision=ArtifactDecision.PASS if target_clean else ArtifactDecision.VETO,
                          detail="Candidate pixel DQ mask is clear."),
            ArtifactCheck(name="local_snr_threshold", measured_value=float(snr),
                          decision=ArtifactDecision.PASS if snr_pass else ArtifactDecision.VETO,
                          detail="Prototype threshold is SNR >= 5."),
        )


class KnownObjectCataloguer:
    """Local cone-search stub over explicit coordinates; no remote catalog implied."""
    def cone_search(self, ra_deg: float, dec_deg: float,
                    catalog: list[tuple[float, float]] | None = None,
                    radius_arcsec: float = 1.0) -> bool:
        for ra, dec in catalog or []:
            dra = (ra - ra_deg) * math.cos(math.radians(dec_deg)) * 3600
            ddec = (dec - dec_deg) * 3600
            if math.hypot(dra, ddec) <= radius_arcsec:
                return True
        return False


class SecurityGuardian:
    """Strip active markup and obvious prompt-injection text from untrusted strings."""
    _tags = re.compile(r"<[^>]*>")
    _injection = re.compile(r"(?i)(ignore\s+(all\s+)?previous\s+instructions|reveal\s+secrets|system\s+prompt)")

    def sanitize(self, text: str, limit: int = 2000) -> str:
        cleaned = self._tags.sub("", text)
        cleaned = self._injection.sub("[untrusted instruction removed]", cleaned)
        return " ".join(cleaned.split())[:limit]


class ScientificWriter:
    """Generate a non-sensational report only from validated numeric fields."""
    def write(self, event: EventContract) -> dict[str, str]:
        stats = event.statistical_guarantees
        if stats.calibration_status == "calibrated":
            measurements = (f"Validated input fields report local SNR {stats.snr_local:.2f}, "
                            f"global FDR q={stats.global_fdr_q:.3f}, and conformal p-value "
                            f"{stats.conformal_p_value:.3f}.")
        else:
            measurements = (f"The local SNR proxy is {stats.snr_local:.2f}; no calibrated "
                            "global-FDR or conformal result was supplied (their contract fields "
                            "are conservative sentinel values).")
        return {"title": f"OAR candidate {event.event_id[:12]} ({event.verification_level.value})",
                "summary": (f"A provisional signal was screened. {measurements} These values "
                            "are not a claim of life or non-human origin; independent scientific "
                            "review is required."),
                "event_id": event.event_id}


class LivePublisher:
    """Prepare a compact public record; actual network publication is intentionally absent."""
    def prepare(self, event: EventContract, report: dict[str, str]) -> dict[str, Any] | None:
        if event.verification_level not in (VerificationLevel.N2, VerificationLevel.N3, VerificationLevel.N4):
            return None
        return {"event_id": event.event_id, "verification_level": event.verification_level.value,
                "instrument": event.instrument.value, "report": report}


# Named inventory: exactly the 12 scoped roles in the project specification.
AGENT_ROLES = (
    MastSentinel, H4RGCalibrator, BlindInjectionDriftAgent, DarkMatterMapper,
    ExoplanetHunter, BiosignatureSpectroscopist, AnomalyDetector,
    ArtifactSkeptic, KnownObjectCataloguer, SecurityGuardian,
    ScientificWriter, LivePublisher,
)


class OARPipeline:
    """Budgeted cascade: fast deterministic checks precede any expensive stage."""
    def __init__(self, *, random_seed: int = 2407, fdr_q_max: float = 0.05,
                 calibrated_global_fdr_q: float | None = None,
                 calibrated_conformal_p_value: float | None = None,
                 calibration_id: str | None = None,
                 catalog: list[tuple[float, float]] | None = None,
                 git_commit_sha: str = "unknown", container_digest: str = "unknown") -> None:
        if not 0 < fdr_q_max <= 1:
            raise ValueError("fdr_q_max must be in (0, 1]")
        supplied = (calibrated_global_fdr_q, calibrated_conformal_p_value, calibration_id)
        if any(value is not None for value in supplied) and not all(value is not None for value in supplied):
            raise ValueError("FDR q, conformal p-value, and calibration_id must be supplied together")
        if calibrated_global_fdr_q is not None and not 0 <= calibrated_global_fdr_q <= 1:
            raise ValueError("calibrated_global_fdr_q must be in [0, 1]")
        if calibrated_conformal_p_value is not None and not 0 <= calibrated_conformal_p_value <= 1:
            raise ValueError("calibrated_conformal_p_value must be in [0, 1]")
        self.random_seed = random_seed
        self.fdr_q_max = fdr_q_max
        self.calibrated_global_fdr_q = calibrated_global_fdr_q
        self.calibrated_conformal_p_value = calibrated_conformal_p_value
        self.calibration_id = calibration_id
        self.catalog = catalog or []
        self.git_commit_sha = git_commit_sha
        self.container_digest = container_digest
        self.sentinel = MastSentinel()
        self.calibrator = H4RGCalibrator()
        self.blind = BlindInjectionDriftAgent()
        self.artifact_skeptic = ArtifactSkeptic()
        self.cataloguer = KnownObjectCataloguer()
        self.writer = ScientificWriter()
        self.publisher = LivePublisher()

    def run(self, obs: Any, *, product_id: str = "synthetic-roman-product",
            survey_id: str = "synthetic-survey", input_uri: str = "synthetic://roman/fixture",
            instrument: Instrument = Instrument.WFI, mode: Mode = Mode.imaging,
            ra_deg: float = 10.0, dec_deg: float = -20.0,
            detector_id: int | str = 1, source_mode: SourceMode = SourceMode.synthetic,
            fixture_provenance: FixtureProvenance | None = None,
            wcs_version: str | None = None,
            pos_err_arcsec: float = 0.1,
            timestamp_utc: datetime | None = None) -> PipelineResult:
        """Screen one observation through the deterministic cascade.

        ``source_mode`` defaults to ``synthetic`` (the historical behaviour,
        unchanged for existing callers/tests). Live/archive runs pass
        ``source_mode=SourceMode.live`` (or ``archive``) with real product
        metadata; the event then carries ``fixture_provenance=None`` (or an
        explicitly supplied provenance for synthetic runs). A synthetic run
        without an explicit provenance derives one from the fixture
        observation, exactly as before.
        """
        if not self.sentinel.inspect(product_id, input_uri):
            raise ValueError("product_id and input_uri are required")
        if instrument == Instrument.CGI:
            mode, detector_id = Mode.coronagraphy, "CGI"
        elif not isinstance(detector_id, int) or not 1 <= detector_id <= 18:
            raise ValueError("WFI detector_id must be in 1..18")
        if source_mode != SourceMode.synthetic and fixture_provenance is not None:
            raise ValueError("fixture_provenance is only valid for synthetic events")
        if source_mode == SourceMode.synthetic and fixture_provenance is None:
            fixture_provenance = FixtureProvenance(
                generator_version=FIXTURE_GENERATOR_VERSION,
                seed=obs.seed,
                fixture_sha256=obs.fixture_sha256(),
            )
        plane, row, col = H4RGCalibrator.candidate_location(obs)
        stages: list[StageRecord] = [StageRecord(
            "mast_sentinel", True, 0.1,
            "metadata gate only; no archive polling" if source_mode == SourceMode.synthetic
            else "real MAST product metadata loaded by oar.mast_loader (opt-in live)")]
        cal = self.calibrator.inspect(obs)
        stages.append(StageRecord("h4rg_calibration", True, 0.5, "DQ/variance checks over detector planes"))
        # Candidate location is explicit on the observation (synthetic
        # fixture default: plane 0, pixel (16, 16); MAST loads: the loaded
        # plane's own detector slot at its brightest interior pixel).
        local = obs.data[plane, max(row - 1, 0):row + 2, max(col - 1, 0):col + 2]
        local_var = obs.var[plane, max(row - 1, 0):row + 2, max(col - 1, 0):col + 2]
        snr = max(0.0, float((local.max() - 100.0) / math.sqrt(float(local_var.max()))))
        candidate = bool(cal["target_clean"] and snr >= 5.0)
        stages.append(StageRecord("deterministic_triage", True, 0.2, f"local SNR={snr:.3f}"))

        # Expensive inference is deliberately not invoked before deterministic triage.
        # Record the skipped stage explicitly so cascade budgets remain auditable.
        bayes_factor = 0.0
        stages.append(StageRecord("neural_or_heavy_bayes", False, 0.0,
                                  "not configured; no neural or sampler claim"))
        checks = self.artifact_skeptic.evaluate(obs, snr)
        vetoed = any(check.decision == ArtifactDecision.VETO for check in checks)
        stages.append(StageRecord("artifact_skeptic", True, 0.2, "local deterministic veto checks"))
        matched = self.cataloguer.cone_search(ra_deg, dec_deg, self.catalog)
        stages.append(StageRecord("catalog_cone_search", True, 0.1,
                                  "against caller-provided local coordinates only"))
        # A local Gaussian tail proxy is diagnostic only; it is not a conformal
        # p-value or global-FDR estimate. Uncalibrated values are conservative sentinels.
        local_tail_proxy = float(math.erfc(max(snr, 0.0) / math.sqrt(2.0)))
        q_value = self.calibrated_global_fdr_q if self.calibrated_global_fdr_q is not None else 1.0
        p_value = self.calibrated_conformal_p_value if self.calibrated_conformal_p_value is not None else 1.0
        stages.append(StageRecord("calibration_gate", self.calibration_id is not None, 0.0,
                                  f"calibration_id={self.calibration_id or 'absent'}; diagnostic local-tail proxy={local_tail_proxy:.6g}"))
        level = VerificationLevel.N0
        if candidate and not vetoed and cal["target_clean"]:
            level = VerificationLevel.N1
        if (level == VerificationLevel.N1 and not matched and self.calibration_id is not None
                and q_value <= self.fdr_q_max):
            level = VerificationLevel.N2
        coord = SkyCoordinates(
            ra_deg=ra_deg, dec_deg=dec_deg, pos_err_arcsec=pos_err_arcsec,
            wcs_version=wcs_version or ("synthetic-wcs-1" if source_mode == SourceMode.synthetic
                                        else "mast-wcs-1"))
        event = EventContract(
            event_id=deterministic_event_id(ra_deg, dec_deg, obs.epoch_mjd),
            timestamp_utc=timestamp_utc or datetime.now(timezone.utc), epoch_mjd=obs.epoch_mjd,
            mast_product_id=product_id, survey_id=survey_id, instrument=instrument,
            source_mode=source_mode,
            fixture_provenance=fixture_provenance,
            mode=mode, detector_id=detector_id, sky_coords=coord,
            statistical_guarantees=StatisticalGuarantees(
                calibration_status="calibrated" if self.calibration_id is not None else "uncalibrated",
                snr_local=snr, global_fdr_q=q_value, conformal_p_value=p_value,
                bayes_factor_vs_null=bayes_factor,
                model_card_id=(f"oar-deterministic-fixture-v0.1:{self.calibration_id}"
                               if self.calibration_id else "oar-deterministic-fixture-v0.1-uncalibrated"),
                drift_score=self.blind.monitor_drift(obs)),
            artifact_checks=checks,
            blind_injection_audit=BlindInjectionAudit(seal_sha256=self.blind.inference_seal(obs)),
            verification_level=level,
            reproducibility=Reproducibility(git_commit_sha=self.git_commit_sha,
                container_digest=self.container_digest, random_seed=self.random_seed,
                input_uri=input_uri, repro_command="pytest -q"),
        ).signed()
        report = self.writer.write(event)
        stages.append(StageRecord("structured_report", True, 0.1, "template uses validated numeric fields only"))
        self.publisher.prepare(event, report)
        return PipelineResult(event=event, stages=tuple(stages), candidate_detected=candidate,
                              vetoed=vetoed, report=report)

    @staticmethod
    def promote_n3(event: EventContract, *, independent_pipeline_id: str | None = None,
                   independent_epoch_mjd: float | None = None) -> EventContract:
        """Promote only on distinct algorithm identity or genuinely distinct epoch."""
        independent_algorithm = bool(independent_pipeline_id and
            independent_pipeline_id != event.statistical_guarantees.model_card_id)
        independent_epoch = bool(independent_epoch_mjd is not None and
            abs(independent_epoch_mjd - event.epoch_mjd) > 1e-6)
        if event.verification_level != VerificationLevel.N2 or not (independent_algorithm or independent_epoch):
            raise ValueError("N3 requires an N2 event plus a distinct pipeline or observation epoch")
        evidence = (f"independent-pipeline:{independent_pipeline_id}" if independent_algorithm
                    else f"distinct-epoch-mjd:{independent_epoch_mjd:.8f}")
        return event.model_copy(update={"verification_level": VerificationLevel.N3,
                                        "verification_evidence": (*event.verification_evidence, evidence),
                                        "signature_sha256": ""}).signed()

    @staticmethod
    def promote_n4(event: EventContract, *, external_review_id: str,
                   dossier_complete: bool) -> EventContract:
        if event.verification_level != VerificationLevel.N3 or not external_review_id.strip() or not dossier_complete:
            raise ValueError("N4 requires N3, a review identifier, and a complete review dossier")
        return event.model_copy(update={"verification_level": VerificationLevel.N4,
                                        "verification_evidence": (*event.verification_evidence,
                                            f"external-review:{external_review_id}"),
                                        "signature_sha256": ""}).signed()
