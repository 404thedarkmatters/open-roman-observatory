"""Solar System vigilante: a real scanning instrument in the OAR package.

This module turns the observational-astronomy transient-vigilante process
into reusable, testable code (also published as the ``solar-system-vigilante``
skill under ``skills/``):

1. SkyBoT (IMCCE, MPC/JPL ephemerides) cone search for a sky region, a set of
   UTC epochs and an observatory code, with a post-filter on apparent
   magnitude. No network access is required at build time when a previously
   queried ephemeris JSON is supplied (``data/vigilante/``).
2. Cross-matching of a user detection table (CSV, see
   ``skills/solar-system-vigilante/references/detection-table-format.md``)
   against those ephemerides, propagating each ephemeris linearly to the
   detection epoch using its SkyBoT dRA/dDEC rates.
3. Source classification following the vigilante rules:
   (a) catalogued object, (b) instrumental artifact / noise,
   (c) real follow-up candidate. Unmatched single-night sources stay
   ``indeterminate`` and are never promoted silently.
4. Per-night finder-chart PNGs (Pillow only) and a report payload in the
   mandatory order: search summary, candidate triage, rejection tests,
   follow-up plan.

Honesty rules enforced here: nothing is invented. If no detection table is
supplied, the instrument reports the catalog-only state (``awaiting_user_table``)
with the ephemeris triage of the region, and makes no claim about the user's
sources. When a table is supplied it is preserved verbatim (SHA-256 recorded)
and every row is classified.

Ephemeris propagation is linear over the queried epochs (adequate for TNOs
over <=3 nights); this limitation is stated in every report it emits.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VIGILANTE_VERSION = "oar-vigilante-v1"
SKYBOT_ENDPOINT = "https://ssp.imcce.fr/webservices/skybot/api/conesearch.php"

# Default search used by the Pages build: the region/window fixed by the user.
DEFAULT_REGION = {
    "ra_deg": 37.5,            # 02h 30m
    "dec_deg": -5.25,          # -05 deg 15'
    "ra_j2000": "02h 30m",
    "dec_j2000": "-05° 15′",
    "radius_deg": 1.0,
    "observer": "500",         # geocenter
    "mag_limit": 24.0,
    "dates": ["2027-02-10", "2027-02-11", "2027-02-12"],
    "focus": "TNOs/KBOs",
}

EPHEMERIS_FILE = (
    "skybot_2027-02-10_12_ra02h30_dec-05d15_r1deg_v24.json"
)

TNO_CLASS_TOKENS = (
    "KBO", "TNO", "Transnept", "Scattered", "Detached", "Resonant", "Centaur",
)

# Apparent-motion plausibility gate for linking a second point of a TNO
# tracklet (arcsec/h). Faster movers are not TNO candidates in this focus.
MAX_TNO_RATE_ARCSEC_H = 15.0
# A matched multi-night group slower than this is effectively stationary:
# a fixed detector position (hot pixel) or a star, i.e. artifact class (b),
# never a TNO candidate. Distant TNOs still move ~1-4 arcsec/h.
MIN_TRACKLET_RATE_ARCSEC_H = 0.05
# Plausible |det_mag - ephemeris V| window for a catalogued match; outside it
# the positional match is flagged for review instead of trusted silently.
MAG_MATCH_TOLERANCE = 2.5


# --------------------------------------------------------------------------
# Coordinate helpers
# --------------------------------------------------------------------------

def parse_hms(s: str) -> float:
    """``HH MM SS.s`` -> RA in degrees."""
    p = str(s).strip().split()
    return (int(p[0]) + int(p[1]) / 60 + float(p[2]) / 3600) * 15.0


def parse_dms(s: str) -> float:
    """``sDD MM SS.s`` -> Dec in degrees."""
    t = str(s).strip()
    sign = -1 if t.startswith("-") else 1
    p = t.lstrip("+-").split()
    return sign * (int(p[0]) + int(p[1]) / 60 + float(p[2]) / 3600)


def parse_dt(s: str) -> datetime:
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc)


def separation_arcsec(ra1: float, dec1: float, ra2: float, dec2: float) -> tuple[float, float, float]:
    """Great-circle-ish small-angle separation; returns (sep, dra, ddec) arcsec."""
    dra = ra_delta_deg(ra1, ra2) * 3600 * math.cos(math.radians((dec1 + dec2) / 2))
    ddec = (dec1 - dec2) * 3600
    return math.hypot(dra, ddec), dra, ddec


def ra_delta_deg(ra1: float, ra2: float) -> float:
    """Shortest signed RA difference ra1-ra2 in degrees, in [-180, 180)."""
    return (ra1 - ra2 + 540.0) % 360.0 - 180.0


def is_tno_class(cls: Any) -> bool:
    text = str(cls or "")
    return any(tok in text for tok in TNO_CLASS_TOKENS)


def _f(row: dict, key: str, default: float = 0.0) -> float:
    try:
        v = row.get(key)
        return default if v is None else float(v)
    except (TypeError, ValueError):
        return default


# --------------------------------------------------------------------------
# SkyBoT cone search (live) + offline ephemeris loading
# --------------------------------------------------------------------------

def skybot_query(epoch: str, ra_deg: float, dec_deg: float, radius_deg: float,
                 observer: str = "500", timeout: int = 60) -> list[dict[str, Any]]:
    """One SkyBoT cone search at ``epoch`` (YYYY-MM-DD, 00:00 UTC, or ISO/JD)."""
    params = {
        "-ep": str(epoch), "-ra": str(ra_deg), "-dec": str(dec_deg),
        "-rd": str(radius_deg), "-mime": "json", "-output": "basic",
        "-observer": str(observer), "-filter": "120", "-objFilter": "111",
        "-refsys": "EQJ2000", "-from": "oar-vigilante",
    }
    url = SKYBOT_ENDPOINT + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "oar-vigilante/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed endpoint
        return json.loads(resp.read().decode("utf-8", "replace"))


def cone_search(ra_deg: float, dec_deg: float, dates: list[str], *,
                radius_deg: float = 1.0, observer: str = "500",
                mag_limit: float | None = None) -> dict[str, list[dict[str, Any]]]:
    """Query SkyBoT once per epoch; optionally post-filter by magnitude."""
    out: dict[str, list[dict[str, Any]]] = {}
    for epoch in dates:
        rows = skybot_query(epoch, ra_deg, dec_deg, radius_deg, observer)
        if mag_limit is not None:
            rows = [r for r in rows if _f(r, "VMag (mag)", 99.0) <= mag_limit]
        out[str(epoch)[:10]] = rows
    return out


def load_ephemerides(path: Path) -> dict[str, list[dict[str, Any]]]:
    """Load a SkyBoT ``{date: rows}`` JSON (see ``data/vigilante/``)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {str(k)[:10]: list(v) for k, v in data.items()}


