#!/usr/bin/env python3
"""Per-night finder charts (PNG, Pillow only) for a vigilante report.

Usage:
  python3 make_report_images.py --ephemerides skybot.json \
      --crossmatch crossmatch.json --out-dir report-images \
      --ra-deg 37.5 --dec-deg -5.25 --radius-deg 1.0
SkyBoT JSON {date: rows}; crossmatch JSON from crossmatch_detections.py.
Cyan = catalogued TNO/KBO; grey = other catalogued objects; red = detections
classified candidate/indeterminate; green = detections matched to catalog.
Each chart: centre crosshair, 0.5/1.0 deg rings, North up, East left.
"""
import argparse, json, math, os
from PIL import Image, ImageDraw, ImageFont

def parse_hms(s):
    p = s.strip().split(); return (int(p[0]) + int(p[1])/60 + float(p[2])/3600)*15.0
def parse_dms(s):
    s = s.strip(); sign = -1 if s.startswith("-") else 1
    p = s.lstrip("+-").split(); return sign*(int(p[0]) + int(p[1])/60 + float(p[2])/3600)
def is_tno(cls):
    return any(k in str(cls) for k in ("KBO", "TNO", "Transnept", "Scattered", "Detached", "Resonant", "Centaur"))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ephemerides", required=True)
    ap.add_argument("--crossmatch", default=None)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--ra-deg", type=float, required=True)
    ap.add_argument("--dec-deg", type=float, required=True)
    ap.add_argument("--radius-deg", type=float, default=1.0)
    ap.add_argument("--size", type=int, default=1000)
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    eph = json.load(open(a.ephemerides))
    xm = json.load(open(a.crossmatch)) if a.crossmatch else []
    try:
        font = ImageFont.load_default(size=18)
    except TypeError:
        font = ImageFont.load_default()
    W = H = a.size
    cosd = math.cos(math.radians(a.dec_deg))
    def xy(ra, dec):
        x = W/2 - ((ra - a.ra_deg + 540) % 360 - 180) * cosd / a.radius_deg * (W/2)
        y = H/2 - (dec - a.dec_deg) / a.radius_deg * (H/2)
        return x, y
    for date, rows in sorted(eph.items()):
        img = Image.new("RGB", (W, H), (10, 14, 26))
        dr = ImageDraw.Draw(img)
        for rr in (0.5, 1.0):
            if rr <= a.radius_deg:
                px = rr/a.radius_deg*(W/2)
                dr.ellipse([W/2-px, H/2-px, W/2+px, H/2+px], outline=(70, 90, 130), width=1)
        dr.line([W/2-14, H/2, W/2+14, H/2], fill=(180, 200, 230), width=2)
        dr.line([W/2, H/2-14, W/2, H/2+14], fill=(180, 200, 230), width=2)
        for r in rows:
            try:
                x, y = xy(parse_hms(r["RA (hms)"]), parse_dms(r["DEC (dms)"]))
            except Exception:
                continue
            if not (-20 <= x <= W+20 and -20 <= y <= H+20): continue
            if is_tno(r.get("Class")):
                dr.ellipse([x-9, y-9, x+9, y+9], outline=(64, 224, 255), width=3)
                dr.text((x+11, y-8), str(r.get("Name")), fill=(64, 224, 255), font=font)
            else:
                dr.ellipse([x-4, y-4, x+4, y+4], outline=(150, 160, 180), width=1)
        for m in xm:
            if str(m.get("date_utc", ""))[:10] != date[:10]: continue
            try:
                x, y = xy(parse_hms(m["ra_hms"]), parse_dms(m["dec_dms"]))
            except Exception:
                continue
            col = (90, 230, 140) if m.get("match") else (255, 90, 90)
            dr.rectangle([x-8, y-8, x+8, y+8], outline=col, width=3)
            dr.text((x+10, y+8), str(m.get("det_id")), fill=col, font=font)
        dr.text((16, 14), f"{date}  RA {a.ra_deg:.2f} Dec {a.dec_deg:.2f}  r={a.radius_deg}deg", fill=(220, 230, 250), font=font)
        dr.text((16, H-34), "cyan=catalogued TNO/KBO  grey=other catalog  green=matched det  red=unmatched det", fill=(170, 185, 210), font=font)
        out = os.path.join(a.out_dir, f"finder-{date[:10]}.png")
        img.save(out)
        print("wrote", out)

if __name__ == "__main__":
    main()
