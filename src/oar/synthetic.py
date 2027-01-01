"""Small deterministic synthetic fixtures; not flight or calibrated survey data."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac

import numpy as np


# Bump when the fixture generation algorithm changes in a way that alters
# generated values. Recorded in every synthetic event's fixture provenance.
FIXTURE_GENERATOR_VERSION = "oar-synthetic-fixture-v1"


@dataclass(frozen=True)
class SyntheticObservation:
    seed: int
    data: np.ndarray
    var: np.ndarray
    dq: np.ndarray
    detector_ids: np.ndarray
    epoch_mjd: float
    wavelengths_um: np.ndarray
    spectrum: np.ndarray
    resolving_power: float
    cgi_separation_arcsec: np.ndarray
    cgi_contrast_limit: np.ndarray
    cgi_speckles: np.ndarray
    drift_score: float
    blind_seal_sha256: str
    _blind_truth: bool = field(repr=False, compare=False)

    def fixture_sha256(self) -> str:
        """SHA-256 over the generated arrays (not the blind truth).

        Deterministic for a given seed/options, so tests and published
        status snapshots can identify exactly which fixture was screened
        without exposing the blind-injection truth.
        """
        digest = hashlib.sha256()
        digest.update(FIXTURE_GENERATOR_VERSION.encode("utf-8"))
        digest.update(f"|seed={self.seed}|epoch={self.epoch_mjd:.8f}".encode("utf-8"))
        digest.update(f"|blind_seal={self.blind_seal_sha256}".encode("utf-8"))
        for name in ("data", "var", "dq", "detector_ids", "wavelengths_um",
                     "spectrum", "cgi_separation_arcsec", "cgi_contrast_limit",
                     "cgi_speckles"):
            array = np.ascontiguousarray(getattr(self, name))
            digest.update(f"|{name}:{array.dtype}:{array.shape}:".encode("utf-8"))
            digest.update(array.tobytes())
        digest.update(f"|drift={self.drift_score:.17g}".encode("utf-8"))
        return digest.hexdigest()

    def open_blind_audit(self) -> dict[str, object]:
        """Reveal injection truth for post-run scoring only."""
        return {"injection_present": self._blind_truth,
                "seal_sha256": self.blind_seal_sha256,
                "verification": hmac.compare_digest(self.blind_seal_sha256,
                    hashlib.sha256(f"blind:{self.seed}:{int(self._blind_truth)}".encode()).hexdigest())}


def generate_synthetic_observation(seed: int = 2407, *, inject_signal: bool = True,
                                   resolving_power: float = 120.0) -> SyntheticObservation:
    """Generate reproducible 6x3 detector data and compact spectral/CGI fixtures.

    ``data``/``var``/``dq`` have shape (18, 32, 32); detector_ids maps those
    planes to the 6-by-3 focal-plane arrangement. The small size is for tests.
    """
    if not 47 <= resolving_power <= 460:
        raise ValueError("resolving_power must be between 47 and 460")
    rng = np.random.default_rng(seed)
    n_det, height, width = 18, 32, 32
    background = rng.normal(100.0, 2.0, (n_det, height, width))
    var = np.full_like(background, 4.0)
    dq = np.zeros_like(background, dtype=np.uint16)
    # Simulated cosmic rays and bad pixels; bits are documented locally.
    cosmic = rng.random(background.shape) < 0.0008
    dq[cosmic] |= 1
    dq[:, 0, :] |= 2  # edge pixels
    dq[:, :, 0] |= 2
    data = background.copy()
    # Charge persistence from a bright source in detector 4 into a later frame.
    data[3, 15:18, 15:18] += 18.0
    dq[3, 15:18, 15:18] |= 4
    if inject_signal:
        data[0, 16, 16] += 14.0

    wavelengths = np.linspace(0.48, 2.30, 300)
    continuum = 1.0 + 0.03 * np.sin(wavelengths * 7.0)
    # Broad synthetic feature, deliberately resolvable at the selected R.
    line_center = 1.27
    line_sigma = max(line_center / resolving_power * 1.5, 0.004)
    feature = 0.10 * np.exp(-0.5 * ((wavelengths - line_center) / line_sigma) ** 2)
    spectrum = continuum - feature + rng.normal(0, 0.008, wavelengths.size)

    separations = np.linspace(0.15, 1.5, 80)
    # Separation-dependent model: contrast floor plus correlated speckle residuals.
    baseline = 2e-9 + 2e-7 * np.exp(-separations / 0.22)
    speckles = np.abs(rng.normal(0, 1, separations.size)) * (5e-8 * np.exp(-separations / 0.5))
    contrast_limit = baseline + speckles
    blind_truth = bool(inject_signal)
    seal = hashlib.sha256(f"blind:{seed}:{int(blind_truth)}".encode()).hexdigest()
    return SyntheticObservation(
        seed=seed, data=data, var=var, dq=dq, detector_ids=np.arange(1, 19),
        epoch_mjd=61200.0 + seed % 1000 / 10_000, wavelengths_um=wavelengths,
        spectrum=spectrum, resolving_power=float(resolving_power),
        cgi_separation_arcsec=separations, cgi_contrast_limit=contrast_limit,
        cgi_speckles=speckles, drift_score=float(np.clip(rng.normal(0.08, 0.025), 0, 1)),
        blind_seal_sha256=seal, _blind_truth=blind_truth,
    )
