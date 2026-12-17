"""Read-only service checks. Never contact a member profile or send a real export."""

import gzip
import hashlib
import json
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

API = "https://obscuriboxd.onrender.com"
WEB = "https://www.obscuriboxd.com"


def fetch(url, payload=None, expected_status=200, *, raw=False):
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        response = urlopen(request, timeout=90)
    except HTTPError as error:
        if error.code != expected_status:
            raise
        response = error
    with response:
        if response.status != expected_status:
            raise RuntimeError(f"Unexpected status {response.status} from {url}")
        body = response.read()
        if body.startswith(b"\x1f\x8b"):
            body = gzip.decompress(body)
        return body if raw else json.loads(body)


def check():
    ready = fetch(API + "/ready")
    if ready["status"] != "ready" or ready["refresh_overdue"]:
        raise RuntimeError(f"Check the weekly refresh. Service returned {ready}")
    profiles = ready.get("profile_lookups")
    if profiles == "degraded":
        print("::warning::No full public profile observed across sustained lookup traffic. "
              "Check the profile worker and upstream availability.")
    elif profiles not in {"full_observed", "insufficient_data"}:
        raise RuntimeError("Missing profile health report")
    else:
        print(f"Passive profile lookup status: {profiles}")
    asset = fetch(WEB + "/catalogue.json.gz", raw=True)
    if hashlib.sha256(asset).hexdigest() != ready.get("catalogue_sha256"):
        raise RuntimeError("Render and Vercel are serving different film data or the digest is unavailable")
    films = json.loads(asset)
    measured = [f for f in films if (f["letterboxd_watches"] or 0) > 0]
    if len(measured) < 15_000 or len(measured) != ready["catalogue"]["measured"]:
        raise RuntimeError(f"Vercel has {len(measured)} measured films. Render returned {ready}")
    sample = [measured[0], measured[len(measured) // 2], measured[-1]]
    rows = [{k: film[k] for k in ("title", "year", "slug")} for film in sample]
    summary = fetch(API + "/analyze/import", {"films": rows})
    if (summary["watch_count_coverage"] != 3 or summary["total_films"] != 3
            or summary["median_watches"] != sorted(f["letterboxd_watches"] for f in sample)[1]
            or summary["obscurity_score"] is None or summary["is_partial_data"]):
        raise RuntimeError("Synthetic catalogue scoring failed")
    fetch(WEB + "/api/profile", {"username": ""}, expected_status=400)
    print(f"Matching catalogues with {len(measured):,} measured films, API ready and scoring verified.")


if __name__ == "__main__":
    for attempt in range(3):
        try:
            check()
            break
        except (OSError, ValueError, RuntimeError, KeyError) as error:
            if attempt == 2:
                raise
            print(f"Retrying after temporary failure ({error})", flush=True)
            time.sleep(20)
