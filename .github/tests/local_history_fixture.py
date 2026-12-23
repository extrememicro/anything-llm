"""Git specialist only: run directly to exercise disposable file:// histories.

No existing checkout, network, credentials or user configuration is needed.
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release_eligibility as eligibility


class LocalHistory(unittest.TestCase):
    def test_shallow_and_full_clones(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root, "source")
            source.mkdir()

            def local(*args):
                return subprocess.run(
                    ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Fixture",
                     "-c", "user.email=fixture@example.invalid", *args], cwd=source,
                    env={"HOME": root, "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1",
                         "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_ALLOW_PROTOCOL": "file"},
                    check=True, text=True, stdout=subprocess.PIPE,
                ).stdout.strip()

            local("init", "--quiet", "--template=", "--initial-branch=pyming")
            local("commit", "--allow-empty", "-m", "stable")
            stable = local("rev-parse", "HEAD")
            local("tag", "-a", "v1.2.3", "-m", "stable")
            annotation = local("rev-parse", "refs/tags/v1.2.3")
            local("commit", "--allow-empty", "-m", "later")
            tip = local("rev-parse", "HEAD")
            shallow = str(Path(root, "shallow"))
            local("clone", "--bare", "--depth=1", source.as_uri(), shallow)
            with self.assertRaisesRegex(ValueError, "Shallow history"):
                eligibility._full_history(shallow)

            # Substitute only transport and URLs, not ref discovery, peeling or ancestry.
            run = subprocess.run

            def file_only(command, **kwargs):
                kwargs["env"]["GIT_ALLOW_PROTOCOL"] = "file"
                return run(command, **kwargs)

            with patch.object(eligibility, "OFFICIAL_URL", source.as_uri()), \
                    patch.object(eligibility, "FORK_URL", source.as_uri()), \
                    patch("release_eligibility.subprocess.run", side_effect=file_only):
                graph, tips, protected = eligibility._snapshot("v1.2.3", annotation, stable)
            self.assertEqual(graph, {tip: [stable], stable: []})
            self.assertEqual(tips, {stable, tip})
            self.assertEqual(protected, tip)


if __name__ == "__main__":
    unittest.main()
