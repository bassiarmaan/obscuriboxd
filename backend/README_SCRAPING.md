# Public profiles and catalogue refresh

## Username lookup

Render shares concurrent requests for the same username and limits work to eight distinct profiles at once. It first checks for an authorized worker. If that worker is unavailable or returns no complete list, Render attempts a direct lookup within the remaining time budget. A partial list or RSS feed supports a preview only. The frontend may show a cached complete summary instead, as described in the [README](../README.md).

## Optional Mac worker

The operator's Mac runs `profile_worker.py` as an outbound HTTPS client. It receives public usernames and returns complete lists of titles, years, slugs and ratings, plus any watch counts it can verify within budget. It never needs a Letterboxd password. The worker caches some public film counts in memory. Browser imports run independently.

Use one worker and one Render process. The queue holds up to five profiles. A worker long-polls `POST /worker/claim` for up to 22 seconds with `X-Worker-Ack: 1`. When the response includes `ack_required`, it posts the job ID to `/worker/ack` within four seconds before requesting the profile. The worker also sends `X-Worker-Lease: 1`. If Render replies with `lease_required`, the worker renews the job at `/worker/renew` every six seconds. A missed acknowledgement or 15 seconds without renewal releases waiting callers to try direct lookup. The worker submits the job ID and films to `/worker/result`, sending an empty list on failure. Jobs expire after 85 seconds including queue time. Sleep, loss of connectivity and redeployments can interrupt this path.

The worker reads a random bearer credential from `backend/.worker-token` with mode 0600. Render verifies it against the SHA-256 digest of the token text in `backend/worker.sha256`. To rotate, generate a new secret on the Mac, deploy only its digest, then restart the worker. Never commit the token or log the authorization header.

The installed LaunchAgent uses standard scheduling so that an active lookup can respond under load. Failures are recorded as fixed event names and HTTP status codes in `backend/logs/profile-worker.log`. It rotates at 128 KiB with one backup.

For the installed LaunchAgent, inspect and restart it after worker code changes with the following commands.

```bash
launchctl print "gui/$(id -u)/com.obscuriboxd.profile-worker"
launchctl kickstart -k "gui/$(id -u)/com.obscuriboxd.profile-worker"
```

To pause and subsequently resume the installed worker, run the first command to pause and the second to resume.

```bash
launchctl bootout "gui/$(id -u)/com.obscuriboxd.profile-worker"
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.obscuriboxd.profile-worker.plist"
```

## Weekly catalogue refresh

The separate weekly LaunchAgent runs `refresh_and_push.sh` on Sundays at 03:00 local time. It checks the popular-film pages, updates recent releases and rotates older titles with stale counts through the existing request budget. Each run selects up to 896 existing films, reserving about a third for recent releases and giving the rest to the oldest stale entries. Newly discovered films are checked separately. Keep the Mac available and inspect `backend/logs/refresh_*.log` after failures.

The script stages the SQLite snapshot and the browser catalogue together. It checks coverage, rejects incomplete lists or failed batches, and verifies that the inputs were unchanged during the run. Automatic publication requires a synchronized main branch, no staged changes and no unpublished catalogue edits. A successful update publishes only these generated artifacts in the same revision.

| Artifact | Consumer |
| --- | --- |
| `backend/films_complete.db.gz` | Render startup and scoring |
| `frontend/public/catalogue.json.gz` | Browser scoring for local exports |

From `backend`, rebuild just the browser asset from the compressed database with `venv/bin/python catalogue_export.py`. To run a full local refresh without committing or pushing, use the following command. It makes upstream requests and updates the local database and both generated files.

```bash
OBSCURIBOXD_AUTO_PUSH=0 ./refresh_and_push.sh
```

Review the generated files before publishing them together. Resolve any unpublished edits or pending commits before the next automated run.
