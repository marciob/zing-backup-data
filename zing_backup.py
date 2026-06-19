#!/usr/bin/env python3
"""
zing_backup.py — export your own Zing (zing.coach) workout data to JSON + CSV.

Zing is a local-first app: it only bulk-downloads your history from the server at
login, then serves the Fitness Journal from a local cache. So you can't just read
it off the screen. But the data lives behind a known REST endpoint, and any
authenticated request carries the token needed to call it directly.

This script takes a Proxyman/Charles HAR export that contains ONE authenticated
request to zingproduction.com, pulls your Bearer token out of it, and then calls
the API itself to download:

  - your full workout history  (GET /api/v3/workout/workout-results/fetch)
  - the exercise catalog        (GET /api/v3/workout/exercise-templates-versioned)
    ...used only to turn exercise UUIDs into human names.

Output goes to ./zing_export/ as workout_history.json and workout_history.csv.

Usage:
    python3 zing_backup.py path/to/your-capture.har

See README.md for how to produce the HAR (5-minute Proxyman + iPhone setup).
"""
import sys, os, json, base64, csv, gzip, urllib.parse, urllib.request, urllib.error
from datetime import datetime

BASE = "https://zingproduction.com"
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "zing_export")

# Endpoints we already discovered — no guessing required.
EP_HISTORY = "/api/v3/workout/workout-results/fetch"
EP_LIBRARY = "/api/v3/workout/exercise-templates-versioned/?exercises_compat_version=2"


def die(msg):
    print("ERROR:", msg, file=sys.stderr)
    sys.exit(1)


def extract_auth(har_path):
    """Find a Bearer token + the X-Zing-UUID from any zingproduction.com request."""
    with open(har_path) as f:
        har = json.load(f)
    token, uuid = None, None
    for e in har["log"]["entries"]:
        req = e["request"]
        url = req["url"]
        if "zingproduction.com" not in url:
            continue
        for h in req.get("headers", []):
            n = h["name"].lower()
            if n == "authorization" and h["value"].lower().startswith("bearer "):
                token = h["value"].split(" ", 1)[1]
            elif n == "x-zing-uuid":
                uuid = h["value"]
        # fall back to the token in the websocket URL query string
        if not token and "/ws?" in url and "Authorization" in url:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            if "Authorization" in q:
                token = q["Authorization"][0].replace("Bearer ", "")
        if token:
            break
    if not token:
        die("No Zing auth token found in that HAR. Make sure the capture includes "
            "at least one request to zingproduction.com while logged in.")
    # token expiry sanity check
    try:
        p = token.split(".")[1]; p += "=" * (-len(p) % 4)
        claims = json.loads(base64.urlsafe_b64decode(p))
        exp = claims.get("exp")
        if not uuid:
            uuid = claims.get("https://zing.coach/zing_uuid")
        if exp and exp < datetime.now().timestamp():
            die("The token in that HAR has expired. Capture a fresh one and retry.")
    except Exception:
        pass
    return token, uuid


def build_headers(token, uuid):
    h = {
        "Authorization": "Bearer " + token,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "X-Zing-Platform": "ios",
        "X-Zing-App-Version": "1.124.0",
        "Accept-Encoding": "gzip",
        "User-Agent": "FitnessCoach/12068 CFNetwork/3860.600.12 Darwin/25.6.0",
    }
    if uuid:
        h["X-Zing-UUID"] = uuid
    return h


# Always bypass any system/Proxyman proxy so we hit the real API with a valid cert.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(path, headers, method="GET", body=None):
    url = path if path.startswith("http") else BASE + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, headers=headers, method=method, data=data)
    try:
        r = _opener.open(req, timeout=30)
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        return json.loads(raw)
    except urllib.error.HTTPError as ex:
        die(f"{method} {path} -> HTTP {ex.code}. Token may be invalid/expired.")


