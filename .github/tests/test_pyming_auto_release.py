"""Run from the repository root with Python, PyYAML, Bash and jq. No network or Git required."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml


WORKFLOW_PATH = Path(__file__).resolve().parents[1] / "workflows" / "pyming-auto-release.yml"
WORKFLOW = yaml.load(WORKFLOW_PATH.read_text(), Loader=yaml.BaseLoader)
VERIFY = WORKFLOW["jobs"]["verify-upstream-merge"]
CREATE = WORKFLOW["jobs"]["create-release"]
MERGE, HEAD, FIRST, UPSTREAM = (char * 40 for char in "abcd")
TAG = "pyming-v1.2.3"
STAMP = "2026-01-01T00:00:00Z"

# Intercept every external Git and GitHub operation, leaving the workflow's Bash and jq live.
# Use shell functions for Git/GitHub, with no fallthrough to a real executable.
MOCKS = '''
function git() {
  case "$1 $2" in
    'diff --quiet') [[ "$6" != "$CHANGED" ]] ;;
    'show '*':.github/release_eligibility.py') echo 'trusted' ;;
    'fetch --no-tags') return 0 ;;
    'rev-parse --verify')
      case "$3" in
        HEAD) echo "$MERGE_SHA" ;;
        refs/upstream/release*) echo "$FIXTURE_UPSTREAM" ;;
        refs/tags/*) [[ -n "$FIXTURE_TAG_SHA" ]] && echo "$FIXTURE_TAG_SHA" ;;
        *) return 99 ;;
      esac ;;
    'merge-base --is-ancestor')
      if [[ "$4" == "$FIXTURE_FIRST" ]]; then return "$FIRST_PARENT_EXIT"; fi ;;
    'show --no-patch') echo "$FIXTURE_FIRST $HEAD_SHA" ;;
    'show '*) [[ "$2" == "$MERGE_SHA:package.json" || "$2" == "$MERGE_SHA:server/package.json" ]] && echo "$MANIFEST" ;;
    *) return 99 ;;
  esac
}
function timeout() { shift; "$@"; }
function sleep() { :; }
function gh() {
  case "$*" in
    *'/pulls?per_page=100') echo "$ASSOCIATIONS" ;;
    *'/pulls/12') jq '.pull_request' "$GITHUB_EVENT_PATH" ;;
    *'releases/tags/v1.2.3') echo "$UPSTREAM_RELEASE" ;;
    *'/rule-suites/7?include_metadata=true') [[ "$GH_TOKEN" == rules ]] && echo "$SUITE_DETAIL" ;;
    *'/rule-suites -f'*)
      [[ "$GH_TOKEN" == rules ]] || return 99
      echo request >> "$SUITE_REQUESTS"
      local attempt
      attempt=$(wc -l < "$SUITE_REQUESTS")
      if (( attempt <= SUITE_TIMEOUTS )); then
        echo 'partial response'
        return 124
      fi
      if (( attempt <= SUITE_TIMEOUTS + SUITE_EMPTY_RESPONSES )); then
        echo '[[]]'
        return 0
      fi
      echo "$SUITES"
      return "$SUITE_EXIT" ;;
    *'/check-runs?'*) [[ "$GH_TOKEN" == builtin ]] && echo "$CHECKS" ;;
    *'/releases?per_page=100') echo "$RELEASES" ;;
    *'/git/matching-refs/tags/'*) echo "$REFS" ;;
    *'POST repos/extrememicro/anything-llm/git/refs'*)
      [[ "$GH_TOKEN" == app && "$*" == *"ref=refs/tags/$PYMING_TAG -f sha=$MERGE_SHA" ]] || return 99
      [[ "$CREATE_REF_EXIT" == 0 ]] || return "$CREATE_REF_EXIT"
      echo reserve >> "$WRITES"
      printf '{"ref":"refs/tags/%s","object":{"sha":"%s","type":"commit"}}\\n' "$PYMING_TAG" "$MERGE_SHA" ;;
    'release create '*)
      [[ "$GH_TOKEN" == app && "$*" == *"--verify-tag --target $MERGE_SHA "* ]] || return 99
      echo publish >> "$WRITES" ;;
    *) echo "Unexpected GitHub operation: $*" >&2; return 99 ;;
  esac
}
'''


def suite_detail():
    return dict(SUITE, rule_evaluations=[
        dict(RULE, rule_type="pull_request", metadata={"pull_request": {"number": 12}}),
        dict(RULE, rule_type="required_status_checks"),
    ])


SUITE = {"id": 7, "after_sha": MERGE, "ref": "refs/heads/pyming", "result": "pass"}
RULE = {"rule_source": {"type": "ruleset", "name": "pyming merge-gate"}, "enforcement": "active", "result": "pass"}
STABLE = {"published_at": STAMP, "draft": False, "prerelease": False}


class ReleaseWorkflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.output = Path(temp.name) / "outputs"
        self.event_file = Path(temp.name) / "event"
        self.writes = Path(temp.name) / "writes"
        self.suite_requests = Path(temp.name) / "suite-requests"
        self.pr = {
            "number": 12, "merged": True, "merged_at": STAMP, "merge_commit_sha": MERGE,
            "state": "closed", "base": {"ref": "pyming", "repo": {"full_name": "extrememicro/anything-llm"}}, "head": {"repo": {"full_name": "extrememicro/anything-llm"},
                                               "ref": "automation/upstream-v1.2.3", "sha": HEAD},
            "user": {"login": "github-actions[bot]", "type": "Bot"},
            "merged_by": {"login": "maintainer", "type": "User"},
        }
        self.env = dict(os.environ, GITHUB_EVENT_PATH=str(self.event_file), GITHUB_OUTPUT=str(self.output),
                        WRITES=str(self.writes), APP_ID="123", GH_TOKEN="builtin",
                        GITHUB_SHA=MERGE, GITHUB_REF="refs/heads/pyming", GITHUB_REPOSITORY="extrememicro/anything-llm",
                        BEFORE=FIRST, GITHUB_EVENT_NAME="push", RUNNER_TEMP=temp.name, CHANGED="",
                        RULESET_TOKEN="rules", MERGE_SHA=MERGE, HEAD_SHA=HEAD, PR="12", PYMING_TAG=TAG,
                        VERSION="1.2.3", UPSTREAM_TAG="v1.2.3", FIXTURE_FIRST=FIRST, FIRST_PARENT_EXIT="1",
                        FIXTURE_UPSTREAM=UPSTREAM, FIXTURE_TAG_SHA="", MANIFEST='{"version":"1.2.3"}',
                        CREATE_REF_EXIT="0", SUITE_REQUESTS=str(self.suite_requests), SUITE_TIMEOUTS="0",
                        SUITE_EMPTY_RESPONSES="0", SUITE_EXIT="0")
        self.fixture = {
            "ASSOCIATIONS": [[self.pr]],
            "UPSTREAM_RELEASE": dict(STABLE, tag_name="v1.2.3"), "SUITES": [[SUITE]],
            "SUITE_DETAIL": suite_detail(),
            "CHECKS": [{"check_runs": [{"name": "build", "app": {"id": 15368}, "head_sha": HEAD,
                                        "status": "completed", "conclusion": "success"}]}],
            "RELEASES": [[]], "REFS": [],
        }

    def run_step(self, step, expected=None, **changes):
        self.event_file.write_text(json.dumps({"action": "closed", "pull_request": self.pr,
                                               "repository": {"full_name": "extrememicro/anything-llm"}}))
        result = subprocess.run(["bash", "-c", MOCKS + step["run"]], text=True, capture_output=True,
                                env=dict(self.env, **{k: json.dumps(v) for k, v in self.fixture.items()}, **changes))
        if expected is None:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn(expected, result.stdout + result.stderr)
        if step is not CREATE["steps"][-1] or expected is not None:
            self.assertFalse(self.writes.exists())

    def test_yaml_shell_and_permission_boundaries(self):
        self.assertEqual(WORKFLOW["on"], {"push": {"branches": ["pyming"]}, "workflow_dispatch": {}})
        self.assertEqual(WORKFLOW["permissions"], {})
        self.assertEqual(VERIFY["permissions"], {"contents": "read", "checks": "read", "actions": "read", "pull-requests": "read"})
        self.assertEqual(CREATE["needs"], "verify-upstream-merge")
        self.assertTrue(CREATE["if"].startswith("false && github.event_name == 'push' &&"))
        self.assertIn("github.ref_protected", VERIFY["if"])
        self.assertEqual(CREATE["permissions"], {})
        self.assertIn("needs.verify-upstream-merge.outputs.should_release == 'true'", CREATE["if"])
        for job, permission in ((VERIFY, {"permission-administration": "read", "permission-members": "read"}),
                                (CREATE, {"permission-contents": "write"})):
            self.assertEqual(job["environment"], "pyming-release-app")
            token = next(step for step in job["steps"] if "create-github-app-token" in step.get("uses", ""))
            self.assertEqual(token["with"]["private-key"], "${{ secrets.PYMING_RELEASE_APP_ENV_PRIVATE_KEY }}")
            self.assertEqual(token["with"]["repositories"], "anything-llm")
            self.assertEqual({k: v for k, v in token["with"].items() if k.startswith("permission-")}, permission)
            for step in job["steps"]:
                if "run" in step:
                    self.assertNotIn("${{", step["run"])
                    subprocess.run(["bash", "-n"], text=True, input=step["run"], check=True)

    def test_qualifying_human_merge_without_reviews(self):
        # No review evidence is supplied. The mock rejects any reviews API call.
        self.run_step(VERIFY["steps"][0])
        self.assertIn(f"candidate=true\npr=12\nhead={HEAD}\n", self.output.read_text())
        self.run_step(VERIFY["steps"][-1])
        self.assertIn("should_release=true\n", self.output.read_text())

    def test_bot_or_missing_merge_actor_fails_closed(self):
        for actor in (
            {"login": "automation[bot]", "type": "Bot"},
            {"login": "github-actions[bot]", "type": "User"},
            {"type": "User"},
            {"login": "maintainer"},
            None,
        ):
            with self.subTest(actor=actor):
                self.pr["merged_by"] = actor
                self.run_step(VERIFY["steps"][0], "must be merged by a human user")
                self.assertFalse(self.output.exists())
        del self.pr["merged_by"]
        self.run_step(VERIFY["steps"][0], "must be merged by a human user")
        self.assertFalse(self.output.exists())

    def test_missing_app_config(self):
        self.assertNotIn("PYMING_RELEASE_APP_PRIVATE_KEY", WORKFLOW_PATH.read_text())
        self.assertNotIn("APP_KEY", VERIFY["steps"][0]["env"])
        for field in ("APP_ID",):
            with self.subTest(field=field):
                self.run_step(VERIFY["steps"][0], "Configure PYMING_RELEASE_APP_ID", **{field: ""})

    def test_ordinary_merge_skips_all_app_steps(self):
        self.pr["head"]["ref"] = "feature/ordinary"
        self.run_step(VERIFY["steps"][0], APP_ID="")
        self.assertFalse(self.output.exists())
        for step in VERIFY["steps"][1:]:
            self.assertEqual(step["if"], "steps.event.outputs.candidate == 'true'")

    def test_integration_and_ambiguous_evidence(self):
        self.pr["head"]["ref"] = "integration/upstream-v1.2.3"
        self.pr["user"] = {"type": "User", "login": "author"}
        self.run_step(VERIFY["steps"][0])
        self.assertIn("candidate=true", self.output.read_text())
        for pulls in ([[]], [[self.pr, self.pr]], [[dict(self.pr, merge_commit_sha=HEAD)]]):
            self.fixture["ASSOCIATIONS"] = pulls
            self.run_step(VERIFY["steps"][0], "Expected one exact associated PR")

    def test_self_changes_block_before_app_access(self):
        # A sparse checkout omits blobs that later steps need after credentials are dropped.
        self.assertEqual(VERIFY["steps"][1]["with"],
                         {"ref": "pyming", "fetch-depth": "0", "persist-credentials": "false"})
        guard = VERIFY["steps"][2]
        self.assertIn("create-github-app-token", VERIFY["steps"][3]["uses"])
        self.assertIn(".github/workflows .github/release_eligibility.py", guard["run"])
        for target in (HEAD, MERGE):
            self.run_step(guard, "", CHANGED=target)
        self.run_step(guard, "", BEFORE=HEAD)
        self.run_step(guard)
        self.assertEqual((self.output.parent / "eligibility.py").read_text(), "trusted\n")

    def test_invalid_version(self):
        self.pr["head"]["ref"] = "automation/upstream-v1.2.3-rc1"
        self.run_step(VERIFY["steps"][0], "Invalid stable upstream branch name")

    def test_non_bot_author(self):
        self.pr["user"] = {"login": "maintainer", "type": "User"}
        self.run_step(VERIFY["steps"][0], "Not a qualifying bot-authored upstream merge")

    def test_fork_head(self):
        self.pr["head"]["repo"]["full_name"] = "fork/anything-llm"
        self.run_step(VERIFY["steps"][0], "Not a qualifying bot-authored upstream merge")

    def test_bypass_failed_and_missing_suite(self):
        for suites in ([dict(SUITE, result="bypass")], [dict(SUITE, result="fail")], []):
            with self.subTest(suites=suites):
                self.fixture["SUITES"] = [suites]
                self.run_step(VERIFY["steps"][-1], "Expected exactly one passing rule suite")

    def test_ruleset_lookup_retries_timeout_and_indexing_delay(self):
        self.run_step(VERIFY["steps"][-1], SUITE_TIMEOUTS="1", SUITE_EMPTY_RESPONSES="1")
        self.assertEqual(self.suite_requests.read_text().splitlines(), ["request"] * 3)
        self.assertEqual(self.output.read_text(), "should_release=true\n")

    def test_ruleset_lookup_fails_after_three_timeouts(self):
        self.run_step(VERIFY["steps"][-1], "timed out after three attempts", SUITE_TIMEOUTS="3")
        self.assertEqual(self.suite_requests.read_text().splitlines(), ["request"] * 3)
        self.assertFalse(self.output.exists())

    def test_ruleset_lookup_does_not_retry_other_api_errors(self):
        self.run_step(VERIFY["steps"][-1], "Could not read ruleset insights (gh exit 1)", SUITE_EXIT="1")
        self.assertEqual(self.suite_requests.read_text().splitlines(), ["request"])
        self.assertFalse(self.output.exists())

    def test_bad_rule_evaluations(self):
        for field, value in (("enforcement", "evaluate"), ("metadata", {"pull_request": {"number": 13}})):
            with self.subTest(field=field):
                self.fixture["SUITE_DETAIL"] = suite_detail()
                self.fixture["SUITE_DETAIL"]["rule_evaluations"][0][field] = value
                self.run_step(VERIFY["steps"][-1], "active pyming merge-gate did not prove")

    def test_bad_ancestry_and_version_mismatch(self):
        self.run_step(VERIFY["steps"][-1], "already present", FIRST_PARENT_EXIT="0")
        self.run_step(VERIFY["steps"][-1], "Could not verify first-parent ancestry", FIRST_PARENT_EXIT="128")
        self.run_step(VERIFY["steps"][-1], "Version mismatch", MANIFEST='{"version":"1.2.4"}')

    def test_successful_github_actions_build_is_required(self):
        check = self.fixture["CHECKS"][0]["check_runs"][0]
        for overrides in ({"app": {"id": 1}}, {"conclusion": "failure"}, {"head_sha": FIRST}):
            with self.subTest(overrides=overrides):
                self.fixture["CHECKS"][0]["check_runs"] = [dict(check, **overrides)]
                self.run_step(VERIFY["steps"][-1], "No successful GitHub Actions build")
                self.assertFalse(self.output.exists())

    def test_existing_release_and_tag_states(self):
        self.fixture["REFS"] = [{"ref": f"refs/tags/{TAG}", "object": {"sha": MERGE}}]
        self.run_step(VERIFY["steps"][-1], "no matching published stable release", FIXTURE_TAG_SHA=MERGE)
        self.fixture["RELEASES"] = [[dict(STABLE, tag_name=TAG)]]
        self.run_step(VERIFY["steps"][-1], FIXTURE_TAG_SHA=MERGE)
        self.assertEqual(self.output.read_text(), "should_release=false\n")
        self.fixture["REFS"][0]["object"]["sha"] = HEAD
        self.run_step(VERIFY["steps"][-1], "tag conflicts", FIXTURE_TAG_SHA=HEAD)
        self.fixture["REFS"] = []
        self.run_step(VERIFY["steps"][-1], "release state is incomplete")

    def test_mutation_checks_drafts_and_reserves_exact_tag_before_publication(self):
        self.env["GH_TOKEN"] = "app"
        self.fixture["RELEASES"] = [[dict(STABLE, tag_name=TAG, draft=True)]]
        self.run_step(CREATE["steps"][-1], "including drafts")
        self.fixture["RELEASES"] = [[]]
        self.run_step(CREATE["steps"][-1], "Could not reserve the exact immutable tag", CREATE_REF_EXIT="1")
        self.run_step(CREATE["steps"][-1])
        self.assertEqual(self.writes.read_text(), "reserve\npublish\n")


if __name__ == "__main__":
    unittest.main()
