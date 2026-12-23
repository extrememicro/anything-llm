# PYMING customizations

This branch adds a built-in `colaborador` multi-user role, based on the PYMING 1.14.0 fork. The role name is the literal `colaborador` in code and in the database. Collaborators can chat in the workspaces they are assigned to and open the workspace document modal from the sidebar upload button to upload, link, embed, pin and remove documents there. They cannot create, edit or delete workspaces, purge documents from the instance, use live sync, or access system, user, or workspace settings.

## Maintained differences

- Permissions: `colaborador` holds only `documents.attach`, the same as `default`. It does not hold `documents.manage`, which is instance-wide. Its extra document access comes from `flexCollaboratorDocumentsValid`, which accepts `colaborador` or any holder of `documents.manage`.
- Workspace routes behind that guard (all with `validWorkspaceSlug`, which checks assignment in multi-user mode, before any `handleFileUpload`): `POST /workspace/:slug/upload`, `upload-link`, `update-embeddings`, `update-pin`, `upload-and-embed`, `embed-parsed-file/:fileId`, `DELETE /workspace/:slug/remove-and-unembed`, `embed-queue`, and `GET /workspace/:slug/embed-progress`. 1.14 lacked the membership check on `update-embeddings`; this branch enforces it.
- Global document-panel routes behind that guard (same as 1.14, no workspace filter): `GET /system/local-files`, `GET /system/local-files/search`, `POST /system/local-files/by-docpaths`. They only list and search. They do not let collaborators delete, move or organize the shared library.
- `DELETE /workspace/:slug/remove-and-unembed` only unembeds the document from the assigned workspace for collaborators. The stored file and its use in other workspaces stay. For every other allowed user it still purges the document from the whole instance.
- In multi-user mode, only the built-in admin and manager roles can use `POST /document/create-folder` and `POST /document/move-files`. A custom role cannot, even with `documents.manage`. The desktop and mobile document pickers hide these actions through `canOrganizeSharedFolders`. Single-user access is unchanged.
- In assigned workspaces, collaborators can upload loose files and add new files to existing shared folders, including bulk uploads. If the selected folder does not exist, the server rejects the upload before processing. If the folder disappears during processing, the upload cannot recreate it. The collector can still create its own storage for processed documents. The same folder rule applies to custom roles with `documents.manage`.
- Chat attachments: collaborators embed only their own parsed files, through `embed-parsed-file/:fileId`, which filters by user and workspace. `move-parsed-files` stays closed to them. Dismissing an embedded attachment in the chat does not unembed it.
- Embedding queue: the document modal shows progress and can remove pending files for the assigned workspace. The queue is shared by workspace, so this includes files queued by other members. The collaborator chat flow does not use the queue.
- Still denied to collaborators: `/system/remove-document(s)`, `/system/remove-folder`, logo routes, `/workspace/new`, `/workspace/:slug/update`, workspace deletion, `reset-vector-db`, suggested-messages write, prompt history, `move-parsed-files`, `/workspace/:slug/update-watch-status`, `/experimental/*`, `/admin/*` and system settings. Most of these now follow upstream permissions, so a custom role can be given them.
- Frontend: `canManageWorkspaceDocuments` (single-user, `colaborador` or `documents.manage`) shows the sidebar upload button, opens the document modal and offers embedding in the chat. `documents.manage` alone gates the Documents/Data Connectors tab switcher. `workspaces.manage` or `workspaces.members` gates the workspace gear.
- Role assignment: the add and edit user forms offer `Colaborador` to admins, managers and custom roles with both `users.manage` and `documents.manage`. The server enforces the same rule in `validRoleSelection` and `validCanModify`. The invite form does not offer `Colaborador`: invite a default user and change the role later.
- Document picker: on desktop and mobile, the shared delete and watch controls only show with `documents.manage` or in single-user mode, so collaborators do not see them. Collaborators can still remove documents from their assigned workspace. On mobile, collaborators still see a read-only "Watching" label on watched documents. On desktop, they do not see the watch status.

Residual exposure (accepted to match 1.14): the global document-panel routes are not workspace-scoped, so a collaborator can list and search every document in the instance storage, read document metadata by path, and embed any listed document into a workspace they belong to. Restrict these routes if collaborators must not see other workspaces' documents.

Authorization remains server-enforced; frontend visibility is not a security boundary. Review this inventory after every upstream merge.

## Upstream updates

Use `pyming` as the maintained and default branch of `extrememicro/anything-llm`. Once these workflows are on that branch, **Update from upstream** runs Mondays at 05:17 UTC or manually via **Actions → Update from upstream → Run workflow** on `pyming`. GitHub runs scheduled workflows on the default branch and may disable schedules in inactive public repositories.

