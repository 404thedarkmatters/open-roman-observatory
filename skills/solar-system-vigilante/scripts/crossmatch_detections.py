#!/usr/bin/env python3
"""Cross-match a user detection CSV against SkyBoT ephemerides (per-night JSON).

Detection CSV columns (see references/detection-table-format.md):
det_id,night,date_utc,ra_hms,dec_dms,mag,filter[,mag_err,ra_err_arcsec,dec_err_arcsec,snr,...]

Ephemeris JSON: {date: [rows]} as produced by skybot_conesearch.py. Each
night's ephemeris is valid at 00:00 UTC of that date; positions are linearly
propagated to each detection epoch using dRA/dDEC (arcsec/h) — adequate over
<=3 nights for TNOs (state this limitation in the report).

Outputs JSON + a printed triage table. Classification:
 (a) catalogued  - nearest ephemeris object within tolerance, plausible mag
 (b) artifact    - stationary, single-night, or fails linear continuation
 (c) candidate   - multi-night linear tracklet, no catalog match
Single-night unmatched sources are labelled INDETERMINATE, not candidates.
"""
import argparse, csv, json, math
from datetime import datetime, timezone

def parse_hms(s):
    p = s.strip().split()
    return (int(p[0]) + int(p[1])/60 + float(p[2])/3600) * 15.0

def parse_dms(s):
    s = s.strip(); sign = -1 if s.startswith("-") else 1
    p = s.lstrip("+-").split()
    return sign * (int(p[0]) + int(p[1])/60 + float(p[2])/3600)

def parse_dt(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)

def ra_delta_deg(a, b):
    return (a-b+540.0) % 360.0 - 180.0

def sep_arcsec(ra1, dec1, ra2, dec2):
    dra = ra_delta_deg(ra1, ra2)*3600*math.cos(math.radians((dec1+dec2)/2))
    ddec = (dec1-dec2)*3600
    return math.hypot(dra, ddec), dra, ddec

