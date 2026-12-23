"""Additional read-only gates, NOT authorization to publish.

Only a trusted workflow revision may supply this code and its adapters. Never
import from a PR checkout. get(path) must return GitHub REST JSON on success
and raise on HTTP/transport errors. check_proposal obtains its own snapshot
without a worktree, credentials, inherited remotes or caller-supplied refs.
Keep the protected branch, ruleset, build, manifest and duplicate checks.
"""

import base64
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path


REPO = "extrememicro/anything-llm"
UPSTREAM = "repos/Mintplex-Labs/anything-llm"
VERSION = r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def active_member(actor, get):
    login = actor["login"]
    require(actor["type"] == "User" and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", login),
            "Expected a human user")
    membership = get(f"orgs/extrememicro/memberships/{login}")
    require(membership["state"] == "active"
            and membership["organization"]["login"] == "extrememicro"
            and membership["user"]["login"] == login
            and membership["user"]["type"] == "User"
            and type(actor["id"]) is int and actor["id"] > 0
            and type(membership["user"]["id"]) is int
            and membership["user"]["id"] == actor["id"],
            "Active extrememicro membership not confirmed")


def proposal_tag(event, get):
    pr = event["pull_request"]
    require(event["action"] == "closed" and event["repository"]["full_name"] == REPO
            and pr["merged"] is True and pr["base"]["ref"] == "pyming"
            and pr["head"]["repo"]["full_name"] == REPO,
            "Expected a same-repository merge into pyming")
    author = pr["user"]
    branch = pr["head"]["ref"]
    if author["type"] == "Bot" and author["login"] == "github-actions[bot]":
        match = re.fullmatch(rf"automation/upstream-(v?{VERSION})", branch)
    else:
        match = re.fullmatch(rf"integration/upstream-(v{VERSION})", branch)
        require(match, "Expected a versioned integration branch")
        active_member(author, get)
    require(match, "Invalid stable proposal branch")
    active_member(pr["merged_by"], get)
    return match[1]


def commit(sha):
    require(re.fullmatch(r"[0-9a-f]{40}", sha), "Invalid commit SHA")
    return sha


OFFICIAL_URL = "https://github.com/Mintplex-Labs/anything-llm.git"
FORK_URL = "https://github.com/extrememicro/anything-llm.git"


def _git(directory, *args):
    # No inherited URL rewrites, credential helpers, hooks, alternate objects or grafts.
    env = {"PATH": "/usr/bin:/bin", "HOME": directory, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
           "GIT_NO_REPLACE_OBJECTS": "1", "GIT_ALLOW_PROTOCOL": "https"}
    if args[0] == "fetch" and FORK_URL in args and FORK_URL.startswith("https://") and os.getenv("GH_TOKEN"):
        auth = base64.b64encode(f"x-access-token:{os.environ['GH_TOKEN']}".encode()).decode()
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0=f"http.{FORK_URL}.extraheader",
                   GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {auth}")
    return subprocess.run(
        ["/usr/bin/git", "-c", "http.followRedirects=false", "-c", "core.hooksPath=/dev/null", *args],
        cwd=directory, env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, check=True, timeout=300,
    ).stdout


def _refs(output, prefix):
    refs = {}
    for line in output.splitlines():
        sha, name = line.split("\t")
        require(name.startswith(prefix) and name not in refs, "Unexpected or duplicate ref")
        refs[name] = commit(sha)
    return refs


def _full_history(directory):
    require(_git(directory, "rev-parse", "--is-shallow-repository").strip() == "false",
            "Shallow history is not eligible")
    _git(directory, "fsck", "--connectivity-only", "--no-dangling")
    graph = {}
    for line in _git(directory, "rev-list", "--parents", "--all").splitlines():
        sha, *parents = map(commit, line.split())
        require(sha not in graph, "Duplicate history entry")
        graph[sha] = parents
    require(graph and all(parent in graph for parents in graph.values() for parent in parents),
            "Incomplete history")
    return graph


