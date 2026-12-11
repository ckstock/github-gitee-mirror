# GitHub to Gitee backup

GitHub Actions copies repositories owned by `ckstock` to the same names under `gitee.com/ckstock`. The workflow runs every six hours at minute 17 (approximately 02:17, 08:17, 14:17 and 20:17 Beijing time; GitHub may delay scheduled runs), and supports manual dispatch.

## Scope and preservation

Public repositories are copied to public targets; `github-gitee-mirror` itself is excluded from the public job. Private repositories are copied only to targets confirmed private. A same-name public target stops the private job before code is pushed.

The backup copies Git commits, branches and tags (subject to the explicit artifact exclusions below). It does not copy Issues, pull requests, release attachments, Git LFS objects, repository settings, Actions secrets or separate wiki repositories. It never force-pushes, prunes or deletes target refs. Divergent target history requires manual resolution. Keep GitHub as the source of truth.

## Credentials

Configure repository Actions secrets `GITEE_TOKEN` (target repository creation and Git push) and `GH_MIRROR_TOKEN` (access to all owned source private repositories). Prefer a dedicated GitHub fine-grained token with Contents read-only and access to all required repositories. The current setup reuses the existing GitHub CLI OAuth credential, which has broader repo/workflow permissions; replacing or revoking it requires updating this secret. Never commit credentials or include their values in logs.

Private discovery is paginated; public discovery currently supports up to 100 owned repositories. The private job hides repository names in logs, but counts and failure diagnostics can remain visible in this public Actions repository.

## Verification and recovery

After dispatch, verify both mirror jobs, source repository counts and target branch/tag refs. A successful credential check alone is not a completed backup. Check Gitee repository capacity and permissions if creation fails. Disable the workflow to stop future backups; existing Gitee copies remain intact. Rotate credentials and update the corresponding secret if access changes.
Private targets are resolved by source name, lowercase path, then matching Gitee display name to its actual path. Multiple same-page matches stop the job. Cross-page duplicate display names remain a limitation if the target account grows beyond 100 repositories. After every private push, the workflow reads back target refs and verifies that each expected mirror branch/tag has the expected SHA (original SHA for unfiltered repositories); extra target refs remain preserved.


## Complete account backup

All 22 currently owned GitHub repositories, including this automation repository, are included. GitHub is authoritative. Private source repositories require private Gitee targets.

After Git synchronization, `scripts/complete_backup.py` exports GitHub repository metadata, Issues, pull requests with commits/files/comments/reviews, Releases, labels and milestones into the corresponding Gitee repository's `github-metadata-backup` branch. Source identities, timestamps and links remain in JSON; these are archives, not impersonated Gitee posts. The backup branch is owned by the script and checked through its ownership marker. Each update is read back and its commit SHA verified.

Existing GitHub wiki repositories are copied to `github-wiki-backup/<source-branch>` branches in the same Gitee repository. Missing wikis are explicitly reported. The code default branch is not changed by metadata archival. If new Issues or Release assets appear, the archive job currently fails explicitly until their binary/comment handling is extended; it must not silently claim full backup. Settings requiring provider-specific permissions, secrets whose values GitHub cannot export, and external linked resources cannot be reproduced as equivalent Gitee features.

Current inventory: 22 repositories, 9 merged PRs, no Issues or Releases. Future runs discover inventory again. Workflow summary reports archive counts. Disable the workflow to stop updates; no local browser login is required for normal scheduled execution.

## EAAPI: persistent source mirror without Git LFS

`EAAPI` uses the policy in `scripts/mirror-policies.json`. The automatic private
mirror calls `scripts/mirror_refs.py` on every run, excluding root
`private-release/` and `.gitattributes` from **every historical commit** before
pushing branches and tags. The 120,268,090-byte full private handoff ZIP remains
on GitHub; public installer ZIPs, source and documentation stay in the Gitee
mirror. This fixes the unsupported-LFS failure without changing GitHub history
or requiring a paid Gitee LFS plan. The private ZIP is backed up separately as real binary chunks, as described below.

Rewriting is deterministic: unchanged history keeps its SHA, filtered commits
receive mirror SHAs, and future source commits extend the same mirror history.
The existing Gitee main `3a33b53` is compatible with this policy. Original commit
signatures cannot attest rewritten objects and are removed only from rewritten
commits; original GitHub objects remain intact. Rewritten signed tags fail with
an explicit error, requiring a release policy decision. Unsigned annotated tags
and lightweight tags are mapped automatically. Target-only branches remain;
divergence is rejected through normal non-force pushes. The policy deliberately
excludes the whole root `.gitattributes` file to match the existing mirror;
review this policy if other attribute rules are introduced there.

Actions → GitHub to Gitee backup → Run workflow accepts optional `repository`.
Use `EAAPI` for a targeted code sync and read-back verification; metadata archival
is skipped for targeted runs. Empty input retains the six-hour all-repository
schedule and metadata archive. No browser session or local computer is needed.

Validation: `python -m unittest discover -s scripts -p test_mirror_refs.py -v`.
Rollback is a normal revert of the control-repository change; this does not
remove existing Gitee commits. Do not return to pushing unfiltered EAAPI refs
against its filtered main, since those histories intentionally differ.

