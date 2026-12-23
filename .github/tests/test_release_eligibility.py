"""Synthetic REST and history fixtures. No network, checkout or credentials."""

import subprocess
import sys
from unittest.mock import patch
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from release_eligibility import _get, check_proposal, verify_candidate


BASE, HEAD, MERGE, TAG, LATER, SIDE, LOCAL = (c * 40 for c in "abcdef0")
REPO = "extrememicro/anything-llm"
OFFICIAL = "repos/Mintplex-Labs/anything-llm"
BOT = {"type": "Bot", "login": "github-actions[bot]"}
AUTHOR = {"type": "User", "login": "author", "id": 12}
MERGER = {"type": "User", "login": "merger", "id": 34}


class Eligibility(unittest.TestCase):
    def setUp(self):
        self.pr = {
            "user": AUTHOR, "merged_by": MERGER, "merged": True, "merge_commit_sha": MERGE,
            "base": {"ref": "pyming"}, "head": {"repo": {"full_name": REPO}, "sha": HEAD,
                                             "ref": "integration/upstream-v1.2.3"},
        }
        self.event = {"repository": {"full_name": REPO}, "action": "closed", "pull_request": self.pr}
        self.release = {"tag_name": "v1.2.3", "published_at": "2026-01-01T00:00:00Z",
                        "draft": False, "prerelease": False}
        self.ref = {"ref": "refs/tags/v1.2.3", "object": {"type": "commit", "sha": TAG}}
        self.merge = {"sha": MERGE, "parents": [{"sha": BASE}, {"sha": HEAD}]}
        self.api = {
            f"{OFFICIAL}/releases/tags/v1.2.3": self.release,
            f"{OFFICIAL}/git/ref/tags/v1.2.3": self.ref,
            f"repos/{REPO}/git/commits/{MERGE}": self.merge,
        }
        for actor in (AUTHOR, MERGER):
            self.api["orgs/extrememicro/memberships/" + actor["login"]] = {
                "organization": {"login": "extrememicro"}, "user": actor, "state": "active"}
        self.graph = {HEAD: [LOCAL, TAG], LOCAL: [BASE], BASE: [], TAG: [], LATER: [TAG], SIDE: [TAG]}
        self.graph[MERGE] = [BASE, HEAD]
        self.refs = {"heads/main": LATER, "tags/v1.2.3": TAG, "tags/side": SIDE}
        self.advertised = self.refs
        self.shallow = "false"
        self.fail_at = None
        self.commands = []
        self.fetches = []
        runner = patch("release_eligibility.subprocess.run", side_effect=self.run_command)
        runner.start()
        self.addCleanup(runner.stop)

    def run_command(self, command, **kwargs):
        self.assertTrue(kwargs["check"])
        self.assertEqual(kwargs["env"]["GIT_ALLOW_PROTOCOL"], "https")
        self.assertEqual(command[:5], ["/usr/bin/git", "-c", "http.followRedirects=false",
                                      "-c", "core.hooksPath=/dev/null"])
        op, *args = command[5:]
        self.commands.append(op)
        if self.fail_at == len(self.commands):
            raise subprocess.CalledProcessError(1, command, output="partial output")
        output = ""
        official = "https://github.com/Mintplex-Labs/anything-llm.git"
        if op == "init":
            self.fetches.clear()
        elif op == "fetch":
            self.fetches.append(args)
            if len(self.fetches) % 2:
                self.assertEqual(args[-3:], [official, "refs/heads/*:refs/official/heads/*",
                                             "refs/tags/*:refs/official/tags/*"])
            else:
                self.assertEqual(args[-2:], ["https://github.com/extrememicro/anything-llm.git",
                                             "refs/heads/pyming:refs/protected/pyming"])
        elif op == "ls-remote":
            self.assertEqual(args, ["--refs", "--heads", "--tags", official])
            output = "".join(f"{sha}\trefs/{name}\n" for name, sha in self.advertised.items())
        elif op == "for-each-ref":
            output = "".join(f"{sha}\trefs/official/{name}\n" for name, sha in self.refs.items())
        elif op == "rev-parse":
            if args == ["--is-shallow-repository"]:
                output = self.shallow
            elif args[-1] == "refs/protected/pyming^{commit}":
                output = MERGE
            else:
                self.assertTrue(args[-1].endswith("^{commit}"))
                name = args[-1].removeprefix("refs/official/").removesuffix("^{commit}")
                output = TAG if name == "tags/v1.2.3" else self.refs[name]
        elif op == "rev-list":
            self.assertEqual(args, ["--parents", "--all"])
            output = "".join(" ".join([sha, *parents]) + "\n" for sha, parents in self.graph.items())
        elif op not in ("init", "fsck"):
            self.fail(f"Unexpected command {op}")
        return subprocess.CompletedProcess(command, 0, stdout=output)

    def check(self):
        def get(path):
            value = self.api[path]
            if isinstance(value, Exception):
                raise value
            return value

        return check_proposal(self.event, get)

    def test_integration_with_local_resolution_and_annotated_tag(self):
        self.ref["object"] = {"type": "tag", "sha": "1" * 40}
        self.refs["tags/v1.2.3"] = "1" * 40
        self.api[f"{OFFICIAL}/git/tags/" + "1" * 40] = {
            "sha": "1" * 40, "object": {"type": "commit", "sha": TAG}}
        self.assertEqual(self.check(), "v1.2.3")

    def test_bot_still_requires_active_merger(self):
        self.pr["user"] = BOT
        self.pr["head"]["ref"] = "automation/upstream-v1.2.3"
        del self.api["orgs/extrememicro/memberships/author"]
        self.assertEqual(self.check(), "v1.2.3")
        self.api["orgs/extrememicro/memberships/merger"]["state"] = "pending"
        with self.assertRaises(ValueError):
            self.check()

    def test_membership_fails_closed_for_either_human(self):
        for login in ("author", "merger"):
            path = "orgs/extrememicro/memberships/" + login
            good = self.api[path]
            for bad in ({}, TimeoutError(), PermissionError(), dict(good, state="pending"),
                        dict(good, organization={"login": "other"}),
                        dict(good, user=dict(good["user"], id=999))):
                with self.subTest(login=login, bad=bad), self.assertRaises((ValueError, KeyError, OSError)):
                    self.api[path] = bad
                    self.check()
            self.api[path] = good

    def test_wrong_actor_or_branch_or_fork(self):
        for author, branch in ((BOT, "integration/upstream-v1.2.3"), (AUTHOR, "automation/upstream-v1.2.3"),
                               (AUTHOR, "integration/upstream-1.2.3"), (AUTHOR, "integration/upstream-v1.2.3-rc1")):
            self.pr["user"] = author
            self.pr["head"]["ref"] = branch
            with self.assertRaises(ValueError):
                self.check()
        self.pr["head"]["ref"] = "integration/upstream-v1.2.3"
        self.pr["merged_by"] = BOT
        with self.assertRaises(ValueError):
            self.check()
        self.pr["merged_by"] = MERGER
        self.pr["head"]["repo"]["full_name"] = "fork/anything-llm"
        with self.assertRaises(ValueError):
            self.check()

    def test_release_must_be_exact_published_stable(self):
        for key, value in (("draft", True), ("prerelease", True), ("published_at", None), ("tag_name", "v1.2.4")):
            original = self.release[key]
            self.release[key] = value
            with self.assertRaises(ValueError):
                self.check()
            self.release[key] = original

    def test_pr6_like_later_history_even_with_expected_version(self):
        for later in (LATER, SIDE):
            self.graph[HEAD] = [LOCAL, later]
            with self.assertRaisesRegex(ValueError, "outside the stable tag"):
                self.check()

    def test_missing_or_preexisting_tag_and_incomplete_snapshot(self):
        self.graph[HEAD] = [LOCAL]
        with self.assertRaises(ValueError):
            self.check()
        self.graph[BASE] = [TAG]
        with self.assertRaises(ValueError):
            self.check()
        self.graph[BASE] = []
        self.graph[HEAD] = [LOCAL, TAG]
        self.advertised = dict(self.refs)
        del self.refs["tags/side"]
        with self.assertRaisesRegex(ValueError, "Incomplete or changed"):
            self.check()
        self.advertised = self.refs
        del self.refs["heads/main"]
        with self.assertRaisesRegex(ValueError, "Incomplete or changed"):
            self.check()

    def test_shallow_and_missing_parent(self):
        self.shallow = "true"
        with self.assertRaisesRegex(ValueError, "Shallow history"):
            self.check()
        self.shallow = "false"
        del self.graph[LOCAL]
        with self.assertRaisesRegex(ValueError, "Incomplete history"):
            self.check()

    def test_later_commit_below_tip_in_head_or_base(self):
        tip = "2" * 40
        self.refs["heads/main"] = tip
        self.graph[tip] = [LATER]
        self.graph[HEAD].append(LATER)
        with self.assertRaisesRegex(ValueError, "outside the stable tag"):
            self.check()
        self.graph[HEAD].pop()
        self.graph[BASE] = [LATER]
        with self.assertRaisesRegex(ValueError, "not newly introduced"):
            self.check()
        self.graph[LATER] = []  # Independent post-release side history in base.
        with self.assertRaisesRegex(ValueError, "outside the stable tag"):
            self.check()

    def test_no_caller_attestation_or_moved_tag(self):
        with self.assertRaises(TypeError):
            check_proposal(self.event, self.api.__getitem__, complete=True)
        self.refs["tags/v1.2.3"] = SIDE
        with self.assertRaisesRegex(ValueError, "tag moved"):
            self.check()

    def test_every_command_failure_aborts_even_with_partial_output(self):
        self.assertEqual(self.check(), "v1.2.3")
        self.assertIn("fsck", self.commands)
        for index, op in enumerate(self.commands.copy(), 1):
            self.commands.clear()
            self.fetches.clear()
            self.fail_at = index
            with self.subTest(index=index, op=op), self.assertRaises(subprocess.CalledProcessError):
                self.check()
            self.assertEqual(len(self.commands), index)

    def add_build(self):
        repo = f"repos/{REPO}"
        self.pr.update(number=12, state="closed", merged_at="2026-01-02T00:00:00Z")
        self.pr["base"]["repo"] = {"full_name": REPO}
        done = {"status": "completed", "conclusion": "success", "head_sha": HEAD}
        self.check_run = dict(done, id=5, name="build", app={"id": 15368},
                              details_url=f"https://github.com/{REPO}/actions/runs/6/job/7")
        self.run_data = dict(done, id=6, event="pull_request", path=".github/workflows/pyming-container.yml",
                             head_repository={"full_name": REPO}, pull_requests=[],
                             head_branch="integration/upstream-v1.2.3")
        self.job = dict(done, id=7, run_id=6, name="build",
                        check_run_url=f"https://api.github.com/{repo}/check-runs/5")
        self.checks = {"total_count": 1, "check_runs": [self.check_run]}
        self.api.update({
            f"{repo}/pulls/12": self.pr, f"{repo}/actions/runs/6": self.run_data,
            f"{repo}/actions/jobs/7": self.job,
            f"{repo}/commits/{HEAD}/check-runs?check_name=build&filter=latest&per_page=100": self.checks})

    def candidate(self):
        return verify_candidate(MERGE, 12, self.api.__getitem__)

    def test_candidate_outputs_for_exact_pr_build(self):
        self.add_build()
        expected = {"upstream_tag": "v1.2.3", "version": "1.2.3", "tag": "pyming-v1.2.3",
                    "merge_sha": MERGE, "head_sha": HEAD, "pr": 12}
        self.assertEqual(self.candidate(), expected)
        self.run_data["pull_requests"] = [{"number": 12, "head": {"sha": HEAD}, "base": {"ref": "pyming"}}]
        self.assertEqual(self.candidate(), expected)

    def test_other_builds_do_not_qualify(self):
        self.add_build()
        other_pr = [{"number": 13, "head": {"sha": HEAD}, "base": {"ref": "pyming"}}]
        for target, field, bad in (
            (self.run_data, "path", ".github/workflows/other.yml"), (self.run_data, "event", "push"),
            (self.run_data, "head_sha", BASE), (self.run_data, "head_branch", "feature/other"),
            (self.run_data, "conclusion", "failure"), (self.run_data, "pull_requests", other_pr),
            (self.run_data, "head_repository", {"full_name": "fork/anything-llm"}),
            (self.job, "name", "other"), (self.job, "conclusion", "failure"), (self.job, "run_id", 8),
            (self.job, "check_run_url", "https://api.github.com/other"),
            (self.check_run, "app", {"id": 1}), (self.check_run, "conclusion", "failure"),
            (self.check_run, "status", "in_progress"), (self.check_run, "details_url", "https://example.com"),
            (self.checks, "check_runs", []), (self.checks, "total_count", 2),
        ):
            good = target[field]
            target[field] = bad
            with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                self.candidate()
            target[field] = good
        self.candidate()

    def test_candidate_requires_this_merge_and_available_evidence(self):
        self.add_build()
        for field, bad in (("merge_commit_sha", HEAD), ("number", 13), ("state", "open"), ("merged_at", None)):
            good = self.pr[field]
            self.pr[field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.candidate()
            self.pr[field] = good
        for path in list(self.api):
            if path.endswith("/memberships/author") or "/actions/" in path or "/check-runs" in path:
                good = self.api.pop(path)
                with self.subTest(path=path), self.assertRaises(KeyError):
                    self.candidate()
                self.api[path] = good

    def test_tokens_stay_with_their_endpoints(self):
        for path, token in (("orgs/extrememicro/memberships/author", "members"), (f"repos/{REPO}/pulls/12", "builtin")):
            seen = []

            def record(command, **kwargs):
                seen.append((command[-1], kwargs["env"]["GH_TOKEN"], "MEMBERS_TOKEN" in kwargs["env"]))
                return subprocess.CompletedProcess(command, 0, stdout=b"{}")

            with patch.dict("os.environ", {"GH_TOKEN": "builtin", "MEMBERS_TOKEN": "members"}), \
                    patch("release_eligibility.subprocess.run", side_effect=record):
                _get(path)
            self.assertEqual(seen, [(path, token, False)])

    def test_api_calls_are_isolated_and_cleaned_up(self):
        checkout = Path(__file__).resolve().parents[2]
        path = f"repos/{REPO}/pulls/12"
        seen = []
        outcome = None

        def record(command, **kwargs):
            directory = Path(kwargs["cwd"])
            self.assertTrue(directory.is_dir())
            self.assertEqual(list(directory.iterdir()), [])
            self.assertNotIn(checkout, [directory.resolve(), *directory.resolve().parents])
            self.assertEqual(kwargs["env"], {
                "PATH": "/usr/bin:/bin", "HOME": str(directory), "GH_CONFIG_DIR": str(directory),
                "GH_PROMPT_DISABLED": "1", "GH_TOKEN": "synthetic-builtin"})
            self.assertEqual(command, ["/usr/bin/gh", "api", "--hostname", "github.com", path])
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
            # Leave a file behind to prove that cleanup removes contents too.
            (directory / "state").write_text("synthetic")
            seen.append(directory)
            if isinstance(outcome, Exception):
                raise outcome
            return subprocess.CompletedProcess(command, *outcome)

        inherited = {"GH_TOKEN": "synthetic-builtin", "MEMBERS_TOKEN": "synthetic-members",
                     "HOME": str(checkout), "GH_CONFIG_DIR": str(checkout), "GH_HOST": "example.invalid",
                     "TMPDIR": str(checkout), "PATH": str(checkout)}
        with patch.dict("os.environ", inherited), \
                patch("release_eligibility.subprocess.run", side_effect=record):
            outcome = (0, b'{"ok": true}')
            self.assertEqual(_get(path), {"ok": True})
            self.assertEqual(_get(path), {"ok": True})
            for outcome, error in (((1, b"synthetic-builtin"), ValueError), ((0, b"partial"), ValueError),
                                   (subprocess.TimeoutExpired("gh", 30), subprocess.TimeoutExpired),
                                   (OSError("unavailable"), OSError)):
                with self.subTest(outcome=outcome), self.assertRaises(error) as caught:
                    _get(path)
                self.assertNotIn("synthetic-", str(caught.exception))
        self.assertEqual(len(seen), 6)
        self.assertEqual(len(set(seen)), 6)
        self.assertFalse(any(directory.exists() for directory in seen))

    def test_repository_token_only_reaches_the_protected_fork(self):
        seen = []

        def record(command, **kwargs):
            seen.append(kwargs["env"])
            self.assertNotIn("builtin", " ".join(command))
            return self.run_command(command, **kwargs)

        with patch.dict("os.environ", {"GH_TOKEN": "builtin"}), \
                patch("release_eligibility.subprocess.run", side_effect=record):
            self.check()
        authenticated = [env for env in seen if "GIT_CONFIG_COUNT" in env]
        self.assertEqual(len(authenticated), 1)
        self.assertEqual(authenticated[0]["GIT_CONFIG_KEY_0"],
                         "http.https://github.com/extrememicro/anything-llm.git.extraheader")
        self.assertTrue(all("GH_TOKEN" not in env for env in seen))

    def test_exact_two_parent_merge(self):
        for parents in ([BASE], [BASE, LOCAL], [BASE, HEAD, TAG]):
            self.merge["parents"] = [{"sha": sha} for sha in parents]
            with self.assertRaises(ValueError):
                self.check()
