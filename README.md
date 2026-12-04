# nikerunningclub-export

## Aim

Move a full Nike Run Club (NRC) running history to Strava. Strava's official NRC integration only syncs runs recorded after you connect it. It cannot backfill older runs.

## No public NRC API

Nike has no API keys and no developer program. The only way to reach NRC data is the undocumented endpoints that nike.com uses:

- List: `GET https://api.nike.com/plus/v3/activities/before_id/v3/{before_id}?limit=30&types=run%2Cjogging&include_deleted=false`. Start with `before_id=*`, then page with `paging.before_id`. The older `sport/v3/me/activities/after_time/0` returns 404.
- Detail: `GET https://api.nike.com/sport/v3/me/activity/{id}?metrics=ALL`. This returns metric series. `distance` values are per-interval km deltas. `latitude`, `longitude`, `elevation` and `heart_rate` are point samples.

Auth is a Bearer access token from the nike.com web OIDC client. Login uses authorization code + PKCE on accounts.nike.com, which is protected by Kasada bot detection. Embedded or automated browsers get a 403 on `credential_lookup`, so the login cannot be scripted. Do not try to bypass it. The browser keeps the token in localStorage under `oidc.user:https://accounts.nike.com:<client_id>`. It holds `access_token`, `id_token` and `expires_at`, but no `refresh_token`, and it lasts about 1 hour.

To get a token:

1. Log in on nike.com in a normal browser.
2. Run this in the DevTools console:

   ```js
   copy(localStorage.getItem(Object.keys(localStorage).find(k => k.startsWith('oidc.user'))))
   ```

3. Then run this in the repo root:

   ```sh
   pbpaste > .nike_token.json
   ```

Type the `pbpaste` command yourself instead of copying it, or the copy overwrites the token on your clipboard. `.nike_token.json` is gitignored.

## Export

```sh
python3 nrc_export.py            # reads .nike_token.json
python3 nrc_export.py path.json  # or an explicit token file
```

The script needs Python 3 and the standard library only. For each run it writes:

- `out/raw/{id}.json`: the raw NRC detail response. Treat it as the source format for any future importer.
- `out/tcx/{id}.tcx`: Garmin TrainingCenterDatabase v2. Trackpoints carry time, position, altitude, cumulative distance and HR. The lap carries totals (duration, distance, calories), and the NRC run name goes in `<Notes>`.

TCX was chosen over GPX because it carries heart rate and still works for treadmill runs with no GPS.

The script exits when the token is under 60 s from expiry, or on a 401 in the middle of a run. On a 429 it waits 60 s and retries, up to 3 attempts. Rerunning resumes, because existing raw and TCX files are skipped.

Conversion rules in `to_tcx()`:

- A run with fewer than 20 GPS points is exported without positions. A few stray fixes made Strava compute about 0 km.
- A 0 m trackpoint is added at the start time. Single-sample manual NRC entries then still have 2 trackpoints, because Strava rejects a file with 1.
- `GPS_DISTANCE` lists run ids whose distance is rebuilt from the GPS track with the haversine formula. Use it when NRC was started late but GPS (e.g. from another app) covered the whole run.
- Pauses are not encoded. Strava infers moving time itself.

## Strava upload: the web uploader, in batches

Strava API access may require a paid subscription, and the official Strava MCP connector is read-only and cannot upload. So this repo uses the web uploader at https://www.strava.com/upload/select. It takes at most 15 files per batch, 25 MB each. Behaviours to know:

- A file becomes a saved activity as soon as processing ends. The per-activity form and its Save button only edit it, so uploading the same file again creates a duplicate.
- Strava has an upload rate limit it does not document. When hit, it shows "You've exceeded the maximum number of uploads. Please try again later." and lifts after a while.
- Strava marks files with no GPS as indoor/trainer automatically.

Before importing, set Strava Settings → Privacy Controls → Activities to "Only You". Backdated runs then stay out of followers' feeds, and Strava also showed Flybys as "No One". Switch the setting back when the import is done.

## Process

1. Export with `nrc_export.py`.
2. Split `out/tcx/` into chronological folders of 15 files each: `out/strava_batches/NN/`, with files named `YYYY-MM-DD_HHMM_<id8>.tcx`.
3. Upload each folder through the web uploader.
4. Edit each new activity: set the NRC name, set the shoe (NRC tag `shoe_id` mapped to the Strava shoe), set visibility to Only You, and set the indoor flag from NRC tag `location=indoors`. Write NRC weather, temperature, cadence, steps and calories into the description, because Strava has no fields for them.
5. Check every run against NRC: privacy, shoe, indoor flag, description, and distance within 5%.

Steps 2 and 4 are not scripted in this repo. Match activities to NRC runs by start time: Strava may take the start time from the first GPS point, up to about 2.5 min after NRC's start.

## Data quality notes

- NRC can store the same run twice with an identical start time. Upload only one copy.
- Runs recorded without a heart rate sensor have no HR data; it cannot be recovered.
- Runs without GPS have no map on Strava.

A per-run report (`out/strava_import_report.csv`, columns `batch, file, nrc_name, location, km, min, flags, strava_status`) helps track flags and upload status.

## Files

| Path | Purpose |
|---|---|
| `nrc_export.py` | NRC export to raw JSON + TCX (stdlib) |
| `.gitignore` | Ignores `.nike_token.json`, `out/`, `.DS_Store` |
| `out/raw/` | Raw NRC activity JSON, one per run |
| `out/tcx/` | TCX per run |
| `out/strava_batches/NN/` | Chronological upload batches of 15 |
| `out/strava_import_report.csv` | Per-run import/verification report |