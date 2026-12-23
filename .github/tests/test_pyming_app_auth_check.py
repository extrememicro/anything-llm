"""Run from the repository root with Python, PyYAML, Bash and jq. No network or real credentials."""

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml


PATH = Path(__file__).resolve().parents[1] / "workflows" / "pyming-app-auth-check.yml"
TEXT = PATH.read_text()
WORKFLOW = yaml.load(TEXT, Loader=yaml.BaseLoader)
JOB = WORKFLOW["jobs"]["check-app-auth"]
GUARD, MINT, CHECK = JOB["steps"]
REPO = "extrememicro/anything-llm"
TOKEN = "synthetic-app-token"

# Shell functions shadow the real tools, with no fallthrough to a real executable.
MOCKS = r'''
function timeout() { shift; "$@"; }
function gh() {
  [[ "$GH_TOKEN" == synthetic-app-token && -z "${GITHUB_TOKEN+x}${GH_HOST+x}${GH_DEBUG+x}" &&
     "$HOME" == "$PWD" && "$GH_CONFIG_DIR" == "$PWD" && -z "$(ls -A)" ]] || return 97
  echo "$PWD" >> "$DIRECTORIES"
  echo "$*" >> "$REQUESTS"
  echo 'synthetic-private-diagnostic' >&2
  case "$*" in
    'api --hostname github.com --method GET installation/repositories?per_page=100')
      echo "$REPOSITORIES"; return "$REPOSITORIES_EXIT" ;;
    'api --hostname github.com --method GET orgs/extrememicro/memberships/maintainer')
      echo "$MEMBERSHIP"; return "$MEMBERSHIP_EXIT" ;;
    *) return 98 ;;
  esac
}
'''


class AppAuthCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.event = root / "event"
        self.requests = root / "requests"
        self.directories = root / "directories"
        self.output = root / "output"
        self.sender = {"login": "maintainer", "id": 34, "type": "User"}
        self.repositories = {"total_count": 1, "repositories": [{"id": 56, "full_name": REPO}]}
        self.membership = {"state": "active", "organization": {"login": "extrememicro"},
                           "user": {"login": "maintainer", "id": 34, "type": "User"}}
        self.env = {
            "PATH": os.environ["PATH"], "HOME": str(root), "APP_ID": "123", "GH_TOKEN": TOKEN,
            "GITHUB_TOKEN": "synthetic-builtin", "GH_HOST": "example.invalid", "GH_DEBUG": "api",
            "GITHUB_REPOSITORY": REPO, "GITHUB_REPOSITORY_ID": "56", "GITHUB_REF": "refs/heads/pyming",
            "GITHUB_REF_PROTECTED": "true", "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/pyming-app-auth-check.yml@refs/heads/pyming",
            "GITHUB_ACTOR": "maintainer", "GITHUB_TRIGGERING_ACTOR": "maintainer", "GITHUB_ACTOR_ID": "34",
            "GITHUB_EVENT_PATH": str(self.event), "GITHUB_OUTPUT": str(self.output),
            "REQUESTS": str(self.requests), "DIRECTORIES": str(self.directories),
            "REPOSITORIES_EXIT": "0", "MEMBERSHIP_EXIT": "0",
        }

    def run_step(self, step, expected=None, **changes):
        self.event.write_text(json.dumps({"sender": self.sender}))
        env = dict(self.env, REPOSITORIES=json.dumps(self.repositories), MEMBERSHIP=json.dumps(self.membership))
        result = subprocess.run(["bash", "-c", MOCKS + step["run"]], text=True, capture_output=True,
                                env=dict(env, **changes))
        shown = result.stdout + result.stderr
        self.assertNotIn("synthetic-", shown)
        self.assertFalse(self.output.exists())
        if self.directories.exists():
            for directory in self.directories.read_text().splitlines():
                self.assertFalse(Path(directory).exists())
        if expected is None:
            self.assertEqual(result.returncode, 0, shown)
        else:
            self.assertNotEqual(result.returncode, 0, shown)
            self.assertIn(expected, shown)
            self.assertNotIn("confirmed the active membership", shown)

    def test_manual_only_without_permissions_checkout_or_deployment(self):
        self.assertEqual(WORKFLOW["on"], {"workflow_dispatch": {}})
        self.assertEqual(list(WORKFLOW["jobs"]), ["check-app-auth"])
        self.assertEqual(WORKFLOW["permissions"], {})
        self.assertEqual(JOB["permissions"], {})
        self.assertEqual(JOB["environment"], {"name": "pyming-release-app", "deployment": "false"})
        self.assertNotIn("outputs", JOB)
        self.assertEqual(" ".join(JOB["if"].split()),
                         "github.repository == 'extrememicro/anything-llm' && "
                         "github.event_name == 'workflow_dispatch' && "
                         "github.ref == 'refs/heads/pyming' && github.ref_protected")
        self.assertEqual([step["uses"] for step in JOB["steps"] if "uses" in step], [MINT["uses"]])
        for step in JOB["steps"]:
            self.assertNotIn("continue-on-error", step)
            self.assertNotIn("if", step)

    def test_token_is_pinned_scoped_and_read_only(self):
        release = yaml.load((PATH.parent / "pyming-auto-release.yml").read_text(), Loader=yaml.BaseLoader)
        pins = {step["uses"] for job in release["jobs"].values() for step in job["steps"]
                if "create-github-app-token" in step.get("uses", "")}
        self.assertEqual(pins, {MINT["uses"]})
        self.assertRegex(MINT["uses"], r"@[0-9a-f]{40}$")
        self.assertEqual(MINT["with"], {
            "app-id": "${{ vars.PYMING_RELEASE_APP_ID }}",
            "private-key": "${{ secrets.PYMING_RELEASE_APP_ENV_PRIVATE_KEY }}",
            "owner": "extrememicro", "repositories": "anything-llm",
            "permission-members": "read", "permission-metadata": "read"})

    def test_only_expected_expressions_and_no_fallback_token(self):
        self.assertEqual(sorted(re.findall(r"\$\{\{\s*(.*?)\s*\}\}", TEXT)), [
            "secrets.PYMING_RELEASE_APP_ENV_PRIVATE_KEY", "steps.app-token.outputs.token",
            "vars.PYMING_RELEASE_APP_ID", "vars.PYMING_RELEASE_APP_ID"])
        for step in (GUARD, CHECK):
            self.assertNotIn("${{", step["run"])
            subprocess.run(["bash", "-n"], text=True, input=step["run"], check=True)
        self.assertEqual(GUARD["env"], {"APP_ID": "${{ vars.PYMING_RELEASE_APP_ID }}"})
        self.assertEqual(CHECK["env"], {"GH_TOKEN": "${{ steps.app-token.outputs.token }}"})

    def test_success_uses_only_two_reads(self):
        self.run_step(GUARD)
        self.assertFalse(self.requests.exists())
        self.run_step(CHECK)
        self.assertEqual(self.requests.read_text().splitlines(), [
            "api --hostname github.com --method GET installation/repositories?per_page=100",
            "api --hostname github.com --method GET orgs/extrememicro/memberships/maintainer"])

    def test_guard_rejects_wrong_context(self):
        for name, bad in (("GITHUB_REPOSITORY", "Extrememicro/anything-llm"), ("GITHUB_REF", "refs/heads/other"),
                          ("GITHUB_REF", "refs/tags/pyming"), ("GITHUB_REF_PROTECTED", "false"),
                          ("GITHUB_EVENT_NAME", "push"),
                          ("GITHUB_WORKFLOW_REF", f"{REPO}/.github/workflows/other.yml@refs/heads/pyming")):
            with self.subTest(name=name, bad=bad):
                self.run_step(GUARD, "Expected a manual run", **{name: bad})
        self.run_step(GUARD, "Missing repository ID", GITHUB_REPOSITORY_ID="")
        for bad in ("", "0", "client-id"):
            self.run_step(GUARD, "Configure PYMING_RELEASE_APP_ID", APP_ID=bad)

    def test_guard_rejects_unconfirmed_actor(self):
        for changes in ({"GITHUB_ACTOR": "automation[bot]", "GITHUB_TRIGGERING_ACTOR": "automation[bot]"},
                        {"GITHUB_TRIGGERING_ACTOR": "someone-else"}, {"GITHUB_ACTOR_ID": ""},
                        {"GITHUB_ACTOR": "../x", "GITHUB_TRIGGERING_ACTOR": "../x"}):
            with self.subTest(changes=changes):
                self.run_step(GUARD, "Expected one human dispatch actor", **changes)
        good = self.sender
        for bad in (None, dict(good, type="Bot"), dict(good, id=35), dict(good, id="34"), dict(good, login="other")):
            with self.subTest(sender=bad):
                self.sender = bad
                self.run_step(GUARD, "not a confirmed human user")

    def test_installation_must_be_exactly_this_repository(self):
        item = self.repositories["repositories"][0]
        for bad in ({}, {"total_count": 0, "repositories": []}, {"total_count": 2, "repositories": [item]},
                    {"total_count": 2, "repositories": [item, dict(item, id=57)]},
                    {"total_count": 1, "repositories": [dict(item, id=57)]},
                    {"total_count": 1, "repositories": [dict(item, full_name="extrememicro/other")]}):
            with self.subTest(bad=bad):
                self.repositories = bad
                self.run_step(CHECK, "not limited to this repository")

    def test_membership_must_be_active_and_match(self):
        good = self.membership
        for bad in ({}, dict(good, state="pending"), dict(good, organization={"login": "other"}), dict(good, user=None),
                    dict(good, user=dict(good["user"], id=35)), dict(good, user=dict(good["user"], login="other")),
                    dict(good, user=dict(good["user"], type="Bot"))):
            with self.subTest(bad=bad):
                self.membership = bad
                self.run_step(CHECK, "not a confirmed active member")

    def test_missing_token_and_api_failures(self):
        self.run_step(CHECK, "No App token was issued", GH_TOKEN="")
        self.assertFalse(self.requests.exists())
        # Valid bodies must not hide a failed or timed-out request.
        for code in ("1", "124"):
            self.run_step(CHECK, "could not read its installation", REPOSITORIES_EXIT=code)
            self.run_step(CHECK, "could not read the actor membership", MEMBERSHIP_EXIT=code)
        self.run_step(CHECK, "not limited to this repository", REPOSITORIES="synthetic-partial")
        self.run_step(CHECK, "not a confirmed active member", MEMBERSHIP="synthetic-partial")


if __name__ == "__main__":
    unittest.main()
