# PYMING customizations

This branch adds a `colaborador` multi-user role. Collaborators can chat in assigned workspaces and use the chat upload-and-embed flow there. They cannot open the Manage Workspace document library, browse instance-wide local files, create workspaces, purge global documents, or access system, user, or workspace settings.

## Maintained differences

- Backend role validation and role-selection hierarchy include `colaborador`.
- Assigned-workspace atomic upload-and-embed and user/workspace-scoped parsed-file embedding explicitly allow collaborators and retain workspace membership middleware before file upload. Standalone upload/link processing, global document-path embedding, folder, watched-document, and purge operations remain manager/admin-only.
- Since v1.20.0, the workspace embedding progress and queue are privileged. Collaborator chat uploads must embed through their own parsed-file IDs rather than moving files into the global library or using the workspace queue.
- Frontend role controls expose the role while hiding manager/admin navigation, settings, and the Manage Workspace document-library button.
Authorization remains server-enforced; frontend visibility is not a security boundary. Review this inventory after every upstream merge.

## Upstream updates

Use `pyming` as the maintained and default branch of `extrememicro/anything-llm`. Once these workflows are on that branch, **Update from upstream** runs Mondays at 05:17 UTC or manually via **Actions → Update from upstream → Run workflow** on `pyming`. GitHub runs scheduled workflows on the default branch and may disable schedules in inactive public repositories.

The job checks GitHub's latest stable release of `Mintplex-Labs/anything-llm`, skips commits already in `pyming`, and proposes an ordinary merge PR from `automation/upstream-<tag>`. It reuses an open proposal without rewriting the branch. Conflicts, unexpected existing branches, or an earlier proposal closed without integration require a maintainer; the job fails rather than overwriting work or silently reopening the PR. Leave automation branches for the job/maintainers. A maintainer must merge each proposal manually with a **merge commit**, not squash or rebase. This keeps the upstream commit in the branch history so future runs skip it. The `pyming merge-gate` ruleset requires a PR and the `PYMING container / build` check, with the PR current with its base. The ruleset allows no bypass and requires zero approving reviews. Review upstream changes to `.github/workflows/` before merging. The job never merges or approves PRs.

The repository administrator must enable **Settings → Actions → General → Workflow permissions → Allow GitHub Actions to create and approve pull requests** (the owner/org policy must permit it). The job only asks for `contents: write` and `pull-requests: write`; do not grant default write access to all workflows to make this work. For a PR created or updated with the built-in `GITHUB_TOKEN`, GitHub documents that `pull_request` runs for `opened`, `synchronize`, and `reopened` can be created in an approval-required state; a maintainer with write access must approve the runs in the PR UI. Other events created with that token generally do not start workflows (`workflow_dispatch` and `repository_dispatch` are exceptions). Verify this on the first new upstream PR; do not bypass required checks if runs are absent. If fully unattended PR check starts are needed later, consider a repository-scoped GitHub App installation token with only Contents and Pull requests write permissions. The upstream proposal job itself uses no App or additional credentials.