def filter_by_mag_limit(ephemerides: dict[str, list[dict[str, Any]]],
                        mag_limit: float) -> dict[str, list[dict[str, Any]]]:
    return {
        date: [r for r in rows if _f(r, "VMag (mag)", 99.0) <= mag_limit]
        for date, rows in ephemerides.items()
    }


# --------------------------------------------------------------------------
# Cross-match + classification
# --------------------------------------------------------------------------

def ephemeris_position_at(row: dict[str, Any], epoch_dt: datetime, when: datetime) -> tuple[float, float]:
    """Linearly propagate a SkyBoT row from its epoch using dRA/dDEC (arcsec/h)."""
    ra0, dec0 = parse_hms(row["RA (hms)"]), parse_dms(row["DEC (dms)"])
    dt_h = (when - epoch_dt).total_seconds() / 3600.0
    dra = _f(row, "dRA (arcsec/h)") * dt_h
    ddec = _f(row, "dDEC (arcsec/h)") * dt_h
    ra = ra0 + (dra / 3600.0) / max(math.cos(math.radians(dec0)), 1e-6)
    return ra % 360, dec0 + ddec / 3600.0


def crossmatch_detections(detections: list[dict[str, Any]],
                          ephemerides: dict[str, list[dict[str, Any]]],
                          *, tolerance_arcsec: float = 5.0) -> list[dict[str, Any]]:
    """Match every detection to the nearest ephemeris object of its night.

    Per-object tolerance = max(base, ephemeris Err + detection error).
    Unmatched detections are linked across nights into tracklets; a tracklet
    needs >=2 points with a plausible rate to become a candidate (c),
    otherwise it stays indeterminate.
    """
    dets: list[dict[str, Any]] = []
    for d in detections:
        rec = dict(d)
        rec["_ra"] = parse_hms(rec["ra_hms"])
        rec["_dec"] = parse_dms(rec["dec_dms"])
        rec["_dt"] = parse_dt(rec["date_utc"])
        dets.append(rec)

    epoch_by_date = {
        date: datetime.strptime(date[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        for date in ephemerides
    }

    results: list[dict[str, Any]] = []
    for d in dets:
        date_key = str(d["date_utc"])[:10]
        rows = ephemerides.get(date_key) or []
        epoch_dt = epoch_by_date.get(date_key)
        best: tuple[float, dict, float, float, float] | None = None
        for r in rows:
            ra, dec = ephemeris_position_at(r, epoch_dt, d["_dt"])  # type: ignore[arg-type]
            s, dra, ddec = separation_arcsec(d["_ra"], d["_dec"], ra, dec)
            det_err = _f(d, "ra_err_arcsec", 1.0) or 1.0
            tol = max(tolerance_arcsec, _f(r, "Err (arcsec)") + det_err)
            if best is None or s < best[0]:
                best = (s, r, dra, ddec, tol)
        entry: dict[str, Any] = {
            "det_id": d.get("det_id"), "night": str(d.get("night", "")).strip(),
            "date_utc": d.get("date_utc"), "ra_hms": d.get("ra_hms"),
            "dec_dms": d.get("dec_dms"), "mag": d.get("mag"),
            "filter": d.get("filter"),
        }
        if best and best[0] <= best[4]:
            s, r, dra, ddec, tol = best
            det_mag = _f(d, "mag", float("nan"))
            eph_mag = _f(r, "VMag (mag)", float("nan"))
            dmag = round(det_mag - eph_mag, 2) if det_mag == det_mag and eph_mag == eph_mag else None
            mag_plausible = dmag is None or abs(dmag) <= MAG_MATCH_TOLERANCE
            entry.update(
                match=r.get("Name"), match_class=r.get("Class"),
                separation_arcsec=round(s, 2), tolerance_arcsec=round(tol, 2),
                eph_ra_hms=r.get("RA (hms)"), eph_dec_dms=r.get("DEC (dms)"),
                eph_vmag=r.get("VMag (mag)"), delta_mag=dmag,
                mag_plausible=mag_plausible, classification="catalogued (a)",
                hypothesis="catalogued " + ("TNO/KBO" if is_tno_class(r.get("Class")) else "Solar System object"),
                priority="Baixa",
            )
            if not mag_plausible:
                entry["hypothesis"] += " — positional match but implausible magnitude (Δmag=%s), review" % dmag
        else:
            entry.update(
                match=None,
                nearest=(best[1].get("Name") if best else None),
                nearest_separation_arcsec=(round(best[0], 2) if best else None),
                classification="unmatched",
            )
        results.append(entry)

    # --- tracklet linking for unmatched detections (greedy, tangent plane) ---
    unmatched_idx = [i for i, r in enumerate(results) if r["match"] is None]
    used: set[int] = set()
    tracklets: list[list[int]] = []
    for pos, i in enumerate(unmatched_idx):
        if i in used:
            continue
        group = [i]
        used.add(i)
        for j in unmatched_idx[pos + 1:]:
            if j in used:
                continue
            d0, e = dets[group[0]], dets[j]
            if len(group) >= 2:
                p0, p1 = dets[group[0]], dets[group[1]]
                span_h = (p1["_dt"] - p0["_dt"]).total_seconds() / 3600
                dt_h = (e["_dt"] - p0["_dt"]).total_seconds() / 3600
                if span_h <= 0 or dt_h <= 0:
                    continue
                pra = p0["_ra"] + ra_delta_deg(p1["_ra"], p0["_ra"]) * (dt_h / span_h)
                pdec = p0["_dec"] + (p1["_dec"] - p0["_dec"]) * (dt_h / span_h)
                s, _, _ = separation_arcsec(e["_ra"], e["_dec"], pra, pdec)
                tol = max(tolerance_arcsec, (_f(e, "ra_err_arcsec", 1.0) or 1.0) * 3)
                if s <= tol:
                    group.append(j)
                    used.add(j)
            else:
                dt_h = (e["_dt"] - d0["_dt"]).total_seconds() / 3600
                if dt_h <= 0:
                    continue
                s, _, _ = separation_arcsec(e["_ra"], e["_dec"], d0["_ra"], d0["_dec"])
                if s / dt_h < MAX_TNO_RATE_ARCSEC_H:
                    group.append(j)
                    used.add(j)
        tracklets.append(group)

    for group in tracklets:
        ids = [dets[i].get("det_id") for i in group]
        if len(group) >= 2:
            t0, t1 = dets[group[0]], dets[group[-1]]
            dt_h = (t1["_dt"] - t0["_dt"]).total_seconds() / 3600
            dra = ra_delta_deg(t1["_ra"], t0["_ra"]) * 3600 * math.cos(math.radians(t0["_dec"]))
            ddec = (t1["_dec"] - t0["_dec"]) * 3600
            rate = math.hypot(dra, ddec) / dt_h if dt_h else 0.0
            pa = math.degrees(math.atan2(dra, ddec)) % 360
            nights = {str(dets[i].get("date_utc", ""))[:10] for i in group}
            mags = [float(dets[i]["mag"]) for i in group if dets[i].get("mag") not in (None, "")]
            spread = (max(mags) - min(mags)) if len(mags) >= 2 else None
            # Vigilante rule: a candidate (c) needs a MULTI-NIGHT linear
            # tracklet at a TNO-compatible rate. Same-night-only groups stay
            # indeterminate; stationary groups are artifact (b) signatures
            # (hot pixel / star); implausibly fast groups are rejected too.
            if len(nights) < 2:
                cls, hyp, pri = ("indeterminate (single-night unmatched)",
                                 "indeterminate — same-night only, needs another night", "Baixa")
            elif rate < MIN_TRACKLET_RATE_ARCSEC_H:
                cls, hyp, pri = ("artifact (b)",
                                 "artifact — stationary source (hot pixel/star signature)", "Baixa")
            elif rate >= MAX_TNO_RATE_ARCSEC_H:
                cls, hyp, pri = ("artifact (b)",
                                 "artifact — implausibly fast for the TNO focus (satellite/cosmic-ray signature)", "Baixa")
            else:
                cls, hyp, pri = ("candidate (c)",
                                 "TNO-compatible tracklet (unconfirmed)", "Média")
            for i in group:
                results[i].update(
                    tracklet_ids=ids,
                    tracklet_rate_arcsec_h=round(rate, 3),
                    tracklet_rate_arcsec_day=round(rate * 24, 2),
                    tracklet_pa_deg=round(pa, 1),
                    tracklet_nights=sorted(nights),
                    mag_spread=round(spread, 2) if spread is not None else None,
                    classification=cls, hypothesis=hyp, priority=pri,
                )
        else:
            results[group[0]].update(
                tracklet_ids=ids,
                classification="indeterminate (single-night unmatched)",
                hypothesis="indeterminate — needs a second night",
                priority="Baixa",
            )
    return results


def read_detection_csv(path: Path) -> tuple[list[dict[str, Any]], str]:
    """Read the user detection CSV verbatim; returns (rows, sha256)."""
    raw = Path(path).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
    return rows, digest


# --------------------------------------------------------------------------
# Catalog-only triage (what the instrument reports before any user table)
# --------------------------------------------------------------------------

def catalog_triage(ephemerides: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Per-object triage of the catalogued objects in the cone, per night.

    TNOs/KBOs are listed individually with their SkyBoT motion; the remaining
    objects are summarised by class. Every entry is classification (a).
    """
    entries: list[dict[str, Any]] = []
    for date in sorted(ephemerides):
        rows = ephemerides[date]
        for r in rows:
            if not is_tno_class(r.get("Class")):
                continue
            dra, ddec = _f(r, "dRA (arcsec/h)"), _f(r, "dDEC (arcsec/h)")
            rate = math.hypot(dra, ddec)
            pa = math.degrees(math.atan2(dra, ddec)) % 360 if rate else 0.0
            entries.append({
                "date": date, "name": r.get("Name"), "class": r.get("Class"),
                "ra_hms": r.get("RA (hms)"), "dec_dms": r.get("DEC (dms)"),
                "vmag": r.get("VMag (mag)"), "dg_ua": r.get("dg (ua)"),
                "err_arcsec": r.get("Err (arcsec)"),
                "rate_arcsec_h": round(rate, 3),
                "rate_arcsec_day": round(rate * 24, 2),
                "pa_deg": round(pa, 1),
                "classification": "catalogued (a)",
                "hypothesis": "TNO/KBO (catalogued)",
                "priority": "Baixa",
            })
    return entries


def class_summary(ephemerides: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    """Counts per SkyBoT class for each night (V<=mag-limit rows only)."""
    summary: dict[str, dict[str, Any]] = {}
    for date in sorted(ephemerides):
        counts: dict[str, int] = {}
        for r in ephemerides[date]:
            cls = str(r.get("Class") or "unknown")
            counts[cls] = counts.get(cls, 0) + 1
        summary[date] = {"total": len(ephemerides[date]), "by_class": dict(sorted(counts.items()))}
    return summary


# --------------------------------------------------------------------------
# Finder charts (Pillow only)
# --------------------------------------------------------------------------

def _is_tno(cls: Any) -> bool:
    return is_tno_class(cls)


def render_finder_chart(date: str, rows: list[dict[str, Any]], *,
                        ra_deg: float, dec_deg: float, radius_deg: float,
                        detections: list[dict[str, Any]] | None = None,
                        size: int = 1000) -> bytes:
    """One night's finder chart as PNG bytes.

    Cyan ring = catalogued TNO/KBO (labelled); grey dot = other catalogued
    object; green square = detection matched to catalog; red square =
    unmatched detection. North up, East left; centre crosshair and
    0.5/1.0-degree rings.
    """
    from PIL import Image, ImageDraw, ImageFont  # local import: Pillow is a site extra

    try:
        font = ImageFont.load_default(size=18)
    except TypeError:  # pragma: no cover - older Pillow
        font = ImageFont.load_default()
    W = H = size
    cosd = math.cos(math.radians(dec_deg))

    def xy(ra: float, dec: float) -> tuple[float, float]:
        x = W / 2 - ((ra - ra_deg + 540) % 360 - 180) * cosd / radius_deg * (W / 2)
        y = H / 2 - (dec - dec_deg) / radius_deg * (H / 2)
        return x, y

    img = Image.new("RGB", (W, H), (10, 14, 26))
    dr = ImageDraw.Draw(img)
    for rr in (0.5, 1.0):
        if rr <= radius_deg:
            px = rr / radius_deg * (W / 2)
            dr.ellipse([W / 2 - px, H / 2 - px, W / 2 + px, H / 2 + px],
                       outline=(70, 90, 130), width=1)
    dr.line([W / 2 - 14, H / 2, W / 2 + 14, H / 2], fill=(180, 200, 230), width=2)
    dr.line([W / 2, H / 2 - 14, W / 2, H / 2 + 14], fill=(180, 200, 230), width=2)
    for r in rows:
        try:
            x, y = xy(parse_hms(r["RA (hms)"]), parse_dms(r["DEC (dms)"]))
        except Exception:
            continue
        if not (-20 <= x <= W + 20 and -20 <= y <= H + 20):
            continue
        if _is_tno(r.get("Class")):
            dr.ellipse([x - 9, y - 9, x + 9, y + 9], outline=(64, 224, 255), width=3)
            dr.text((x + 11, y - 8), str(r.get("Name")), fill=(64, 224, 255), font=font)
        else:
            dr.ellipse([x - 4, y - 4, x + 4, y + 4], outline=(150, 160, 180), width=1)
    for m in detections or []:
        if str(m.get("date_utc", ""))[:10] != date[:10]:
            continue
        try:
            x, y = xy(parse_hms(m["ra_hms"]), parse_dms(m["dec_dms"]))
        except Exception:
            continue
        col = (90, 230, 140) if m.get("match") else (255, 90, 90)
        dr.rectangle([x - 8, y - 8, x + 8, y + 8], outline=col, width=3)
        dr.text((x + 10, y + 8), str(m.get("det_id")), fill=col, font=font)
    dr.text((16, 14), f"{date}  RA {ra_deg:.2f} Dec {dec_deg:.2f}  r={radius_deg}deg",
            fill=(220, 230, 250), font=font)
    dr.text((16, H - 34),
            "cyan=catalogued TNO/KBO  grey=other catalog  green=matched det  red=unmatched det",
            fill=(170, 185, 210), font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# --------------------------------------------------------------------------
# Report assembly (mandatory vigilante output order)
# --------------------------------------------------------------------------

def build_vigilante_report(*, ephemerides: dict[str, list[dict[str, Any]]],
                           region: dict[str, Any] | None = None,
                           detections: list[dict[str, Any]] | None = None,
                           detection_sha256: str | None = None,
                           tolerance_arcsec: float = 5.0) -> dict[str, Any]:
    """Assemble the vigilante report payload for the homepage.

    With no detection table this is the honest catalog-only state: the search
    summary, the catalogued TNOs in the cone (all classification (a)), the
    rejection tests that the catalog match already performs, and the
    follow-up inputs still needed. With a table, every row is cross-matched
    and classified (a)/(b)/(c)/indeterminate.
    """
    region = {**DEFAULT_REGION, **(region or {})}
    triage = catalog_triage(ephemerides)
    crossmatch: list[dict[str, Any]] = []
    if detections is not None:
        crossmatch = crossmatch_detections(detections, ephemerides,
                                           tolerance_arcsec=tolerance_arcsec)
    counts = {
        "catalogued_a": sum(1 for r in crossmatch if r["classification"] == "catalogued (a)"),
        "artifact_b": sum(1 for r in crossmatch if r["classification"] == "artifact (b)"),
        "candidate_c": sum(1 for r in crossmatch if r["classification"] == "candidate (c)"),
        "indeterminate": sum(1 for r in crossmatch if str(r["classification"]).startswith("indeterminate")),
    }
    state = "user_table_received" if detections is not None else "awaiting_user_table"
    # Traffic-light report flag (user-specified, per report):
    #   green  = analysed area with no novelty / no discovery;
    #   yellow = object(s) detected with doubts, needing reanalysis for
    #            confirmation (indeterminate/artifact sources, or the
    #            catalog-only state still awaiting the user's table);
    #   red    = new object(s) detected, with detailed per-object analysis
    #            in the crossmatch entries of this report.
    if counts["candidate_c"] > 0:
        flag = {
            "level": "red", "label": "RED — new object(s) detected",
            "meaning": f"{counts['candidate_c']} candidate(s) (c): new object(s) detected — see the detailed per-object analysis in this report's crossmatch entries.",
        }
    elif detections is None:
        flag = {
            "level": "yellow", "label": "YELLOW — detected objects with doubts / awaiting reanalysis",
            "meaning": "Catalog-only state: no user detections classified yet; send the detection table so detected objects can be confirmed or rejected by reanalysis.",
        }
    elif counts["indeterminate"] > 0 or counts["artifact_b"] > 0:
        flag = {
            "level": "yellow", "label": "YELLOW — detected objects with doubts",
            "meaning": (f"{counts['indeterminate']} indeterminate + {counts['artifact_b']} artifact (b) "
                        "source(s) need reanalysis for confirmation; no new-object candidate."),
        }
    else:
        flag = {
            "level": "green", "label": "GREEN — no novelty / no discovery",
            "meaning": "Analysed area with no novelty: all user detections matched catalogued objects; no discovery.",
        }
    return {
        "instrument": "oar-vigilante",
        "instrument_version": VIGILANTE_VERSION,
        "state": state,
        "report_flag": flag,
        "skill": "skills/solar-system-vigilante/",
        "search_summary": {
            "region_ra_j2000": region["ra_j2000"],
            "region_dec_j2000": region["dec_j2000"],
            "ra_deg": region["ra_deg"],
            "dec_deg": region["dec_deg"],
            "radius_deg": region["radius_deg"],
            "dates": region["dates"],
            "observer": str(region["observer"]),
            "mag_limit": region["mag_limit"],
            "focus": region["focus"],
            "catalog_source": "SkyBoT (IMCCE) — MPC/JPL ephemerides, EQJ2000",
            "per_night": class_summary(ephemerides),
        },
        "catalog_tno_triage": triage,
        "crossmatch": crossmatch,
        "counts": counts,
        "detection_table_sha256": detection_sha256,
        "tolerance_arcsec": tolerance_arcsec,
        "rejection_tests": [
            {"test": "Catalog cross-match (SkyBoT/MPC ephemerides)",
             "status": "run" if detections is not None else "run (catalog-only)",
             "detail": "Every catalogued object in the cone is listed; user detections are matched within tolerance when a table is supplied."},
            {"test": "Old-image comparison",
             "status": "pending_user_data",
             "detail": "Requires the user's detection table/images to test persistence outside the 3-night window."},
            {"test": "Light curve (magnitude scatter)",
             "status": "pending_user_data" if detections is None else "partial",
             "detail": "Needs per-night magnitudes with errors from the detection table."},
            {"test": "Diurnal parallax (distance sanity)",
             "status": "pending_user_data",
             "detail": "Needs a real observatory code/topocentric data; default 500 is geocentric."},
            {"test": "Artificial satellite check",
             "status": "screened_by_rate",
             "detail": "Tracklet linking rejects rates >= 15 arcsec/h for the TNO focus; streaked/satellite signatures need the user's images."},
        ],
        "follow_up": {
            "best_window": "Continue nightly while the tracklet arc is < 7 days; for TNOs at V~24 schedule the deepest stack first.",
            "minimum_aperture_note": "Aperture guidance is only issued from the user's real limiting magnitude/exposure in the detection table.",
            "mpc_submission_needs": [
                "internal designation (temporary, assigned by the observer)",
                "RA/Dec (J2000) with UTC epoch per observation",
                "magnitude, filter and uncertainties (mag/RA/Dec errors)",
                "observatory code and observer/measurer names (ADES/MPC format)",
            ],
            "awaiting": (
                None if detections is not None else
                "User detection table (CSV) for 2027-02-10/11/12 — see "
                "skills/solar-system-vigilante/references/detection-table-format.md. "
                "No detection is claimed until it arrives."
            ),
        },
        "limitations": (
            "Ephemeris positions are propagated linearly from 00:00 UTC of each "
            "night using SkyBoT dRA/dDEC rates (adequate for TNOs over <=3 nights). "
            "Cross-matching is diagnostic triage, not a discovery claim."
        ),
    }


def build_vigilante_section(repo_root: Path, *, region: dict[str, Any] | None = None,
                            detections_csv: Path | None = None,
                            tolerance_arcsec: float = 5.0) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Build the homepage vigilante section from the bundled ephemerides.

    Returns (report_payload, asset_bytes) where asset_bytes maps
    site-relative finder-chart paths to PNG bytes. Reads the stored SkyBoT
    JSON under ``data/vigilante/`` so the Pages build needs no network; if a
    user detection CSV is present it is cross-matched and classified.
    """
    region = {**DEFAULT_REGION, **(region or {})}
    eph_path = Path(repo_root) / "data" / "vigilante" / EPHEMERIS_FILE
    ephemerides = filter_by_mag_limit(load_ephemerides(eph_path), float(region["mag_limit"]))
    detections, sha = None, None
    if detections_csv is not None and Path(detections_csv).is_file():
        detections, sha = read_detection_csv(Path(detections_csv))
    report = build_vigilante_report(
        ephemerides=ephemerides, region=region, detections=detections,
        detection_sha256=sha, tolerance_arcsec=tolerance_arcsec)
    asset_bytes: dict[str, bytes] = {}
    for date in sorted(ephemerides):
        rel = f"assets/vigilante/finder-{date}.png"
        asset_bytes[rel] = render_finder_chart(
            date, ephemerides[date], ra_deg=float(region["ra_deg"]),
            dec_deg=float(region["dec_deg"]), radius_deg=float(region["radius_deg"]),
            detections=report["crossmatch"])
        report.setdefault("finder_charts", []).append(
            {"date": date, "image_url": rel,
             "caption": f"Finder chart {date}: cyan = catalogued TNO/KBO, grey = other catalog objects"
                        + ("; green = matched detection, red = unmatched detection." if detections else ".")})
    return report, asset_bytes
