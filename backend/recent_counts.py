"""Short-lived, worker-local cache of measured public film counts."""

from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile
import time


class RecentCounts:
    def __init__(self, path: Path | None = None, limit: int = 4096):
        self.path = path
        self.limit = limit
        self.rows: dict[str, tuple[int, int]] = {}
        self.dirty = False
        self.next_expiry = float("inf")

    @staticmethod
    def _key(slug):
        return sha256(slug.encode("utf-8")).hexdigest()

    def get(self, slug: str):
        row = self.rows.get(self._key(slug))
        now = time.time()
        if row and now < row[0] <= now + 86400:
            return row[1]
        return None

    def record(self, slug: str, count: int):
        if type(count) is not int or not 0 <= count <= 10_000_000_000:
            return
        # Coarse expiry buckets and sorted output avoid recording lookup order.
        until = int(time.time()) // 3600 * 3600 + 86400
        key = self._key(slug)
        if key not in self.rows and len(self.rows) >= self.limit:
            del self.rows[min(self.rows, key=lambda k: self.rows[k][0])]
        self.rows[key] = (until, count)
        self.next_expiry = min(until, self.next_expiry)
        self.dirty = True

    def load(self):
        if not self.path or not self.path.is_file():
            return
        now = time.time()
        if self.path.stat().st_size > 1024 * 1024:
            raise ValueError("Oversize cache")
        data = json.loads(self.path.read_bytes())
        if not isinstance(data, dict) or len(data) > self.limit:
            raise ValueError("Unexpected cache")
        for key, pair in data.items():
            if (not re.fullmatch("[0-9a-f]{64}", key) or not isinstance(pair, list)
                    or len(pair) != 2 or not all(type(v) is int for v in pair)
                    or not 0 <= pair[1] <= 10_000_000_000 or not now < pair[0] <= now + 86400):
                self.dirty = True
                continue
            self.rows[key] = (pair[0], pair[1])
            self.next_expiry = min(pair[0], self.next_expiry)

    def flush(self):
        now = time.time()
        if not self.dirty and now < self.next_expiry:
            return
        self.rows = {k: pair for k, pair in self.rows.items() if now < pair[0] <= now + 86400}
        self.next_expiry = min((pair[0] for pair in self.rows.values()), default=float("inf"))
        if self.path:
            self.path.parent.mkdir(exist_ok=True, parents=True)
            with tempfile.TemporaryDirectory(dir=self.path.parent) as scratch:
                staged = Path(scratch) / "snapshot.json"
                staged.write_text(json.dumps(self.rows, sort_keys=True), encoding="ascii")
                staged.chmod(0o600)
                staged.replace(self.path)
        self.dirty = False
