"""Exercise the launchd script entirely inside disposable file-only Git repos."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "refresh_and_push.sh"


@unittest.skipUnless(shutil.which("bash") and shutil.which("git") and shutil.which("shasum"),
                     "Weekly job requires bash, git and shasum")
class RefreshPublishTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.repo = root / "checkout"
        self.remote = root / "origin.git"
        self.marker = self.repo / ".git/obscuriboxd-weekly.pending"
        self.asset = self.repo / "frontend/public/catalogue.json.gz"
        self.notes = self.repo / "notes"
        backend = self.repo / "backend"
        tools = backend / "venv/bin"
        tools.mkdir(parents=True)
        self.asset.parent.mkdir(parents=True)
        shutil.copy(SCRIPT, backend)
        self.env = dict(PATH=str(tools) + os.pathsep + os.environ["PATH"], HOME=str(root),
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_ALLOW_PROTOCOL="file", REAL_GIT=shutil.which("git"))
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("init", "-q", "--bare", str(self.remote))
        self.git("remote", "add", "origin", str(self.remote))
        for path in [self.asset, backend / "films_complete.db", backend / "films_complete.db.gz", self.notes]:
            path.write_text("old")
        self.git("add", "frontend/public/catalogue.json.gz", "backend/films_complete.db.gz", "notes")
        self.git("commit", "-qm", "baseline")
        self.git("push", "-q", "origin", "main")
        self.initial = self.head()
        # Keep the generated data identical on retries, so a second push is never needed.
        self.executable(tools / "python", """
if [ "$1" = refresh_db.py ]; then
    echo refresh >> "$HOME/refreshes"
    printf updated > "$DB_PATH"
    cp "$DB_PATH" "$DB_PATH.gz"
else
    [ "$1" = catalogue_export.py ]
    cp "$3" "$5"
fi""")
        self.executable(tools / "sleep", """
echo "$1" >> "$HOME/sleeps"
case "${DURING_BACKOFF:-}" in
    asset) echo changed > ../frontend/public/catalogue.json.gz ;;
    branch) "$REAL_GIT" checkout -qb elsewhere ;;
    origin) "$REAL_GIT" remote set-url --push origin "$HOME/other.git" ;;
esac""")
        self.executable(tools / "git", """
if [ "$1" = ls-remote ]; then
    echo query >> "$HOME/queries"
    if [ "$(wc -l < "$HOME/queries")" -le "${DNS_ERRORS:-0}" ]; then
        echo 'fatal: Could not resolve host: example.invalid' >&2
        exit 128
    fi
fi
if [ "$1" = push ]; then
    echo push >> "$HOME/pushes"
    if [ "${AUTH_ERROR:-0}" = 1 ]; then
        echo 'fatal: Authentication failed' >&2
        exit 128
    fi
    if [ "$(wc -l < "$HOME/pushes")" -le "${PUSH_ERRORS:-0}" ]; then
        echo 'fatal: Connection timed out' >&2
        exit 128
    fi
    "$REAL_GIT" "$@"
    if [ "${LOST_ACK:-0}" = 1 ]; then
        echo 'fatal: Connection reset by peer' >&2
        exit 128
    fi
    if [ "${LOSE_RESPONSE:-0}" = 1 ]; then exit 1; fi
else
    exec "$REAL_GIT" "$@"
