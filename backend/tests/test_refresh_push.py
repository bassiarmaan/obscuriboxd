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
    printf updated > "$DB_PATH"
    cp "$DB_PATH" "$DB_PATH.gz"
else
    [ "$1" = catalogue_export.py ]
    cp "$3" "$5"
fi""")
        self.executable(tools / "git", """
if [ "$1" = push ]; then
    echo push >> "$HOME/pushes"
    "$REAL_GIT" "$@"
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
