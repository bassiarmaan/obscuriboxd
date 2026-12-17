# Render and Vercel configuration

## Render API

Use `backend` as the service root when configuring Render from [the blueprint](backend/render.yaml). The build installs `requirements.txt`. Start one instance with one Uvicorn process. The in-memory profile queue requires requests from the frontend and the worker to reach the same process.

```bash
uvicorn main:app --host 0.0.0.0 --port $PORT
```

| Variable | Configuration |
| --- | --- |
| `FRONTEND_URL` | Optional additional CORS origin. The production domains and local frontend on port 3000 are already allowed. |
| `DB_PATH` | Optional writable SQLite file path. Defaults to `backend/films_complete.db`. The compressed source remains alongside the backend code. |
| `TMDB_API_KEY` | Optional server-side key for TMDb metadata utilities. Public profile scoring and browser imports work without it. |

Startup validates the SQLite catalogue and checks the bundled archive before attempting a GitHub download. A valid local catalogue remains usable if the archive is damaged. Startup fails if no valid catalogue can be installed. A deployment can serve browser imports independently through Vercel.

## Vercel frontend

Set the project root to `frontend`. Set `NEXT_PUBLIC_API_URL` to `https://obscuriboxd.onrender.com` without a trailing slash for production, then redeploy the frontend. This variable is public and must contain only the API origin. Keep worker credentials off Vercel.

The frontend posts usernames to its own `/api/profile` route. The route allows 110 seconds for Render within a 120-second function budget. Render limits lookup work to 100 seconds. Each Vercel cache operation is limited to 600 ms so a stalled cache cannot consume the live lookup budget. A confirmed missing or private profile triggers removal. If deletion fails, the route also tries to replace the summary with an empty entry that expires after one second. If both operations fail, a previous copy may persist until the original expiry. [The README](README.md) describes reuse and expiration.

## Deployment checks

Configure the Render health check path as `/ready` on any existing service managed outside the blueprint.

```bash
curl -fsS https://obscuriboxd.onrender.com/ready
curl -fsS https://obscuriboxd.onrender.com/stats
curl -fsSI https://www.obscuriboxd.com/catalogue.json.gz
```

- `/health` checks that the process can respond.
- `/ready` returns 503 when the database is unavailable or has fewer than 100 measured positive counts. A successful check includes the latest catalogue timestamp. The `measured_in_14_days` field counts measured rows with valid timestamps from the last 14 days. Fewer than 500 such rows (or the entire catalogue for smaller deployments) sets `refresh_overdue` and allows service to continue. Check the weekly logs when this flag is true.
- `/stats` reports catalogue coverage. None of these checks guarantees that Letterboxd will return a particular profile.

After a release, test a public username with a known film count and check whether the summary is cached, partial or fresh. Test an export separately. The browser should fetch the catalogue and calculate locally. The separate Render endpoint `POST /analyze/import` accepts parsed JSON rows for API clients that explicitly send them.

## Ongoing checks

`python3 scripts/check_production.py` compares the SHA-256 of the full uncompressed browser catalogue with the JSON derived from the Render database at startup, verifies measured totals, tests three public catalogue rows against the scoring endpoint and checks that the profile route rejects an empty username. It fails if the catalogue contents differ or the refresh is overdue. It does not exercise real member profiles. The `older_than_90_days` field on `/ready` tracks how many individual measured rows still need a refresh.

[The GitHub Actions workflow](.github/workflows/reliability.yml) runs the production check daily and on manual dispatch. It also runs both test suites, compares the decompressed catalogue files and builds the frontend on main pushes and pull requests.

The daily browser job runs independently of Render. It loads the production UI in headless Chrome, intercepts a synthetic recent-only profile and its successful retry, and verifies ZIP and saved-page imports using the deployed catalogue. It blocks uploads and third-party requests. The same tests run against a local production build on pull requests and main pushes. To run them manually, install frontend dependencies, then run `node tests/live/imports.mjs` and `node tests/live/preview.mjs` from `frontend`. Set `CHROME_BIN` to the Chrome executable if `google-chrome` is unavailable. Each script accepts an optional origin such as `http://127.0.0.1:3000`.

The `profile_lookups` field on `/ready` reports observed full-history retrieval separately from catalogue readiness. It uses hourly in-memory aggregates from the current and previous 23 hours since process start. Each initial username lookup reaching the API contributes once, including partial histories and technical failures. Shared callers, confirmed private or missing profiles, wait-mode retries, imports and cache hits do not add samples. Repeated lookups can represent the same person.

- `insufficient_data` means fewer than 10 eligible lookups or too little time between them.
- `full_observed` means at least one complete history arrived in a sufficient sample. It says nothing about watch-count coverage or current worker availability.
- `degraded` means at least 10 lookups across hour buckets at least two hours apart yielded no complete history. The scheduled production check emits a warning. Investigate upstream availability and the worker logs. The API can still serve imports and partial previews, so this signal never causes a restart.

Only the state is public. The counters contain no usernames or film data and reset on each Render restart.