fi""")

    def executable(self, path, body):
        path.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        path.chmod(0o700)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env, text=True).strip()

    def head(self, remote=False):
        args = ["--git-dir", str(self.remote)] if remote else []
        return self.git(*args, "rev-parse", "refs/heads/main")

    def launch(self, success, **extra):
        result = subprocess.run(["bash", "backend/refresh_and_push.sh"], cwd=self.repo,
                                env={**self.env, **extra}, text=True, timeout=15,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(result.returncode == 0, success, result.stdout)

    def reject(self):
        hook = self.remote / "hooks/pre-receive"
        self.executable(hook, "exit 1")
        self.launch(False)
        self.assertFalse((self.repo.parent / "sleeps").exists())
        hook.unlink()
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.head(True), self.initial)
        self.assertNotEqual(self.head(), self.initial)
        return self.head()

    def test_retry_only_generated_revision(self):
        self.notes.write_text("local")
        pending = self.reject()
        self.launch(True)
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.head(True), pending)
        self.assertEqual(self.git("show", "HEAD:notes"), "old")
        self.assertEqual(self.notes.read_text(), "local")
        self.assertEqual(self.git("diff", "--name-only", self.initial, pending).splitlines(),
                         ["backend/films_complete.db.gz", "frontend/public/catalogue.json.gz"])

    def test_push_accepted_but_response_lost(self):
        self.launch(False, LOSE_RESPONSE="1")
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.head(True), self.head())
        self.launch(True)
        self.assertFalse(self.marker.exists())
        self.assertEqual((self.repo.parent / "pushes").read_text().splitlines(), ["push"])

    def test_different_branch(self):
        self.reject()
        self.git("checkout", "-qb", "work")
        self.launch(False)
        self.assertEqual(self.head(True), self.initial)

    def test_different_origin_with_same_parent(self):
        self.reject()
        other = self.repo.parent / "other.git"
        shutil.copytree(self.remote, other)
        self.git("remote", "set-url", "origin", str(other))
        self.launch(False)
        self.assertEqual(self.git("--git-dir", str(other), "rev-parse", "refs/heads/main"), self.initial)

    def test_remote_advanced(self):
        self.reject()
        upstream = self.git("commit-tree", "HEAD^{tree}", "-p", self.initial, "-m", "upstream")
        self.git("push", "-q", "origin", upstream + ":refs/heads/main")
        self.launch(False)
        self.assertEqual(self.head(True), upstream)

    def test_unpublished_asset_edit(self):
        self.reject()
        self.asset.write_text("local")
        self.launch(False)
        self.assertEqual(self.head(True), self.initial)
        self.assertEqual(self.asset.read_text(), "local")

    def test_unrelated_staged_edit(self):
        self.reject()
        self.notes.write_text("staged")
        self.git("add", "notes")
        self.launch(False)
        self.assertEqual(self.head(True), self.initial)
        self.assertEqual(self.git("show", ":notes"), "staged")

    def test_local_commit_after_rejection(self):
        self.reject()
        self.git("commit", "--allow-empty", "-qm", "user work")
        self.launch(False)
        self.assertEqual(self.head(True), self.initial)

    def calls(self, name):
        path = self.repo.parent / name
        return path.read_text().splitlines() if path.exists() else []

    def test_dns_retry_stops_before_refresh_after_three_attempts(self):
        self.launch(False, DNS_ERRORS="3")
        self.assertEqual(self.calls("sleeps"), ["2", "4"])
        self.assertEqual(len(self.calls("queries")), 3)
        self.assertEqual(self.calls("refreshes"), [])

    def test_transient_dns_and_push_failure_recover_without_new_refresh(self):
        self.launch(True, DNS_ERRORS="1", PUSH_ERRORS="2")
        self.assertEqual(self.calls("sleeps"), ["2", "2", "4"])
        self.assertEqual(len(self.calls("queries")), 5)
        self.assertEqual(len(self.calls("pushes")), 3)
        self.assertEqual(self.calls("refreshes"), ["refresh"])
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.head(True), self.head())

    def test_connection_lost_after_remote_received_commit(self):
        self.launch(True, LOST_ACK="1")
        self.assertEqual(self.calls("sleeps"), ["2"])
        self.assertEqual(self.calls("pushes"), ["push"])
        self.assertEqual(self.head(True), self.head())
        self.assertFalse(self.marker.exists())

    def test_exhausted_push_retries_preserve_pending_revision(self):
        self.launch(False, PUSH_ERRORS="3")
        self.assertEqual(self.calls("sleeps"), ["2", "4"])
        self.assertEqual(len(self.calls("pushes")), 3)
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.head(True), self.initial)

    def test_auth_failure_is_not_retried(self):
        self.launch(False, AUTH_ERROR="1")
        self.assertEqual(self.calls("sleeps"), [])
        self.assertEqual(self.calls("pushes"), ["push"])
        self.assertTrue(self.marker.exists())

    def interrupted_retry(self, change):
        self.launch(False, PUSH_ERRORS="1", DURING_BACKOFF=change)
        self.assertEqual(self.calls("pushes"), ["push"])
        self.assertEqual(self.head(True), self.initial)
        self.assertTrue(self.marker.exists())

    def test_artifact_changed_during_retry(self):
        self.interrupted_retry("asset")

    def test_checkout_changed_during_retry(self):
        self.interrupted_retry("branch")

    def test_origin_changed_during_retry(self):
        self.interrupted_retry("origin")