The job checks GitHub's latest stable release of `Mintplex-Labs/anything-llm`, skips commits already in `pyming`, and proposes an ordinary merge PR from `automation/upstream-<tag>`. It reuses an open proposal without rewriting the branch. Conflicts, unexpected existing branches, or an earlier proposal closed without integration require a maintainer; the job fails rather than overwriting work or silently reopening the PR. Leave automation branches for the job/maintainers. A maintainer must merge each proposal manually with a **merge commit**, not squash or rebase. This keeps the upstream commit in the branch history so future runs skip it. The `pyming merge-gate` ruleset requires a PR and the `PYMING container / build` check, with the PR current with its base. The ruleset allows no bypass and requires zero approving reviews. Review upstream changes to `.github/workflows/` before merging. The job never merges or approves PRs.

The repository administrator must enable **Settings → Actions → General → Workflow permissions → Allow GitHub Actions to create and approve pull requests** (the owner/org policy must permit it). The job only asks for `contents: write` and `pull-requests: write`; do not grant default write access to all workflows to make this work. For a PR created or updated with the built-in `GITHUB_TOKEN`, GitHub documents that `pull_request` runs for `opened`, `synchronize`, and `reopened` can be created in an approval-required state; a maintainer with write access must approve the runs in the PR UI. Other events created with that token generally do not start workflows (`workflow_dispatch` and `repository_dispatch` are exceptions). Verify this on the first new upstream PR; do not bypass required checks if runs are absent. If fully unattended PR check starts are needed later, consider a repository-scoped GitHub App installation token with only Contents and Pull requests write permissions. The upstream proposal job itself uses no App or additional credentials.

References: [Triggering workflows from a workflow](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow#triggering-a-workflow-from-a-workflow) · [Configuring the repository's workflow permissions](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository#preventing-github-actions-from-creating-or-approving-pull-requests).

## Container releases

PRs to `pyming` and pushes to `pyming` build and smoke-test the linux/amd64 image without publishing. Each push to protected `pyming` starts **Release verified upstream merge**. Ordinary PR merges skip the release checks.

An upstream proposal qualifies only if all of these are true:

- `github-actions[bot]` opened it from `automation/upstream-<tag>`, or an active `extrememicro` member opened it from `integration/upstream-vX.Y.Z` in this repository.
- An active `extrememicro` member merged it with a two-parent merge commit.
- It introduces the exact published stable upstream release and no other upstream commits outside that release.
- The package versions match, and the **PYMING container** `build` passed for the exact PR head.
- The merge has one passing `pyming merge-gate` rule suite.
- It does not change `.github/workflows/` or `.github/release_eligibility.py`. A proposal that changes them needs a manual release.

The workflow does not require approving reviews. If any required proof is missing, failed, or bypassed, it stops without publishing.

**Automatic publication is off.** The release job has a fixed `false` condition, so it cannot run. Turning it on requires a separate reviewed workflow change. Once enabled, that job reserves `pyming-vX.Y.Z` at the verified merge SHA and publishes a **non-prerelease GitHub Release** with a GitHub App token. The App token lets GitHub start **PYMING container** from the published release. The container workflow rebuilds, smoke-tests, and publishes to private GHCR. It does not deploy. A branch push, a tag push by itself, or a prerelease does not publish.

### Enable automatic releases

Live activation remains pending. An administrator must set up the App and its environment, and a maintainer must verify a qualifying merge before publication is turned on.

1. Install the dedicated GitHub App on `extrememicro/anything-llm` only. Grant exactly these repository permissions: `Administration: read`, `Contents: write`, and `Metadata: read` (granted by GitHub). Grant the organization permission `Members: read`.
2. Create the environment `pyming-release-app`. Allow deployments only from the `pyming` branch.
3. Add the App ID as the repository Actions variable `PYMING_RELEASE_APP_ID`.
4. Add the private key as the secret `PYMING_RELEASE_APP_ENV_PRIVATE_KEY` in that environment only. The workflow does not read the old repository secret `PYMING_RELEASE_APP_PRIVATE_KEY`.

The verification job requests only Administration read and Members read from the App. It uses `GITHUB_TOKEN` for Contents, Checks, Actions, and Pull requests read. Only the disabled release job requests Contents write from the App.

To verify without publishing, run **Release verified upstream merge** manually on `pyming`. It checks only the current tip of `pyming`. If that tip is an ordinary merge, the run skips the checks and does not test the App key. A manual run can never publish.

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