def load_exercise_names(headers):
    print("Fetching exercise catalog (for names)...")
    lib = api(EP_LIBRARY, headers)
    names = {}
    for t in lib.get("exercise_templates", []):
        names[t["uuid"]] = {"title": t.get("title"),
                            "muscle": t.get("primary_muscle"),
                            "equipment": t.get("equipment")}
    # keep a local copy of the catalog too
    json.dump(lib, open(os.path.join(OUT_DIR, "exercise_library.json"), "w"),
              indent=2, ensure_ascii=False)
    print(f"  {len(names)} exercises loaded.")
    return names


def fetch_history(headers):
    """Follow `next` pagination until the whole journal is downloaded."""
    print("Fetching workout history...")
    results, path = [], EP_HISTORY
    while path:
        page = api(path, headers)
        results.extend(page.get("results", []))
        path = page.get("next")  # absolute URL or None
        print(f"  {len(results)} sessions so far...")
    return results


def parse_dt(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def process(results, names):
    sessions, rows = [], []
    for r in results:
        st, en = parse_dt(r.get("start_time")), parse_dt(r.get("end_time"))
        dur = round((en - st).total_seconds() / 60, 1) if st and en else None
        sess = {
            "date": st.date().isoformat() if st else None,
            "start_time": r.get("start_time"),
            "end_time": r.get("end_time"),
            "duration_min": dur,
            "calories_burned": r.get("calories_burned"),
            "generated_workout_uuid": r.get("generated_workout_uuid"),
            "exercises": [],
        }
        for block in r.get("workout_results", []):
            btype = block.get("block_type")
            for br in block.get("block_results", []):
                info = names.get(br.get("exercise_uuid"), {})
                name = info.get("title") or f"(unknown {br.get('exercise_uuid')})"
                sets = []
                for i, xr in enumerate(br.get("exercise_results", []), 1):
                    sets.append({"set": i, "reps": xr.get("repeats"),
                                "weight": xr.get("weight"),
                                "actual_weight": xr.get("actual_weight"),
                                "duration_sec": xr.get("duration"),
                                "completed": xr.get("is_completed")})
                    rows.append({"date": sess["date"], "start_time": r.get("start_time"),
                                "duration_min": dur, "calories": r.get("calories_burned"),
                                "block_type": btype, "exercise": name,
                                "muscle": info.get("muscle"), "set": i,
                                "reps": xr.get("repeats"), "weight": xr.get("weight"),
                                "actual_weight": xr.get("actual_weight"),
                                "duration_sec": xr.get("duration"),
                                "completed": xr.get("is_completed")})
                sess["exercises"].append({"exercise": name, "block_type": btype,
                                         "muscle": info.get("muscle"), "sets": sets})
        sessions.append(sess)
    sessions.sort(key=lambda s: s["start_time"] or "")
    rows.sort(key=lambda r: r["start_time"] or "")
    return sessions, rows


def main():
    if len(sys.argv) != 2:
        die("Usage: python3 zing_backup.py path/to/capture.har")
    har_path = sys.argv[1]
    if not os.path.isfile(har_path):
        die(f"File not found: {har_path}")
    os.makedirs(OUT_DIR, exist_ok=True)

    token, uuid = extract_auth(har_path)
    print(f"Token found (Zing UUID: {uuid}).")
    headers = build_headers(token, uuid)

    names = load_exercise_names(headers)
    results = fetch_history(headers)
    sessions, rows = process(results, names)

    json.dump(sessions, open(os.path.join(OUT_DIR, "workout_history.json"), "w"),
              indent=2, ensure_ascii=False)
    cols = ["date", "start_time", "duration_min", "calories", "block_type",
            "exercise", "muscle", "set", "reps", "weight", "actual_weight",
            "duration_sec", "completed"]
    with open(os.path.join(OUT_DIR, "workout_history.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader()
        for row in rows:
            w.writerow(row)

    span = f"{sessions[0]['date']} -> {sessions[-1]['date']}" if sessions else "n/a"
    print(f"\nDone. {len(sessions)} workouts ({span}), {len(rows)} exercise-set rows.")
    print(f"Written to {OUT_DIR}/workout_history.json and .csv")


if __name__ == "__main__":
    main()
