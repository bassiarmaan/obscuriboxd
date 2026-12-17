# Public profiles and catalogue refresh

## Username lookup

Render shares concurrent requests for the same username and limits work to eight distinct profiles at once. It first checks for an authorized worker. If that worker is unavailable or returns no complete list, Render attempts a direct lookup within the remaining time budget. A partial list or RSS feed supports a preview only. The frontend may show a cached complete summary instead, as described in the [README](../README.md).

When a visitor explicitly waits, the browser sends `resume: true` to the Vercel route. The route checks for fresh cached data, then forwards the flag to Render. Render returns HTTP 202 without contacting Letterboxd when the worker cannot accept a new job and there is no matching request underway. If an actual lookup fails, the wait stops. The browser retains the wait state only in the active page. It makes at most ten checks over 30 minutes, with increasing delays and no checks from a hidden or offline tab. Cancelling stops future checks. A job already started can complete on the server.

## Optional Mac worker

The operator's Mac runs `profile_worker.py` as an outbound HTTPS client. It receives public usernames and returns complete lists of titles, years, slugs and ratings, plus any watch counts it can verify within budget. It never needs a Letterboxd password. The worker keeps up to 4,096 verified public counts for up to 24 hours. Its local `backend/logs/recent-counts.json` snapshot stores only hashed film identifiers, counts and hourly expiry times. It contains no usernames, profile results, ratings or links between films. It is excluded from Git and survives a worker restart. Missing or damaged cache files do not prevent a lookup. Browser imports run independently.

Use one worker and one Render process. The queue holds up to five profiles. A worker long-polls `POST /worker/claim` for up to 22 seconds with `X-Worker-Ack: 1`. When the response includes `ack_required`, it posts the job ID to `/worker/ack` within four seconds before requesting the profile. The worker also sends `X-Worker-Lease: 1`. If Render replies with `lease_required`, the worker renews the job at `/worker/renew` every six seconds. A missed acknowledgement or 15 seconds without renewal releases waiting callers to try direct lookup. The worker submits the job ID and films to `/worker/result`, sending an empty list on temporary failure. If the claim advertises `accepts_profile_status`, the worker can send a confirmed `private` or `not_found` status instead of a film list. These cause the frontend to discard the cached summary. A missing RSS feed or an unreadable response alone cannot confirm that a profile was removed. Jobs expire after 85 seconds including queue time. Sleep, loss of connectivity and redeployments can interrupt this path.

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

The separate weekly LaunchAgent runs `refresh_and_push.sh` on Sundays at 03:00 local time. It checks the popular-film pages, updates recent releases and rotates older titles with stale counts through the existing request budget. Each run selects up to 896 existing films. When older counts are due, it reserves up to a third of the slots for recent releases, targeting a three-week rotation for that group. Smaller groups leave more space for old counts. The scheduler distributes adjacent titles across batches and rejects any batch with less than 80% verified counts. A failed measurement keeps its old value and date. Failed attempts in accepted batches go to the back of the rotation via a local SQLite table that stays out of both published files. Newly discovered films are checked separately. Keep the Mac available and inspect `backend/logs/refresh_*.log` after failures.

The script stages the SQLite snapshot and the browser catalogue together. It checks coverage, rejects incomplete lists or failed batches, and verifies that the inputs were unchanged during the run. Automatic publication requires a synchronized main branch, no staged changes and no unpublished catalogue edits. A successful update publishes only these generated artifacts in the same revision.

| Artifact | Consumer |
| --- | --- |
| `backend/films_complete.db.gz` | Render startup and scoring |
| `frontend/public/catalogue.json.gz` | Browser scoring for local exports |

From `backend`, rebuild just the browser asset from the compressed database with `venv/bin/python catalogue_export.py`. To run a full local refresh without committing or pushing, use the following command. It makes upstream requests and updates the local database and both generated files.

```bash
OBSCURIBOXD_AUTO_PUSH=0 ./refresh_and_push.sh
```

The script retries recognized transient Git connection failures twice, after two and four seconds. It verifies the upstream revision, checkout and generated files before another push. This retry does not repeat the film requests. Authentication failures, rejected pushes and unknown errors stop immediately.

Before the job pushes, it records the generated revision, its parent and an origin fingerprint in a Git-private `obscuriboxd-weekly.pending` file. The next scheduled run can retry that exact catalogue update, or recognize it was accepted despite a lost response. Unrelated edits in the index, a different branch or remote, edited catalogue files and unrelated commits block recovery.

Review the generated files before publishing them together. Resolve any unpublished edits or pending commits before the next automated run.
