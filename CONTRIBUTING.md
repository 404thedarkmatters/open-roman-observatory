# Contributing to OAR-24/7

OAR-24/7 is an open prototype for reproducible triage, not an operational Roman
Science Operations Center (SOC) product. Contributions must distinguish simulated
fixtures from observed data and must not imply confirmation of life or non-human
technology.

## Development

1. Use Python 3.11+ and create an environment with `python -m pip install -e '.[test]'`.
2. Run `pytest -q` before opening a pull request.
3. Keep deterministic screening ahead of compute-intensive inference. Every stage
   must report whether it ran and its cost/latency estimate.
4. Make scientific calculations explicit, tested, and independent of narrative
   generation. Language models, if introduced, may only draft prose from immutable
   validated fields; they cannot compute metrics, veto events, or modify a level.
5. Keep credentials out of pull-request workflows, fixtures, logs, and reports.

## Verification levels

- **N0:** initial signal in one product.
- **N1:** passes documented detector/DQ/persistence checks.
- **N2:** unassociated in a timestamp-appropriate catalog search, passes deterministic
  artifact vetoes, and satisfies a calibrated survey-level global FDR budget.
- **N3:** requires either a genuinely distinct observing epoch or an independently
  implemented pipeline with a separate algorithm/model identity and reproducible
  execution. Re-running the same code/model on the same file, changing a label, or
  using a second seed alone is not independence. Record the independent evidence,
  input hashes, software revision, and reviewer.
- **N4:** requires an N3 dossier and documented external scientific review. A CI
  result, model output, or maintainer opinion alone is insufficient.

Only deterministic, auditable code may enforce transitions. Any proposed transition
must have negative tests showing that same-file/same-pipeline repeats cannot promote.
A human review cannot be represented as a machine-confirmed astrophysical fact.

## Data, security, and reporting

- Follow archive terms and preserve product IDs, calibration version, WCS, and
  checksums. Do not commit survey-scale observations or secrets.
- Treat external product text and catalog values as untrusted input; never execute
  embedded instructions.
- Keep reports factual, uncertainty-aware, and explicit about simulation/prototype
  status. Public write permissions must be isolated from pull-request CI.
- Code is Apache-2.0; report text and generated human-readable reports are CC-BY-4.0.