### Verified on 2026-12-04

Control commit `aaf60f8` passed the targeted EAAPI cloud run:
https://github.com/ckstock/github-gitee-mirror/actions/runs/47281128144
The private job discovered exactly one repository and reported
`Verified code refs: 2 ; filtered private artifacts: True` with successful
read-back verification. GitHub main remains `1a3afa0`; Gitee main remains
`3a33b53`. The history mapping was also reproduced locally, and isolated tests
covered future source/private-only updates, reruns, empty roots, unsigned tags,
signed-tag rejection, and divergence rejection. Independent read-only review
found no remaining blocking issue. The control repository has no GitNexus index;
review used the complete diff and executable tests.

## Automatic private ZIP backup

EAAPI private artifacts are now included. After source mirroring, the private job
fetches real GitHub LFS objects (all versions visible to `git lfs ls-files --all`
under `private-release/`), verifies their SHA-256 and stores them in a separate
Gitee repository named `<EAAPI-target-path>-private-artifacts`. The target is
created private and checked for private visibility, owner and ownership marker
before every write. This also avoids mixing large private backups into the code
repository's storage budget. No package bytes or credentials enter this public
control repository or Actions artifacts/logs.

Each binary is split into ordinary 512 KiB Git blobs, below Gitee's documented
50 MB per-file community quota, with per-part and full-object hashes in
`manifest.json`. This is actual binary backup, not LFS pointers. Updates use
normal non-force commits; unchanged bytes are deduplicated by SHA. After every
run, a fresh clone from Gitee is restored and checked against the original LFS
object identity. Any missing data, visibility mismatch, ownership conflict,
quota failure or checksum error fails the backup job.

To restore, clone the private artifact repository and run
`python restore.py --output E:/software/EAAPI-Restored`. It creates one verified
`<SHA256>.zip` per object; original file names are listed in manifest `files`.
The ZIP is byte-identical and usable as the original. Existing outputs are never
overwritten. Account/repository total storage quotas still apply; an unlimited
archive is not provided by the Gitee community plan.

Binary parts use Gitee's file API (base64 transport), avoiding large Git HTTP
upload packs. The ownership marker and final manifest use small normal Git
pushes. Each file API response is checked against the expected Git blob SHA;
after upload the source Git index incorporates those API commits before the
complete manifest is published. Interrupted uploads can resume safely.

Each chunk layout is stored under `objects/<sha256>/chunks-<bytes>/`, so changing
transport sizes never overwrites previous binary parts. The current 512 KiB
request size limits each base64 API upload to less than 1 MB. The failed initial
large-upload attempts remain incomplete and are not advertised by a manifest.

### Private archive acceptance on 2026-12-04

The private archive is available at https://gitee.com/ckstock/EAAPI-private-artifacts
(private visibility verified). All 230 current 512 KiB-layout parts and the
complete manifest were published. A fresh clone restored the original
120,268,090-byte ZIP and matched its original GitHub LFS SHA-256. After the
accelerated initial fill, the independent cloud run also restored and verified
the archive without this computer:
https://github.com/ckstock/github-gitee-mirror/actions/runs/47290194060

The workflow is active and scheduled every six hours; future new/changed private
objects follow the same automatic API upload/restore path. Cloud upload of large
new objects is slower than the initial local fill; completed parts resume on
subsequent attempts. Tests include interrupted upload, repeat execution,
checksum corruption, existing-output preservation, private-target enforcement,
rate-limit retry and rejection of uncertain POST retries. Independent read-only
review found no remaining blocking issue. Windows initial-fill hash verification
succeeded, but a locked temporary restored ZIP prevented automatic local cleanup;
Linux cloud execution completed successfully.

## Default branch parity

After code refs are copied, both public and private jobs run
`scripts/sync_default_branch.py`. It preserves the Gitee display name and
visibility, aligns the default branch with GitHub's origin/HEAD, and reads back
both the API setting and Git's symbolic HEAD. The source branch must already
exist on Gitee; ownership or visibility mismatch stops the operation.

On 2026-12-11, sap_rpa main was already identical on both providers (`7e4aef2`),
but Gitee's default branch still showed the old codex/v2-local-api-sqlite branch
(`2461090`). The default was corrected to main and independently read back.

## Full audit on 2026-12-11

All 22 owned source repositories were checked: 43 source branches, 5 tags,
default branches, target ownership/private boundaries and metadata archival.
Ordinary repositories match source Git refs exactly. EAAPI matches the complete
source content tree after its documented exclusions (normalize numeric Git modes:
GitHub uses `040000` while Gitee returns `40000`). Its private archive manifest
covers the current GitHub LFS object: 120,268,090 bytes and all 230 parts present.
Cloud run 48747589818 completed public, private, audit and metadata jobs successfully.

The obsolete local Windows task `GitHubPublicRepoMirrorDaily` was disabled after
confirming all eight of its repositories are covered by cloud automation. Its
pre-disable XML is retained locally for rollback; the audit JSON and XML contain
local inventory and are not published here. Cloud scheduling remains active.
LFS chunk backup remains EAAPI-specific; this audit does not claim replication
of GitHub secrets or unrelated provider settings.
