# OAR-24/7 — Open Roman Observatory prototype

Roman Watch publishes five reports at [thedarkmatters.space](https://thedarkmatters.space/). The hourly GitHub Pages build runs offline. The build timestamp records when the site was generated, not when a telescope took an exposure.

| Report | Default input |
| --- | --- |
| 01 · Roman triage | Seeded synthetic detector fixture |
| 02 · Telescope images | Published images and a labelled synthetic comparison |
| 03 · Solar System | Published spacecraft images |
| 04 · Moving objects | Stored SkyBoT ephemerides and optional local detections |
| 05 · Time domain | Simulated sequence, including the daily report |

The prototype does not establish astrophysical detections. Check each report's provenance in [status.json](https://thedarkmatters.space/status.json) and the build revision and checksums in [manifest.json](https://thedarkmatters.space/manifest.json).

## Quick start

```bash
python -m pip install -e '.[test]'
pytest -q
python -m oar.cli
python -m oar.build_site site
python -m http.server 8000 --directory site
```

The synthetic fixture includes 18 small detector planes mapped as 6×3, DQ flags, a persistence-like artifact, a sampled spectrum, a separation-dependent CGI contrast curve with speckle residuals, drift, and a blind-injection seal. It is a test fixture, not an instrument simulator. The blind-injection truth is available only via the post-run audit method.

## Optional MAST access

Install with `python -m pip install -e '.[test,mast]'` and run `python -m oar.build_site site --source-mode archive` or use `--source-mode live`. Both request a Roman product at build time. Inspect `data_sources.roman_telescope.mast` for metadata and pixel availability. If loading fails the screen falls back to a labelled synthetic fixture. The separate `--time-domain-live` option queries sequence metadata while pixel processing uses simulated frames. The hourly MAST health check does not change the published input.

## Provenance

Synthetic events declare their provenance in the event contract (`schema_version` 3.1) using `source_mode: synthetic` plus `fixture_provenance` (generator version, seed, and a SHA-256 over the generated fixture arrays). The CLI status payload mirrors this at the top level (`source_mode`, `generated_at`, `fixture`). Synthetic provenance is never inferred from product IDs or URIs, and the contract rejects synthetic events without fixture provenance — so synthetic output cannot be confused with a live or archive observation.

## Product readers

`src/oar/adapters.py` validates the required `data`, `var`, `dq`, `wcs`, `psf_ref`, and `epoch_mjd` fields and offers context-managed ASDF/FITS readers for a caller-selected URI. Install extras with `pip install -e '.[asdf]'` or `pip install -e '.[fits]'`. The readers use fsspec streams and preserve lazy/file-backed values where the underlying format permits; keep the context open while using arrays. General archive crawling, authenticated access, cloud permissions, mission-specific ASDF conventions, and end-to-end remote range-read guarantees are not implemented.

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