def eph_pos_at(row, when):
    """Propagate a SkyBoT row (valid 00:00 UTC of its night key is handled by caller
    passing row['_epoch_dt']) to `when` using arcsec/h rates."""
    ra0, dec0 = parse_hms(row["RA (hms)"]), parse_dms(row["DEC (dms)"])
    dt_h = (when - row["_epoch_dt"]).total_seconds()/3600.0
    dra = float(row.get("dRA (arcsec/h)", 0) or 0) * dt_h
    ddec = float(row.get("dDEC (arcsec/h)", 0) or 0) * dt_h
    ra = ra0 + (dra/3600.0)/max(math.cos(math.radians(dec0)), 1e-6)
    dec = dec0 + ddec/3600.0
    return ra % 360, dec

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--detections", required=True)
    ap.add_argument("--ephemerides", required=True, help="skybot_conesearch.py JSON {date: rows}")
    ap.add_argument("--tolerance-arcsec", type=float, default=5.0,
                    help="base match tolerance; per-object tolerance = max(this, ephem Err + det err)")
    ap.add_argument("--out", default="crossmatch.json")
    a = ap.parse_args()

    dets = list(csv.DictReader(open(a.detections)))
    for d in dets:
        d["_ra"] = parse_hms(d["ra_hms"]); d["_dec"] = parse_dms(d["dec_dms"])
        d["_dt"] = parse_dt(d["date_utc"])
    eph = json.load(open(a.ephemerides))
    for date, rows in eph.items():
        epoch_dt = datetime.strptime(date[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        for r in rows:
            r["_epoch_dt"] = epoch_dt

    results = []
    for d in dets:
        night = str(d.get("night", "")).strip()
        date_key = d["date_utc"][:10]
        rows = eph.get(date_key) or eph.get(night) or []
        best = None
        for r in rows:
            ra, dec = eph_pos_at(r, d["_dt"])
            s, dra, ddec = sep_arcsec(d["_ra"], d["_dec"], ra, dec)
            det_err = float(d.get("ra_err_arcsec") or 1.0)
            tol = max(a.tolerance_arcsec, float(r.get("Err (arcsec)", 0) or 0) + det_err)
            if best is None or s < best[0]:
                best = (s, r, dra, ddec, tol, ra, dec)
        entry = {"det_id": d["det_id"], "night": night, "date_utc": d["date_utc"],
                 "ra_hms": d["ra_hms"], "dec_dms": d["dec_dms"],
                 "mag": d.get("mag"), "filter": d.get("filter")}
        if best and best[0] <= best[4]:
            s, r, dra, ddec, tol, ra, dec = best
            entry.update(match=r.get("Name"), match_class=r.get("Class"),
                         separation_arcsec=round(s, 2), tolerance_arcsec=round(tol, 2),
                         eph_ra_hms=r.get("RA (hms)"), eph_dec_dms=r.get("DEC (dms)"),
                         eph_vmag=r.get("VMag (mag)"), classification="catalogued (a)")
        else:
            entry.update(match=None,
                         nearest=(best[1].get("Name") if best else None),
                         nearest_separation_arcsec=(round(best[0], 2) if best else None),
                         classification="unmatched")
        results.append(entry)

    # Tracklet linking for unmatched detections: greedy linear fit in tangent plane.
    unmatched = [d for d, r in zip(dets, results) if r["match"] is None]
    tracklets = []
    used = set()
    for i, d in enumerate(unmatched):
        if id(d) in used: continue
        group = [d]; used.add(id(d))
        for e in unmatched[i+1:]:
            if id(e) in used: continue
            # Once the group already holds >=2 points, predict from the first
            # two established points and require agreement within tolerance.
            # With only one point so far, accept a second point only if the
            # implied rate is plausible for the search (<15 arcsec/h here).
            if len(group) >= 2:
                (ra0, dec0), (ra1, dec1) = (group[0]["_ra"], group[0]["_dec"]), (group[1]["_ra"], group[1]["_dec"])
                dt_h = (e["_dt"] - group[0]["_dt"]).total_seconds()/3600
                if dt_h <= 0: continue
                span_h = (group[1]["_dt"]-group[0]["_dt"]).total_seconds()/3600
                if span_h <= 0: continue
                pra = ra0 + ra_delta_deg(ra1, ra0)*(dt_h/span_h)
                pdec = dec0 + (dec1-dec0)*(dt_h/span_h)
                s, _, _ = sep_arcsec(e["_ra"], e["_dec"], pra, pdec)
                tol = max(a.tolerance_arcsec, float(e.get("ra_err_arcsec") or 1.0)*3)
                if s <= tol:
                    group.append(e); used.add(id(e))
            else:
                dt_h = (e["_dt"] - d["_dt"]).total_seconds()/3600
                if dt_h <= 0: continue
                s, _, _ = sep_arcsec(e["_ra"], e["_dec"], d["_ra"], d["_dec"])
                if s/dt_h < 15:  # not an MBA-speed jump for a TNO-focused search
                    group.append(e); used.add(id(e))
        tracklets.append(group)

    for g in tracklets:
        ids = [x["det_id"] for x in g]
        if len(g) >= 2:
            t0, t1 = g[0], g[-1]
            dt_h = (t1["_dt"]-t0["_dt"]).total_seconds()/3600
            dra = ra_delta_deg(t1["_ra"], t0["_ra"])*3600*math.cos(math.radians(t0["_dec"]))
            ddec = (t1["_dec"]-t0["_dec"])*3600
            rate = math.hypot(dra, ddec)/dt_h if dt_h else 0
            pa = math.degrees(math.atan2(dra, ddec)) % 360
            nights = {str(x.get("date_utc",""))[:10] for x in g}
            if len(nights) < 2:
                label, hyp = "indeterminate (single-night unmatched)", "indeterminate - same-night only, needs another night"
            elif rate < 0.05:
                label, hyp = "artifact (b)", "artifact - stationary source (hot pixel/star signature)"
            elif rate >= 15:
                label, hyp = "artifact (b)", "artifact - implausibly fast for the TNO focus"
            else:
                label, hyp = "candidate (c)", "TNO-compatible tracklet (unconfirmed)"
            for x in g:
                r = next(z for z in results if z["det_id"] == x["det_id"])
                r.update(tracklet_ids=ids, tracklet_rate_arcsec_h=round(rate, 3),
                         tracklet_pa_deg=round(pa, 1), tracklet_nights=sorted(nights),
                         hypothesis=hyp, classification=label)
        else:
            r = next(z for z in results if z["det_id"] == g[0]["det_id"])
            r.update(tracklet_ids=ids, classification="indeterminate (single-night unmatched)")

    json.dump(results, open(a.out, "w"), indent=1)
    print(f"{'det_id':<10} {'class':<38} {'match':<16} sep_arcsec  rate_arcsec/h PA")
    for r in results:
        print(f"{r['det_id']:<10} {r['classification']:<38} {str(r.get('match')):<16} "
              f"{r.get('separation_arcsec', r.get('nearest_separation_arcsec'))}  "
              f"{r.get('tracklet_rate_arcsec_h','')} {r.get('tracklet_pa_deg','')}")
    print("wrote", a.out)

if __name__ == "__main__":
    main()
