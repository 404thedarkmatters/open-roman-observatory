# solar-system-vigilante skill (repository copy)

This folder is the in-repository copy of the **solar-system-vigilante** Manus
skill — the observational-astronomy transient-vigilante process, saved in the
repository so the workflow itself is versioned, reviewed and published
alongside the instrument that implements it.

- `SKILL.md` — the skill definition (frontmatter triggers, mandatory rules,
  6-step workflow, mandatory 4-part output order). Load this first.
- `scripts/skybot_conesearch.py` — SkyBoT (IMCCE; MPC/JPL ephemerides) cone
  search per epoch → `{date: rows}` JSON.
- `scripts/crossmatch_detections.py` — detection CSV × ephemeris cross-match,
  tracklet linking and (a)/(b)/(c) classification.
- `scripts/make_report_images.py` — per-night finder-chart PNGs (Pillow only).
- `references/catalogs-and-apis.md` — SkyBoT parameters/fields, MPC MPChecker
  manual-form fields, JPL SBDB notes.
- `references/detection-table-format.md` — the exact CSV the user must supply.
- `references/triage-rules.md` — motion ranges by class, artifact signatures,
  classification/priority rules.
- `templates/report-template.md` — report skeleton in the mandatory order.

## The instrument in this repository

The same process is implemented as importable, tested code in
`src/oar/vigilante.py` (`oar-vigilante-v1`):

- live SkyBoT cone search (`cone_search`) and offline loading of the stored
  ephemerides in `data/vigilante/` (so the Pages build needs no network);
- cross-matching of a user detection table against those ephemerides with
  (a) catalogued / (b) artifact / (c) candidate classification;
- per-night finder charts (generated at build time into
  `assets/vigilante/finder-<date>.png`);
- the homepage "Vigilante scan" section on GitHub Pages.

Rules are unchanged: base everything on user data or verifiable official
catalogs, never invent coordinates/designations/magnitudes/discoveries, and
state exactly what data is missing. Until a detection table is supplied at
`data/vigilante/detections.csv`, the instrument reports the catalog-only
state (`awaiting_user_table`) and claims no detection.
