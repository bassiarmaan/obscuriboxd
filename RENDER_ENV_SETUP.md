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

The frontend posts usernames to its own `/api/profile` route. The route allows 110 seconds for Render within a 120-second function budget. Render limits lookup work to 100 seconds. The route can query the Vercel runtime cache and will still attempt live lookups if that cache is unavailable. [The README](README.md) describes reuse and expiration.

## Deployment checks

Configure the Render health check path as `/ready` on any existing service managed outside the blueprint.

```bash
curl -fsS https://obscuriboxd.onrender.com/ready
curl -fsS https://obscuriboxd.onrender.com/stats
curl -fsSI https://www.obscuriboxd.com/catalogue.json.gz
```

- `/health` checks that the process can respond.
- `/ready` returns 503 when the database is unavailable or has fewer than 100 measured positive counts. A successful check includes the latest catalogue timestamp. A missing timestamp or a catalogue older than 14 days sets `refresh_overdue` and allows service to continue. Check the weekly logs when this flag is true.
- `/stats` reports catalogue coverage. None of these checks guarantees that Letterboxd will return a particular profile.

After a release, test a public username with a known film count and check whether the summary is cached, partial or fresh. Test an export separately. The browser should fetch the catalogue and calculate locally. The separate Render endpoint `POST /analyze/import` accepts parsed JSON rows for API clients that explicitly send them.

## Ongoing checks

`python3 scripts/check_production.py` compares the measured film count on both hosts, tests three public catalogue rows against the scoring endpoint and checks that the profile route rejects an empty username. It fails if the latest catalogue update is more than 14 days old. It does not exercise real member profiles. The `older_than_90_days` field on `/ready` tracks how many individual measured rows still need a refresh.

[The GitHub Actions workflow](.github/workflows/reliability.yml) runs the production check daily and on manual dispatch. It also runs both test suites, compares the decompressed catalogue files and builds the frontend on main pushes and pull requests.
