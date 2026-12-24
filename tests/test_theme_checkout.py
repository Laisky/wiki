"""Exercise the actual Dockerfile's theme fetch against a real Git submodule."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
THEME_URL = "https://github.com/Laisky/hugo-book.git"
THEME_PATH = "themes/hugo-book"


def git(cwd, *args, env=None):
    return subprocess.check_output(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
        cwd=cwd, env=env, stderr=subprocess.STDOUT, text=True, timeout=30,
    ).strip()


def docker_theme_step():
    path = Path(os.environ.get("THEME_DOCKERFILE", ROOT / "Dockerfile"))
    candidates = [
        line[4:] for line in path.read_text().splitlines()
        if line.startswith("RUN ") and (
            f"git clone {THEME_URL}" in line or "git submodule update" in line
        )
    ]
    if len(candidates) != 1:
        raise AssertionError("Expected one production Docker theme checkout step")
    # Execute in the checkout root instead of the image's /app working directory.
    return candidates[0].replace("/app/", "./")


class ThemeCheckout(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.theme = self.directory / "hugo-book"
        self.theme.mkdir()
        git(self.theme, "init", "-b", "main")
        content = self.theme / "theme.txt"
        content.write_text("pinned theme\n")
        git(self.theme, "add", "theme.txt")
        git(self.theme, "commit", "-m", "pinned theme")
        self.pinned = git(self.theme, "rev-parse", "HEAD")
        content.write_text("newer unapproved theme\n")
        git(self.theme, "add", "theme.txt")
        git(self.theme, "commit", "-m", "newer theme")
        self.newer = git(self.theme, "rev-parse", "HEAD")
        # Route only the actual public theme URL to an isolated fixture repository.
        # The Dockerfile shell command and Git's real checkout/submodule logic are unchanged.
        self.env = dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0=f"url.{self.theme.as_uri()}.insteadOf",
                        GIT_CONFIG_VALUE_0=THEME_URL, GIT_ALLOW_PROTOCOL="file")
        source = self.directory / "wiki"
        source.mkdir()
        git(source, "init", "-b", "main")
        git(source, "submodule", "add", THEME_URL, THEME_PATH, env=self.env)
        git(source / THEME_PATH, "checkout", "--detach", self.pinned)
        git(source, "add", ".gitmodules", THEME_PATH)
        git(source, "commit", "-m", "track pinned theme")
        self.checkout = self.directory / "fresh"
        git(self.directory, "clone", "--no-recurse-submodules", str(source), str(self.checkout))

    def assert_theme_step_pinned(self):
        result = subprocess.run(["sh", "-ec", docker_theme_step()], cwd=self.checkout,
                                env=self.env, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(git(self.checkout / THEME_PATH, "rev-parse", "HEAD"), self.pinned)
        self.assertEqual((self.checkout / THEME_PATH / "theme.txt").read_text(), "pinned theme\n")

    def test_fresh_build_uses_gitlink_not_remote_head(self):
        self.assert_theme_step_pinned()

    def test_initialized_checkout_is_restored_to_gitlink(self):
        git(self.checkout, "submodule", "update", "--init", THEME_PATH, env=self.env)
        git(self.checkout / THEME_PATH, "checkout", "--detach", self.newer)
        self.assert_theme_step_pinned()


if __name__ == "__main__":
    unittest.main()
