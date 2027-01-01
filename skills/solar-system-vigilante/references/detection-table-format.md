# Detection table format (ask the user for exactly this)

CSV, one row per detection (one row per source per night/exposure):

```csv
det_id,night,date_utc,ra_hms,dec_dms,mag,filter,mag_err,ra_err_arcsec,dec_err_arcsec,snr,fwhm_arcsec,exposure_s,telescope
D01,1,2027-02-10T03:12:00,02 31 26.1,-04 49 02.3,21.6,V,0.15,0.4,0.4,18,1.2,120,0.5m
```

Required: det_id, date_utc (ISO, with time), ra_hms (`HH MM SS.s`), dec_dms
(`sDD MM SS.s`), mag, filter. Strongly recommended: mag_err, position errors,
snr, fwhm, exposure, telescope/observatory code.
Also required as separate workflow inputs (not CSV columns): search radius,
limiting magnitude, and the observatory code used for the ephemeris query
(default 500 = geocenter ONLY when the user has no real site code/coordinates;
diurnal-parallax tests need the actual observer). The `telescope` CSV column
is descriptive metadata; the observer argument given to the cone search is
authoritative for matching. Also ask for any candidate linkage the user
already made between nights.
If the user claims a table was sent but nothing arrived (no file, no pasted
rows), say so explicitly and re-request this format — never reconstruct rows.
