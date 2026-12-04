#!/usr/bin/env python3
"""Export Nike Run Club runs to out/raw/*.json and out/tcx/*.tcx. Stdlib only.

Token: log in on nike.com, then in DevTools console:
  copy(localStorage.getItem(Object.keys(localStorage).find(k => k.startsWith('oidc.user'))))
and save it with: pbpaste > .nike_token.json   (valid ~1h, rerun resumes)
"""
import bisect, json, math, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

API = "https://api.nike.com"
OUT = Path("out")
GPS_DISTANCE = set()  # run ids whose GPS track is more complete than NRC's distance


def load_token(path=".nike_token.json"):
    d = json.loads(Path(path).read_text())
    left = d["expires_at"] - time.time()
    if left < 60:
        sys.exit("Nike token expired: copy a fresh one from nike.com (see header of this file).")
    print(f"token valid for {int(left // 60)} min")
    return d["access_token"]


def get(token, path):
    req = urllib.request.Request(API + path, headers={"Authorization": "Bearer " + token, "User-Agent": "Mozilla/5.0"})
    for _ in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                sys.exit("401: token expired mid-run. Refresh .nike_token.json and rerun; finished runs are kept.")
            if e.code != 429:
                raise
            time.sleep(60)
    raise RuntimeError("still rate limited after retries")


def list_activities(token):
    before = "*"
    while before:
        page = get(token, f"/plus/v3/activities/before_id/v3/{before}?limit=30&types=run%2Cjogging&include_deleted=false")
        yield from page["activities"]
        before = page["paging"].get("before_id")


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def to_tcx(a):
    m = {x["type"]: x["values"] for x in a.get("metrics", [])}
    if len(m.get("latitude", [])) < 20:  # ponytail: a few stray fixes make Strava compute ~0 km; treat as no GPS
        m.pop("latitude", None), m.pop("longitude", None)
    series = {k: ([v["start_epoch_ms"] for v in m.get(k, [])], [v["value"] for v in m.get(k, [])])
              for k in ("latitude", "longitude", "elevation", "heart_rate")}
    dist = m.get("distance", [])
    if a["id"] in GPS_DISTANCE:  # NRC started late; rebuild distance deltas (km) from the GPS track
        lat, lon = m["latitude"], m["longitude"]
        dist = [{"end_epoch_ms": lat[i]["start_epoch_ms"], "value": 2 * 6371 * math.asin(math.sqrt(
            math.sin(math.radians(lat[i]["value"] - lat[i - 1]["value"]) / 2) ** 2
            + math.cos(math.radians(lat[i - 1]["value"])) * math.cos(math.radians(lat[i]["value"]))
            * math.sin(math.radians(lon[i]["value"] - lon[i - 1]["value"]) / 2) ** 2))} for i in range(1, len(lat))]
    dist_t = [v["end_epoch_ms"] for v in dist]
    dist_cum, total = [], 0.0
    for v in dist:
        total += v["value"]
        dist_cum.append(total * 1000)
    if dist_t:  # 0 m at start, so single-sample (manually logged) runs still have 2 trackpoints
        dist_t.insert(0, a["start_epoch_ms"])
        dist_cum.insert(0, 0.0)

    def last(times, vals, t):
        i = bisect.bisect_right(times, t) - 1
        return vals[i] if i >= 0 else None

    # ponytail: one point per sample timestamp, forward-filled; pauses (moments) ignored, Strava infers moving time
    times = sorted(set(series["latitude"][0] or dist_t) | set(series["heart_rate"][0]))
    pts = []
    for t in times:
        p = [f"<Time>{iso(t)}</Time>"]
        lat, lon = last(*series["latitude"], t), last(*series["longitude"], t)
        if lat is not None and lon is not None:
            p.append(f"<Position><LatitudeDegrees>{lat}</LatitudeDegrees><LongitudeDegrees>{lon}</LongitudeDegrees></Position>")
        if (ele := last(*series["elevation"], t)) is not None:
            p.append(f"<AltitudeMeters>{ele:.1f}</AltitudeMeters>")
        if (d := last(dist_t, dist_cum, t)) is not None:
            p.append(f"<DistanceMeters>{d:.1f}</DistanceMeters>")
        if (hr := last(*series["heart_rate"], t)) is not None:
            p.append(f"<HeartRateBpm><Value>{int(hr)}</Value></HeartRateBpm>")
        pts.append("<Trackpoint>" + "".join(p) + "</Trackpoint>")

    cal = sum(v["value"] for v in m.get("calories", []))
    name = escape(a.get("tags", {}).get("com.nike.name", ""))
    start = iso(a["start_epoch_ms"])
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">
<Activities><Activity Sport="Running"><Id>{start}</Id>
<Lap StartTime="{start}"><TotalTimeSeconds>{a["active_duration_ms"] / 1000:.1f}</TotalTimeSeconds>
<DistanceMeters>{total * 1000:.1f}</DistanceMeters><Calories>{int(cal)}</Calories>
<Intensity>Active</Intensity><TriggerMethod>Manual</TriggerMethod>
<Track>{"".join(pts)}</Track></Lap>
<Notes>{name}</Notes></Activity></Activities></TrainingCenterDatabase>
"""


def main():
    token = load_token(*sys.argv[1:2])
    (OUT / "raw").mkdir(parents=True, exist_ok=True)
    (OUT / "tcx").mkdir(exist_ok=True)
    new = 0
    for i, s in enumerate(list_activities(token), 1):
        raw = OUT / "raw" / f"{s['id']}.json"
        if not raw.exists():
            raw.write_text(json.dumps(get(token, f"/sport/v3/me/activity/{s['id']}?metrics=ALL")))
            new += 1
        tcx = OUT / "tcx" / f"{s['id']}.tcx"
        if not tcx.exists():
            tcx.write_text(to_tcx(json.loads(raw.read_text())))
        print(f"\r{i} runs ({new} new)", end="", flush=True)
    print()


if __name__ == "__main__":
    main()
