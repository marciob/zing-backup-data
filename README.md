# zing-backup-data

Export **your own** workout history from the [Zing](https://zing.coach) fitness app
(`coach.zing.fitness`) into clean **JSON + CSV** you actually own.

Zing has no "export my data" button, and it's a **local-first** app: it only
bulk-downloads your history from the server when you log in, then shows the
*Fitness Journal* from a local cache. So you can't just scrape the screen — the
data sits behind an API. The good news: **the endpoint is already known**, so you
don't have to reverse-engineer anything. You just need to grab your auth token
once and run the script.

> ⚠️ **Only do this for your own account.** This reads *your* data with *your*
> login. Your personal exercise data is yours; Zing's exercise catalog, videos,
> and content are their copyrighted IP — keep those to yourself.

---

## What you get

`zing_export/workout_history.json` — every workout session, structured:

```json
{
  "date": "2026-06-15",
  "duration_min": 300.7,
  "exercises": [
    { "exercise": "Smith Machine Wide-Stance Squats", "muscle": "quadriceps",
      "sets": [ { "set": 1, "reps": 15, "weight": 70.0, "completed": true }, ... ] }
  ]
}
```

`zing_export/workout_history.csv` — the same data flattened, one row per set
(`date, exercise, muscle, set, reps, weight, …`). Open in Excel/Sheets, pivot by
exercise, chart your progression.

---

## The easy way (≈5 minutes once it's set up)

### Step 1 — Capture your auth token with a proxy

You need to see one HTTPS request the app makes, which carries your token. The
cleanest tool on a Mac + iPhone is **[Proxyman](https://proxyman.io/)** (free
trial is enough). Android works too — see the note at the bottom.

1. **Install Proxyman** on your Mac. When prompted, install its **Helper Tool**.
2. **Generate its certificate on the Mac:** top menu bar →
   **Certificate → Install Certificate on this Mac…** (enter your password).
3. **Point your iPhone at the proxy** (phone and Mac on the **same Wi-Fi**):
   - Proxyman's title bar shows e.g. `Listening on 192.168.0.2:9090`.
   - iPhone → **Settings → Wi-Fi → ⓘ → Configure Proxy → Manual** →
     Server = your Mac's IP, Port = `9090` → **Save**.
4. **Trust the certificate on the iPhone** (two halves — don't skip the second):
   - Safari → open **`proxy.man/ssl`** → download the profile → **Allow**.
   - **Settings → General → VPN & Device Management →** Proxyman → **Install**.
   - **Settings → General → About → Certificate Trust Settings →**
     toggle **Proxyman CA** **ON**.
5. **Turn on SSL Proxying** for the app's domain: in Proxyman, under **Domains**,
   right-click **`zingproduction.com` → Enable SSL Proxying**.
6. **Open the Zing app** (while logged in) and tap around for a few seconds.
   You'll see `zingproduction.com` requests appear in Proxyman, now readable.

### Step 2 — Export the capture

In Proxyman: **File → Export → All Sessions as HAR…** → save it, e.g.
`~/Downloads/zing.har`. (A HAR is just JSON; it contains your Bearer token.)

### Step 3 — Run the script

```bash
python3 zing_backup.py ~/Downloads/zing.har
```

That's it. The script reads your token from the HAR, calls the known endpoints
directly (bypassing the proxy, using the real certificate), and writes your full
history to `zing_export/`. Output looks like:

```
Token found (Zing UUID: ...).
Fetching exercise catalog (for names)...
  717 exercises loaded.
Fetching workout history...
  98 sessions so far...
Done. 98 workouts (2025-09-04 -> 2026-06-16), 3543 exercise-set rows.
```

No Python dependencies — standard library only (Python 3.8+).

> 💡 You do **not** need to log out and back in. Earlier exploration suggested you
> did, because the history only fetches at login — but that's only true *inside the
> app*. Since we know the endpoint, any authenticated token can call it directly.

---

## How it works (the part you can skip)

Zing's backend is `https://zingproduction.com`, auth via Auth0 (Bearer JWT).
The endpoints this uses:

| Endpoint | What it returns |
|---|---|
| `GET /api/v3/workout/workout-results/fetch` | **Your full workout history** — every completed session, blocks → exercises → sets (`repeats`, `weight`, `actual_weight`, `duration`). Paginated via a `next` field. |
| `GET /api/v3/workout/exercise-templates-versioned/` | The exercise catalog — used only to map each `exercise_uuid` to a readable `title`. |

Exercises in a result are referenced by UUID; the script joins them against the
catalog to produce real names like "Barbell Biceps Curls".

Other endpoints you can explore from the same token (not exported by default):
`/api/v1/user/profile/`, `/api/v3/workout/generated-workouts-list/` (your saved
plans), `/api/v3/workout/strength-score/`,
`/api/v3/body-composition/analysis-result-list/`, `/api/v3/activity-streaks/fetch/`.

---

## Privacy & cleanup

- **The `.har` file and `zing_export/` contain a live token + your personal data.**
  They're listed in `.gitignore` so they're never committed — keep it that way.
- The token in a capture is valid for ~24h. Don't paste HARs anywhere public.
- When you're done capturing, **turn the iPhone proxy back off**
  (Settings → Wi-Fi → ⓘ → Configure Proxy → **Off**) or your phone loses internet
  when Proxyman closes. You can also remove the Proxyman cert profile under
  VPN & Device Management.

---

## Android instead of iPhone?

Same idea, different cert step. Use **[HTTP Toolkit](https://httptoolkit.com/)**
with an Android Studio emulator (use a *Google APIs* image, not Google Play, so
it's rootable). HTTP Toolkit installs a system-trusted cert automatically; export
a HAR and feed it to the same script. If the app pins its certificate, bypass it
with [`apk-mitm`](https://github.com/shroudedcode/apk-mitm) or HTTP Toolkit's
built-in Frida script.

---

## Disclaimer

For personal data portability and educational use. Use it on your own account,
respect Zing's Terms of Service, and don't redistribute their proprietary content.
