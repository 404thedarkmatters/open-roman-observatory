#!/usr/bin/env python3
"""SkyBoT (IMCCE/MPC ephemerides) cone search per epoch.

Usage:
  python3 skybot_conesearch.py --ra-deg 37.5 --dec-deg -5.25 --radius-deg 1.0 \
      --dates 2027-02-10 2027-02-11 2027-02-12 --observer 500 \
      --mag-limit 24.0 --out skybot.json
Each date is queried separately. A bare YYYY-MM-DD is queried at 00:00 UTC;
a full ISO datetime or JD may also be passed as an element of --dates, in
which case the JSON key is that full epoch string and crossmatch scripts must
propagate from THAT epoch (never assume midnight). Output JSON maps the exact
epoch string queried -> rows.
"""
import argparse, json, urllib.parse, urllib.request

def query(epoch, ra, dec, radius, observer):
    params = {"-ep": epoch, "-ra": str(ra), "-dec": str(dec), "-rd": str(radius),
              "-mime": "json", "-output": "basic", "-observer": str(observer),
              "-filter": "120", "-objFilter": "111", "-refsys": "EQJ2000",
              "-from": "solar-system-vigilante-skill"}
    url = "https://ssp.imcce.fr/webservices/skybot/api/conesearch.php?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "solar-system-vigilante-skill/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ra-deg", type=float, required=True)
    ap.add_argument("--dec-deg", type=float, required=True)
    ap.add_argument("--radius-deg", type=float, default=1.0)
    ap.add_argument("--dates", nargs="+", required=True)
    ap.add_argument("--observer", default="500")
    ap.add_argument("--mag-limit", type=float, default=None)
    ap.add_argument("--out", default="skybot.json")
    a = ap.parse_args()
    out = {}
    for ep in a.dates:
        rows = query(ep, a.ra_deg, a.dec_deg, a.radius_deg, a.observer)
        if a.mag_limit is not None:
            kept = [r for r in rows if float(r.get("VMag (mag)", 99)) <= a.mag_limit]
            print(f"{ep}: {len(rows)} in cone, {len(kept)} with V<={a.mag_limit}")
            out[ep] = kept
        else:
            print(f"{ep}: {len(rows)} in cone")
            out[ep] = rows
    json.dump(out, open(a.out, "w"), indent=1)
    print("wrote", a.out)

if __name__ == "__main__":
    main()
