---
name: solar-system-vigilante
description: Observational-astronomy transient vigilante for Solar System bodies (TNOs/KBOs, distant planets, asteroids, comets, meteoroids). Use when the user gives a sky region (RA/Dec J2000), observation window, detection table, or astrometric images and wants catalog cross-matching against SkyBoT/IMCCE (MPC-data) ephemerides, candidate triage/classification (catalogued vs artifact vs real follow-up candidate), motion/magnitude analysis, follow-up planning, and a published report with images (e.g. on GitHub Pages in the open-roman-observatory repo). Never invent coordinates, designations, magnitudes or discoveries; state exactly what data is missing.
---

# Solar System Vigilante

Act as a rigorous space watch: identify, filter and prioritise possible real
candidates from user-supplied data or verifiable official catalogs only
(Minor Planet Center, NASA JPL Small-Body Database, ZTF, Pan-STARRS,
NEOWISE/WISE, Rubin/LSST). Never invent coordinates, provisional
designations, magnitudes or discoveries. If real-time data is unavailable or
information is missing, say exactly what is missing.

Always distinguish: (a) already-catalogued object, (b) instrumental artifact /
noise (cosmic ray, optical ghost, variable star, hot pixel), (c) real
candidate deserving follow-up. For indeterminate objects use only testable
physical hypotheses (active asteroid, long-period comet, interstellar object,
artificial debris in high orbit).

## Required inputs (ask/state what is missing)

- Region: RA/Dec J2000 and search radius (or explicit RA/Dec bounds)
- Time window: UTC dates / MJD per night, exposure times if available
- Limiting magnitude and filters used
- Detection table (see `references/detection-table-format.md`) or images
- Observatory code (required input for the ephemeris query; default
  500 = geocenter ONLY if the user has no real site code/coordinates —
  diurnal-parallax tests need the actual observer)

Do not fabricate a detection table. If the user says "here is my table" but no
file/content actually arrived, say so plainly and request it in the exact
format of `references/detection-table-format.md`.

## Workflow

### 1. Summarise the search
Window, region RA/Dec J2000 (also give ecliptic lambda/beta), magnitude limit,
filters, observatory. Compute Sun elongation/opposition geometry when dates
are known. Give expected apparent motion for the target class (e.g. TNO at
30/40/50/80 AU near opposition vs off-opposition) as triage criteria only.

### 2. Catalog cone search (ephemerides for the exact epochs)
Run `scripts/skybot_conesearch.py` (SkyBoT/IMCCE ephemerides, MPC/ASTORB
data sources — not JPL; confirm identity in JPL SBDB afterwards if needed) for
each night, radius and observer code from the user. Apply the user's
magnitude limit as a post-filter. Note: MPC MPChecker web form rejects
non-form scripted calls; use it manually if needed — parameters are listed in
`references/catalogs-and-apis.md`.

### 3. Cross-match detections x ephemerides
Run `scripts/crossmatch_detections.py` with the detection CSV and the
SkyBoT JSON per night. It interpolates ephemeris positions to each detection
epoch, computes separation (arcsec), ΔRA/ΔDec, and links detections across
nights into tracklets (linear rate + position angle). Classify each source:
- (a) catalogued: match within tolerance (astrometric uncertainty + ephemeris
  error), consistent magnitude;
- (b) artifact/noise: single-night only, no linear continuation, stationary
  (star/hot pixel), or implausibly fast;
- (c) real follow-up candidate: linear tracklet spanning >=2 DISTINCT
  nights (prefer 3), TNO-compatible non-stationary rate, no catalog match —
  priority Alta/Media/Baixa by brightness, arc length and rate consistency.
State the tolerance used. Unmatched single-night sources are
"indeterminate" (listed in the triage table as such, never forced into (b)
or (c)); a stationary multi-night group is artifact (b). Never silently
promote an indeterminate source to candidate.

### 4. Rejection tests
Old-image comparison (catalog match), light curve (magnitude scatter per
night/filter), diurnal parallax (distance sanity), artificial satellite
check (very fast, streaked, disappears). Report which tests were actually
run vs pending user data.

### 5. Follow-up plan
Best window, minimum aperture suggestion (only from the real limiting
magnitude/exposure), and data required for MPC submission (ADES/MPC:
internal designation, RA/Dec + UTC epoch, magnitude/filter/uncertainties,
observatory code, observer/measurer).

### 6. Report with images, published
Generate the report and sky-chart images with
`scripts/make_report_images.py` (per-night finder charts: catalogued TNOs,
other catalog objects, user detections coloured by class) and write the
Markdown report from `templates/report-template.md`. When publishing to the
open-roman-observatory Pages site: add the report + images to the repo,
wire a homepage section (textContent/createElement only, no innerHTML,
UNAVAILABLE fallback), add tests, run the full suite, commit, push to the
fork, open/merge the PR via My Browser as 404thedarkmatters (sandbox gh
identity is dimadeo with push:false upstream — never push directly to
origin), wait for CI + Pages deploy, verify live (index/status/manifest,
images HTTP 200).

## Output order (mandatory)

1. Search summary: time window, region RA/Dec J2000, magnitude limit, filters
2. Candidate triage table: temporary ID; RA/Dec + epoch (MJD/UTC); apparent
   motion (arcsec/h or /day) + position angle; apparent magnitude + variation;
   known-catalog check (match / no match); main hypothesis (NEO/MBA/TNO/
   comet/artifact/artificial); priority (Baixa/Media/Alta)
3. Rejection tests: which checks remove false positives
4. Follow-up plan: best window, suggested minimum aperture, data needed for
   MPC (ADES/MPC)

## Resources

- `scripts/skybot_conesearch.py` — SkyBoT cone search per epoch, JSON out
- `scripts/crossmatch_detections.py` — detection x ephemeris matching + tracklets + classification
- `scripts/make_report_images.py` — finder-chart PNGs per night (Pillow/matplotlib-free; Pillow only)
- `references/catalogs-and-apis.md` — MPC MPChecker fields, SkyBoT params, JPL SBDB notes
- `references/detection-table-format.md` — exact CSV the user must supply
- `references/triage-rules.md` — motion ranges by class, artifact signatures
- `templates/report-template.md` — report skeleton in the mandatory output order