References: [Triggering workflows from a workflow](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow#triggering-a-workflow-from-a-workflow) · [Configuring the repository's workflow permissions](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository#preventing-github-actions-from-creating-or-approving-pull-requests).

## Container releases

PRs to `pyming` and pushes to `pyming` build and smoke-test the linux/amd64 image without publishing. After a maintainer merges an eligible upstream proposal with a merge commit, **Release verified upstream merge** checks the published stable upstream release, the exact commit and package versions, and the merge's passing `pyming merge-gate` rule suite. It confirms that a human user merged the PR and that GitHub Actions reported a successful `build` on the exact PR head. It does not require approving reviews. If any required proof is missing, failed, or bypassed, it stops without publishing.

A separate job reserves `pyming-vX.Y.Z` at the verified merge SHA and publishes a **non-prerelease GitHub Release** with a GitHub App token. The App token lets GitHub start **PYMING container** from the published release. The container workflow rebuilds, smoke-tests, and publishes to private GHCR. It does not deploy. A branch push, a tag push by itself, or a prerelease does not publish.

### Enable automatic releases

Live activation remains pending until an administrator creates and installs the App and a maintainer verifies the first qualifying merge end to end. Install the dedicated GitHub App on `extrememicro/anything-llm` only, with exactly these repository permissions: `Administration: read`, `Contents: write`, and `Metadata: read` (granted by GitHub). Add the App ID as the repository Actions variable `PYMING_RELEASE_APP_ID`. Add the private key as the repository Actions secret `PYMING_RELEASE_APP_PRIVATE_KEY`. The verification job requests only Administration read from the App and uses `GITHUB_TOKEN` for Contents and Checks read. Only the release job requests Contents write from the App.

Before enabling the App and before later manual releases, verify these settings in GitHub. Do not proceed if a check fails:

- In **Settings → Rules → Rulesets**, keep `pyming merge-gate` active on `pyming` with no bypass actors. Require pull requests with `required_approving_review_count: 0` and the strict GitHub Actions `build` check. Block force-pushes and deletions.
- Add the App as a bypass actor **only** on the active `pyming-v* create` ruleset. Keep its creation restriction on `refs/tags/pyming-v*` without exclusions. Do not add the App to any branch ruleset.
- Leave the separate active `pyming-v* immutable` ruleset untouched. It must cover the same tags without exclusions, block updates and deletions, and have no bypass actors, including administrators and the App.
- In **Settings → Environments → pyming-ghcr-release**, verify that only tags matching `pyming-v*` can publish. If the environment has required reviewers, publishing waits for approval. Do not bypass that gate.
- Verify that the repository's Actions token can write `ghcr.io/extrememicro/anything-llm`. If the package already exists and does not inherit access, grant repository access under **Manage Actions access**. Confirm that the package is private. No registry PAT or deployment is required.

The public [ruleset API](https://docs.github.com/en/rest/repos/rules#get-a-repository-ruleset) hides bypass lists from read-only callers. Verify those lists in GitHub settings. The container workflow checks that the event ref is a valid tag, that the tag and checkout resolve to the event commit, and that the commit is already on `origin/pyming`.

### Recover a partial release

If the stable release and tag both exist and the tag points to the exact verified merge, the workflow reports that there is nothing to do. Rerun the container workflow for that published release if the image step failed.

If only the tag exists, confirm that it points to the verified merge before publishing the stable release manually in GitHub. If a draft exists, inspect it and the exact tag before proceeding. If the tag points elsewhere or the release has no tag, stop and investigate. Do not move or delete an immutable tag, overwrite a release, or pick `-rN` to make the automation pass. If GitHub refuses to tag or release a commit after workflow files have changed on the default branch, review the target with a maintainer. Do not grant the App `Workflows: write` to work around it.

For a separate manual packaging revision, use `pyming-vX.Y.Z-rN` on an already reviewed `pyming` commit. Each version component has one to six decimal digits. `N` has one to six digits and starts with a nonzero digit. Publish the release in GitHub rather than using a workflow's `GITHUB_TOKEN`.

The release job rebuilds from the tagged commit, starts that image in an isolated CI container, and checks `/api/ping`. A separate job with package write access publishes the **same checked CI image**, not the earlier locally validated image or a second build. The smoke check is not a replacement for collaborator authorization tests. The Dockerfile's external build inputs are not all digest-pinned, so the CI rebuild is not guaranteed to match a local build byte-for-byte. This save/load flow does not emit BuildKit SBOM or provenance attestations; it records the source revision on the image and the transfer checksum. If publishing the exact already-tested local image is required instead, that is a separate digest-verified promotion, not this workflow.

The workflow publishes only `pyming-vX.Y.Z[-rN]-<run-id>.<attempt>` tags to GHCR. This avoids collisions with upstream tags and between CI runs or retries. It does not write `latest`, `pyming`, or a bare version alias. Use the immutable `ghcr.io/extrememicro/anything-llm@sha256:…` reference from the Actions run summary. If a push succeeds but the workflow cannot record a valid registry manifest digest, the job fails even though GHCR may already have the tagged image. Retry a failed publish from a fresh full run if the checked artifact has expired.
