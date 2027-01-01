# Vigilante report — <region> (<window>)

## Report flag (traffic light — always state first)
- GREEN: analysed area with no novelty / no discovery (every detection
  matched a catalogued object, nothing unmatched).
- YELLOW: object(s) detected with doubts — needs reanalysis for confirmation
  (indeterminate/artifact sources, or catalog-only state awaiting the
  user's detection table).
- RED: new object(s) detected — with detailed per-object analysis in this
  report (>=1 candidate (c) with its tracklet motion/magnitude analysis).

## 1. Search summary
- Region J2000, radius, ecliptic lambda/beta, Sun elongation
- Window (UTC/MJD per night), filters, limiting magnitude, observatory code
- Catalogs queried (SkyBoT/MPC ephemerides per epoch) + totals before/after mag cut

## 2. Candidate triage
State explicitly: match tolerance used, the >=2-distinct-nights rule for (c),
the rate window, and the stationary->artifact (b) rule.
| Temporary ID | RA/Dec (J2000) + epoch | Motion (arcsec/h, PA) | Mag / variation | Catalog check | Main hypothesis | Priority |
|---|---|---|---|---|---|---|
Classification legend: (a) catalogued · (b) artifact · (c) follow-up
candidate · indeterminate (unmatched, insufficient nights — never promoted).

## 3. Rejection tests
(run vs pending, per source/class)

## 4. Follow-up plan
(window, aperture rationale from limiting mag, MPC ADES data still needed)

## Images
- finder-<date>.png per night (catalogued TNOs, other catalog objects, detections by class)
- Sources: SkyBoT/IMCCE ephemerides; user detection table <filename/hash>
