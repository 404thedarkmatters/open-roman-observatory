# OAR-24/7 — Open Roman Observatory prototype

An auditable, deterministic **prototype** for triaging synthetic Roman-like observations. It does not discover or poll MAST, process actual SOC products, or provide validated astrophysical detections. Verify mission status, public product formats, and archive interfaces against current NASA/STScI documentation before operational use.

## Quick start

```bash
python -m pip install -e '.[test]'
pytest -q
python -m oar.cli
```

The synthetic fixture includes 18 small detector planes mapped as 6×3, DQ flags, a persistence-like artifact, a sampled spectrum, a separation-dependent CGI contrast curve with speckle residuals, drift, and a blind-injection seal. It is a test fixture, not an instrument simulator. The blind-injection truth is available only via the post-run audit method.

Every event declares its provenance explicitly in the signed contract (`schema_version` 3.1): `source_mode: synthetic` plus `fixture_provenance` (generator version, seed, and a SHA-256 over the generated fixture arrays). The CLI status payload mirrors this at the top level (`source_mode`, `generated_at`, `fixture`). Synthetic provenance is never inferred from product IDs or URIs, and the contract rejects synthetic events without fixture provenance — so synthetic output cannot be confused with a live or archive observation.

## Product readers

`src/oar/adapters.py` validates the required `data`, `var`, `dq`, `wcs`, `psf_ref`, and `epoch_mjd` fields and offers context-managed ASDF/FITS readers for a caller-selected URI. Install extras with `pip install -e '.[asdf]'` or `pip install -e '.[fits]'`. The readers use fsspec streams and preserve lazy/file-backed values where the underlying format permits; keep the context open while using arrays. MAST product discovery, authentication, cloud permissions, mission-specific ASDF conventions, and end-to-end remote range-read guarantees are not implemented.

## Scientific boundaries

The cascade runs transparent local SNR and DQ checks before any expensive stage, then applies local catalog matching and deterministic artifact vetoes. No neural model, Bayesian sampler, or validated Roman analysis is implemented. A local Gaussian tail proxy is diagnostic only; without explicit externally calibrated global-FDR and conformal values, the contract uses conservative sentinel values and cannot promote above N1. Supplying calibration values is an integration seam, not evidence that calibration is valid. The report writer uses validated fields only and does not make claims of life or non-human origin.

N3 needs a distinct observation epoch or independent algorithm identity; N4 also requires an external-review identifier and dossier attestation. These are workflow guardrails, not peer review or scientific validation.

## Repository map

- `src/oar/contracts.py`: frozen Pydantic v2 event schema (v3.1, incl. `source_mode`/fixture provenance) and SHA-256 integrity hash.
- `src/oar/adapters.py`: lazy ASDF/FITS product access and required-field validation.
- `src/oar/synthetic.py`: seeded detector/spectrum/CGI fixture generator.
- `src/oar/pipeline.py`: 12 bounded-role agent classes and deterministic cascade.
- `src/oar/sitegen.py` / `src/oar/build_site.py`: tested static-site generation (`python -m oar.build_site site` or `oar-build-site`); emits `index.html`, `docs/index.html`, `status.json`, and a `manifest.json` with source commit, fixture identity, and per-file checksums.
- `tests/`: executable contract, pipeline, and site-generation tests.
- `model_cards/`: model documentation template.
- `.github/workflows/`: no-secrets PR CI and scheduled synthetic Pages deployment, gated on `pytest` passing for the same commit.

Code is Apache-2.0; documentation and report text are CC-BY-4.0.