def _snapshot(tag, expected_object, stable):
    with tempfile.TemporaryDirectory() as directory:
        def run(*args):
            return _git(directory, *args)

        run("init", "--bare", "--template=", "--quiet")
        fetch = ("fetch", "--atomic", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head")
        run(*fetch, OFFICIAL_URL, "refs/heads/*:refs/official/heads/*", "refs/tags/*:refs/official/tags/*")
        advertised = _refs(run("ls-remote", "--refs", "--heads", "--tags", OFFICIAL_URL), "refs/")
        fetched = _refs(run("for-each-ref", "--format=%(objectname)%09%(refname)", "refs/official/"),
                        "refs/official/")
        require(fetched == {"refs/official/" + name[5:]: sha for name, sha in advertised.items()}
                and any(name.startswith("refs/heads/") for name in advertised),
                "Incomplete or changed official refs")
        require(advertised.get(f"refs/tags/{tag}") == expected_object, "Official release tag moved")
        tips = set()
        for name in fetched:
            tip = commit(run("rev-parse", "--verify", name + "^{commit}").strip())
            if name == f"refs/official/tags/{tag}":
                require(tip == stable, "Wrong peeled release commit")
            tips.add(tip)
        run(*fetch, FORK_URL, "refs/heads/pyming:refs/protected/pyming")
        protected = commit(run("rev-parse", "--verify", "refs/protected/pyming^{commit}").strip())
        graph = _full_history(directory)
        require(tips <= graph.keys() and protected in graph, "Missing history roots")
        return graph, tips, protected


def _ancestors(graph, roots):
    seen = set()
    pending = list(roots)
    while pending:
        sha = pending.pop()
        if sha not in seen:
            seen.add(sha)
            pending.extend(graph[sha])
    return seen


def check_proposal(event, get):
    """Return the upstream tag for subsequent checks. Any exception stops validation."""
    tag = proposal_tag(event, get)
    release = get(f"{UPSTREAM}/releases/tags/{tag}")
    require(release["tag_name"] == tag and release["draft"] is False
            and release["prerelease"] is False and isinstance(release["published_at"], str)
            and release["published_at"].strip(), "Expected a published stable release")
    ref = get(f"{UPSTREAM}/git/ref/tags/{tag}")
    require(ref["ref"] == f"refs/tags/{tag}", "Wrong upstream ref")
    target = ref["object"]
    if target["type"] == "tag":
        annotation = get(f"{UPSTREAM}/git/tags/{commit(target['sha'])}")
        require(annotation["sha"] == target["sha"], "Wrong annotated tag")
        target = annotation["object"]
    require(target["type"] == "commit", "Unresolved upstream tag")
    stable = commit(target["sha"])
    pr = event["pull_request"]
    merge = commit(pr["merge_commit_sha"])
    details = get(f"repos/{REPO}/git/commits/{merge}")
    require(details["sha"] == merge, "Wrong merge commit")
    base, head = (commit(parent["sha"]) for parent in details["parents"])
    require(head == pr["head"]["sha"], "Wrong PR head")

    graph, tips, protected = _snapshot(tag, commit(ref["object"]["sha"]), stable)
    require(merge in _ancestors(graph, [protected]) and graph[merge] == [base, head],
            "Merge or parents not confirmed on pyming")
    base_history = _ancestors(graph, [base])
    head_history = _ancestors(graph, [head])
    require(stable in head_history and stable not in base_history, "Tag not newly introduced")
    # Traverse all official tips together, including side branches and older tag-only history.
    extra = (base_history | head_history) - _ancestors(graph, [stable])
    require(extra.isdisjoint(_ancestors(graph, tips)), "Upstream history outside the stable tag")
    return tag


def _get(path):
    # Never send the organization token to a repository endpoint or vice versa.
    token = "MEMBERS_TOKEN" if path.startswith("orgs/extrememicro/memberships/") else "GH_TOKEN"
    # Use a fresh empty directory so gh cannot read configuration or repository
    # context from the checkout or the runner's home. It is removed on any exit.
    # dir="/tmp" ignores TMPDIR, which could point inside the checkout.
    with tempfile.TemporaryDirectory(prefix="gh-", dir="/tmp") as directory:
        result = subprocess.run(
            ["/usr/bin/gh", "api", "--hostname", "github.com", path], check=False, timeout=30,
            cwd=directory, env={"PATH": "/usr/bin:/bin", "HOME": directory, "GH_CONFIG_DIR": directory,
                                "GH_PROMPT_DISABLED": "1", "GH_TOKEN": os.environ[token]},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
    # Report only the endpoint and status, never the response or gh's own output.
    require(result.returncode == 0, f"GitHub API request failed: {path} (exit {result.returncode})")
    return json.loads(result.stdout)


def verify_build(pr, get):
    # A GitHub Actions check named build alone does not identify its workflow.
    repo = f"repos/{REPO}"
    head = commit(pr["head"]["sha"])
    checks = get(f"{repo}/commits/{head}/check-runs?check_name=build&filter=latest&per_page=100")
    runs = checks["check_runs"]
    require(checks["total_count"] == len(runs), "Incomplete check runs")
    for check in runs:
        if not (check["name"] == "build" and check["app"]["id"] == 15368 and check["head_sha"] == head
                and check["status"] == "completed" and check["conclusion"] == "success"):
            continue
        match = re.fullmatch(rf"https://github.com/{REPO}/actions/runs/([1-9][0-9]*)/job/([1-9][0-9]*)",
                             check["details_url"])
        if not match:
            continue
        run_id, job_id = map(int, match.groups())
        run = get(f"{repo}/actions/runs/{run_id}")
        job = get(f"{repo}/actions/jobs/{job_id}")
        if (run["id"] == run_id and run["event"] == "pull_request"
                and run["path"] == ".github/workflows/pyming-container.yml"
                and run["head_sha"] == head and run["head_repository"]["full_name"] == REPO
                and run["status"] == "completed" and run["conclusion"] == "success"
                and run["head_branch"] == pr["head"]["ref"]
                # GitHub can empty this list once the PR closes. A listed PR must still match.
                and (run["pull_requests"] == [] or any(
                    p["number"] == pr["number"] and p["head"]["sha"] == head
                    and p["base"]["ref"] == "pyming" for p in run["pull_requests"]))
                and job["id"] == job_id and job["run_id"] == run_id and job["head_sha"] == head
                and job["name"] == "build" and job["status"] == "completed" and job["conclusion"] == "success"
                and job["check_run_url"] == f"https://api.github.com/{repo}/check-runs/{check['id']}"):
            return
    raise ValueError("Missing successful exact PR workflow build")


def verify_candidate(merge, number, get):
    pr = get(f"repos/{REPO}/pulls/{number}")
    require(pr["number"] == number and pr["state"] == "closed" and pr["merged_at"]
            and pr["base"]["repo"]["full_name"] == REPO and pr["merge_commit_sha"] == merge,
            "PR does not identify this protected merge")
    event = {"action": "closed", "repository": {"full_name": REPO}, "pull_request": pr}
    tag = check_proposal(event, get)
    verify_build(pr, get)
    version = tag.removeprefix("v")
    return {"upstream_tag": tag, "version": version, "tag": f"pyming-v{version}",
            "merge_sha": merge, "head_sha": commit(pr["head"]["sha"]), "pr": number}


if __name__ == "__main__":
    number = int(os.environ["PR"])
    require(number > 0, "Invalid PR number")
    outputs = verify_candidate(commit(os.environ["GITHUB_SHA"]), number, _get)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
        for name, value in outputs.items():
            print(f"{name}={value}", file=stream)
