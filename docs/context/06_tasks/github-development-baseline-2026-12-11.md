# Private GitHub development baseline — 2026-12-11

## Authorized publication path

After the local audit below, the owner authorized a separate sanitized root history.
The private development checkpoint includes the source, documentation and attribution.
Owner media, model weights, runtime downloads, binaries and historical screenshots are
outside the publication tree. The original branch and complete history remain local.
See the [Windows build and setup guide](../../../README.md).

## Original repository audit

The native FilmCraft-based Rust editor and Python backend are in the local `studio` branch at
`9f3094eb03ad3ea508ec76720896f1663d892178`. The initial audit found 103 modified tracked
paths, 133 untracked paths and an empty index. Work in progress includes native workflow
and UI changes, backend adapters and tests, tools and packaging, ICM records and the System Map.
The one-source-video-per-project requirement remains in the [Master Goal](../../dubforge/DUBFORGE-MASTER-GOAL.md).

GitHub CLI authenticated with the prospective owner account. No Git remote was configured, and
GitHub could not resolve `golubhaiyaoffice-hue/dubcraft-studio`. No repository was created, no
commit was made and nothing was pushed. The planned repository visibility is private.

## Privacy gate

The credential scan found no matches for known provider tokens, private keys, credential-bearing
URLs or high-entropy secret assignments in the audited checkout, reachable Git objects or commit
messages. The candidate file list excluded local settings, QA outputs, user projects, source
videos, takes, model weights, runtimes, logs and build outputs. Six tracked `.fcproj` files are
format test fixtures.

Several committed captures show source footage. The audit could not establish the source licence
or find the attribution sidecars cited by the screenshot guide. Commits `cb3fdcb`, `bf4f0f1`
and `59e8f96` carry screenshot content under
[docs/dubforge/screenshots](../../dubforge/screenshots/README.md). A new commit that omits
these files would still publish their earlier revisions. Publication is blocked until the owner
confirms these captures are approved for the private repository and the attribution requirement
is satisfied, or authorizes a separate audited history that excludes them. Local evidence was
preserved.

The proposed checkpoint retains Rust and Python sources, tests, fixtures, dependency manifests,
`Cargo.lock`, the default backend configuration, packaging scripts, license files, attribution,
project documentation and the [System Map](../../../map/AGENTS.md). Windows setup is recorded
in the [Alpha instructions](../../dubforge/WINDOWS-ALPHA.md). AI models and model-specific
environments remain separately installed.

## Verification

| Command or check | Result |
| --- | --- |
| `cargo test --locked --offline -p filmcraft-ui-egui dubforge::` | 24 passed |
| `python -m pytest backend/tests -q` | 111 passed, 3 failed, 3 subtests passed |
| Same Python suite in a fresh Python 3.11 environment in a separate source-only copy | Same results. Dependencies installed from the backend manifest plus pytest. `pip check` passed. |
| `cargo metadata --locked --offline --no-deps --format-version 1` and `cargo check --locked --offline -p filmcraft` in the source-only copy | Passed with the local Cargo dependency cache. |
| `cargo build --locked --offline -p filmcraft` in the source-only copy | Passed in 2m 22s with an empty build directory and cached Cargo dependencies. The build produced `filmcraft.exe`. |
| Focused backend inventory tests in a separate archive of committed `HEAD` | Two Voice Studio inventory failures reproduce. The committed Explanation contract test passes there. |
| Link checker | Project context, System Map and DubCraft documentation passed. Local-only evidence paths follow the repository's link checker exclusions. |

The working checkout's Explanation contract test still expects HTTP 409 for an empty narration
body. The newer independent-import path returns HTTP 400 (`NARRATION_INVALID`). The current
baseline task left that contract and its test untouched. The Voice Studio failures concern query
string handling in route matching and a stale OpenAPI snapshot. A remote clean clone, independent
Windows installation and product acceptance are pending.

After resolving the screenshot-history gate, finish the private checkpoint, verify the
remote's visibility and exact `studio` commit, then clone that branch and repeat the setup.
Treat independent Windows installation and owner acceptance as separate release checks.
