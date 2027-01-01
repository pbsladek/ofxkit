# Publishing a release

Use Conventional Commits on `main`. A `fix:` commit normally bumps the
patch version and a `feat:` commit bumps the minor version. Release Please
reads the commits since the last release.

## Maintainer commands

Install uv, Git, GitHub CLI, Make and npm. Authenticate with `gh auth login`
and configure Git push access to `pbsladek/ofxkit`. Run from the repository root.

```sh
make release-preflight
```

This local check rebuilds the wheel and source archive under
`build/release/dist/`, validates their contents and version, and writes
release notes, SHA-256 checksums and a CycloneDX inventory of locked runtime
dependencies. It does not upload anything.

To **publish** the next version from GitHub's `main`, run

```sh
make release
```

This runs Release Please locally with your GitHub CLI identity, updates
`uv.lock` in a temporary checkout and waits for CI. The command merges the
release PR under normal repository rules and waits for publication.
It marks the PR as tagged only after verification. Local unpushed changes
are excluded. The GitHub Actions setting for creating and approving PRs
can remain off.

## What triggers publication

A push to `main` changing `.release-please-manifest.json` starts
[release.yml](../.github/workflows/release.yml). The initial manifest
publishes 0.1.0. Subsequent changes must increase the version. Ordinary
commits and tag pushes do not trigger publication.

The workflow builds once, tests the installed wheel on Python 3.14 and 3.15,
attests provenance and the dependency inventory, then uploads the tested
archives and checksums to GitHub. The PyPI job uses OpenID Connect with the
`pypi` environment restricted to `main`. The trusted publisher must match
`pbsladek/ofxkit`, workflow filename `release.yml`, environment `pypi` and
PyPI project `ofxkit`. No PyPI secret is needed. The final job compares both
PyPI file hashes with the build.

## Recovery

```sh
make release-runs
make release-watch RUN_ID=12345
```

For a transient failure, use **Re-run failed jobs** on the original release
run so it reuses the tested artifacts. If the original commit is still the
tip of `main`, a manual dispatch also accepts its exact tag, such as
`v0.1.0`. A conflicting tag or distribution stops publication. Never move a
published tag or replace published files. Release a new version for changes.
Run `make release` again after a successful retry to finish a pending release PR.
