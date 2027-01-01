"""Auditable, immutable event contracts for OAR-24/7.

This module defines data integrity, not scientific truth. Hashes detect mutation;
they are not digital signatures from a trusted identity.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "3.1"


class SourceMode(str, Enum):
    """Explicit provenance class of the observation behind an event.

    ``synthetic`` is the only mode the bundled fixture pipeline can emit.
    ``live``/``archive`` are reserved for future authorized adapters and must
    never be inferred from a product identifier or URI substring.
    """

    synthetic = "synthetic"
    live = "live"
    archive = "archive"


class Instrument(str, Enum):
    WFI = "WFI"
    CGI = "CGI"


class Mode(str, Enum):
    imaging = "imaging"
    grism = "grism"
    prism = "prism"
    coronagraphy = "coronagraphy"


class VerificationLevel(str, Enum):
    N0 = "N0"
    N1 = "N1"
    N2 = "N2"
    N3 = "N3"
    N4 = "N4"


class ArtifactDecision(str, Enum):
    PASS = "PASS"
    VETO = "VETO"


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SkyCoordinates(FrozenModel):
    ra_deg: float = Field(ge=0, lt=360)
    dec_deg: float = Field(ge=-90, le=90)
    pos_err_arcsec: float = Field(ge=0)
    wcs_version: str = Field(min_length=1)


class StatisticalGuarantees(FrozenModel):
    calibration_status: Literal["calibrated", "uncalibrated"] = "uncalibrated"
    snr_local: float = Field(ge=0)
    global_fdr_q: float = Field(ge=0, le=1)
    conformal_p_value: float = Field(ge=0, le=1)
    bayes_factor_vs_null: float = Field(ge=0)
    model_card_id: str = Field(min_length=1)
    drift_score: float = Field(ge=0, le=1)


class ArtifactCheck(FrozenModel):
    name: str = Field(min_length=1)
    measured_value: float | str | bool
    decision: ArtifactDecision
    detail: str = ""


class BlindInjectionAudit(FrozenModel):
    # Only the seal is carried in an inference-time event. Label and truth are
    # intentionally unavailable until a separate post-run audit.
    seal_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    opened_post_run: bool = False


class Reproducibility(FrozenModel):
    git_commit_sha: str = "unknown"
    container_digest: str = "unknown"
    random_seed: int = Field(ge=0)
    input_uri: str = Field(min_length=1)
    repro_command: str = Field(min_length=1)


class FixtureProvenance(FrozenModel):
    """Deterministic identity of a synthetic fixture (seed + content hash).

    Present exactly when ``source_mode`` is ``synthetic`` so synthetic output
    can never be confused with a live or archive observation.
    """

    generator_version: str = Field(min_length=1)
    seed: int = Field(ge=0)
    fixture_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class EventContract(FrozenModel):
    schema_version: Literal["3.1"] = SCHEMA_VERSION
    event_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    timestamp_utc: datetime
    epoch_mjd: float = Field(ge=0)
    mast_product_id: str = Field(min_length=1)
    survey_id: str = Field(min_length=1)
    source_mode: SourceMode = SourceMode.synthetic
    fixture_provenance: FixtureProvenance | None = None
    instrument: Instrument
    mode: Mode
    detector_id: int | Literal["CGI"]
    sky_coords: SkyCoordinates
    statistical_guarantees: StatisticalGuarantees
    artifact_checks: tuple[ArtifactCheck, ...] = ()
    verification_evidence: tuple[str, ...] = ()
    blind_injection_audit: BlindInjectionAudit
    verification_level: VerificationLevel = VerificationLevel.N0
    reproducibility: Reproducibility
    signature_sha256: str = ""

    @field_validator("timestamp_utc")
    @classmethod
    def require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamp_utc must include a timezone")
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def validate_instrument_mode(self) -> "EventContract":
        if self.source_mode == SourceMode.synthetic and self.fixture_provenance is None:
            raise ValueError("synthetic events require fixture_provenance (generator version, seed, fixture hash)")
        if self.source_mode != SourceMode.synthetic and self.fixture_provenance is not None:
            raise ValueError("fixture_provenance is only valid for synthetic events")
        if self.instrument == Instrument.CGI:
            if self.mode != Mode.coronagraphy or self.detector_id != "CGI":
                raise ValueError("CGI events require coronagraphy mode and detector_id='CGI'")
        elif self.mode == Mode.coronagraphy or not isinstance(self.detector_id, int) or not 1 <= self.detector_id <= 18:
            raise ValueError("WFI events require detector_id 1..18 and a WFI mode")
        return self

    def canonical_payload(self) -> bytes:
        payload = self.model_dump(mode="json", exclude={"signature_sha256"})
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

    def signed(self) -> "EventContract":
        digest = hashlib.sha256(self.canonical_payload()).hexdigest()
        return self.model_copy(update={"signature_sha256": digest})

    def verify_signature(self) -> bool:
        expected = hashlib.sha256(self.canonical_payload()).hexdigest()
        return bool(self.signature_sha256) and hmac.compare_digest(expected, self.signature_sha256)


def deterministic_event_id(ra_deg: float, dec_deg: float, epoch_mjd: float) -> str:
    """Stable identifier from quantized sky position and observation epoch."""
    material = f"{ra_deg:.8f}|{dec_deg:.8f}|{epoch_mjd:.8f}".encode("ascii")
    return hashlib.sha256(material).hexdigest()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
