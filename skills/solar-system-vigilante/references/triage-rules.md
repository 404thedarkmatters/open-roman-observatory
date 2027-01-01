# Triage rules (diagnostic ranges, not proof)

Motion near opposition (reflex-dominated, circular coplanar approx):
- TNO 30 AU ~4.2 arcsec/h; 40 AU ~3.2; 50 AU ~2.6; 80 AU ~1.7
- Off-opposition rates differ with field coordinates, date and observer:
  always compute the solar elongation for the actual field/date and compare
  with exact-epoch ephemeris rates. Worked example (this project only):
  RA 02h30m / Dec -05°15', 2027-02-10/11/12, elongation ~71-73 deg —
  catalogued KBOs at 36-41 AU moved ~1.88-2.31 arcsec/h, PA ~38-47 deg.
- Main-belt asteroids: often >10 arcsec/h in such geometries, but rates vary
  strongly with geometry — never classify by rate alone; check ephemerides.
- NEO/satellite: tens to thousands arcsec/h, often streaked/single-night.

Artifacts:
- Cosmic ray: single exposure, non-stellar profile, no continuation.
- Hot pixel: fixed detector position across exposures/nights, zero motion.
- Optical ghost: geometry tied to a bright star, often diffuse.
- Variable star: stationary, brightness changes only.

Classification:
(a) catalogued = ephemeris match within combined tolerance + plausible mag.
(b) artifact = fails multi-night linear continuation or stationary/fast.
(c) candidate = detections on >=2 DISTINCT nights (prefer 3), linear
    residuals within errors, class-compatible non-stationary rate
    (0.05-15 arcsec/h for the TNO focus), no catalog match. A same-night-only
    group stays indeterminate; a stationary multi-night group is artifact
    (b). Priority Alta: bright,
    3-night arc, rate in TNO range; Media: 2 nights or faint; Baixa:
    marginal SNR / single-night indeterminate (label indeterminate, do not
    call it a candidate).
