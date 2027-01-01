# Catalogs and APIs

## SkyBoT (IMCCE) cone search — programmatic, tested
GET https://ssp.imcce.fr/webservices/skybot/api/conesearch.php
Params: -ep=YYYY-MM-DD (or JD), -ra=deg, -dec=deg, -rd=radius_deg (or -rs arcsec / -rm arcmin),
-mime=json, -output=basic|object|obs|all, -observer=500 (geocenter default),
-filter=120 (max positional error arcsec), -objFilter=111 (asteroids+planets+comets;
110=asteroids+planets), -refsys=EQJ2000, -from=<shorttag>
JSON fields: Num, Name, RA (hms), DEC (dms), Class, VMag (mag), Err (arcsec),
d (arcsec, offset from cone centre), dRA/dDEC (arcsec/h), dg (ua, geocentric AU),
dh (ua, heliocentric AU).
Header: User-Agent with app tag. One call per epoch; ephemeris is for 00:00 UTC
of -ep date unless a full datetime/JD is given.

## MPC MPChecker (manual web form)
https://www.minorplanetcenter.net/db_search (MPChecker; current CGI:
https://data.minorplanetcenter.net/cgi-bin/checkmp.cgi). Fields: Date UT
(0.01 d precision), RA J2000 as `HH MM` / `HH MM SS.dd`, Dec as `sDD MM`,
radius arcmin 5-300 (default 15; nearly-numberable up to 900), limiting mag V
(default 20.0; set >=1 mag fainter than your limit), observatory code
(default 500), motion units, packed/unpacked designations.
Operational limitation observed in practice: scripted non-form calls to the
legacy endpoint are rejected by WebCS ("Invalid data... unsupported"). The
supported workflow is the interactive form — do not rely on scripted GET
calls; use SkyBoT for automation and tell the user to use the form
interactively.

## JPL Small-Body Database (confirmation only — not queried by the scripts)
SkyBoT/IMCCE ephemerides are the automation source above (IMCCE LTE
ephemerides with MPC/ASTORB data sources); they are NOT JPL ephemerides.
Optionally confirm a matched object's identity/class/orbit afterwards via
SBDB Lookup (by designation/name/SPK-ID) or the SBDB Query API
(ssd-api.jpl.nasa.gov). Never imply JPL was queried when it was not.

## Other catalogs (mention as checks, query when data available)
ZTF, Pan-STARRS, NEOWISE/WISE (moving-object detections), Rubin/LSST
(commissioning alerts). Only cite a match actually retrieved.
