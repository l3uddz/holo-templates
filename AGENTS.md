# Agent guide

Community templates for [holo](https://github.com/l3uddz/holo). holo reads the
latest release of this repository on every host that uses the default
preferences. This repository holds no holo code.

## Layout

- `<template>/`: one template, with its questions in `template.toml` and its
  Compose file in `compose.yml`. Every top-level folder that is not hidden goes
  into the release archive, so add such a folder only for a template.
- `CONTRIBUTING.md`: how to create, change and check a template.
- `.github/workflows/ci.yml`: checks the templates with a released holo and runs
  smoke tests for changed templates on pull requests.
- `.github/workflows/smoke.yml`: reusable workflow that renders and boots
  templates until healthy (used by `ci.yml`, `release.yml`, and
  `smoke-weekly.yml`).
- `.github/workflows/release.yml`: checks, smoke-tests, and publishes a tag.
- `.github/scripts/smoke.py` and `.github/smoke/<template>.toml`: smoke-test
  runner (using `holo docker templates render`) and flat per-template answers
  (optional runner-only `[env]`/`[files]`/`timeout_seconds` go in
  `.github/smoke/<template>.smoke.toml`). Keep these under `.github/` so they
  stay out of the release archive.

## Templates

Before you create or change a template, read [CONTRIBUTING.md](CONTRIBUTING.md)
and the parts of the holo docs that it links to. holo defines the format, so do
not write the syntax from memory and do not copy it into this repository. If
the holo docs miss something, fix them there.

Run `holo docker templates check .` before you push. If a new or changed
template asks a question without a default or mounts a host path outside
`HOLO_DATA_DIR`, add its answers in `.github/smoke/<template>.toml`. Never
publish a release in a fork, or deploy a template, unless the user asks.

## Delivery

- Never commit to `main`. Start a branch `<type>/<slug>` from `main` and open a
  pull request. A ruleset requires the pull request, the CI job `check` and a
  merge commit. GitHub deletes the branch after the merge.
- Commit subjects and PR titles use `<type>(<scope>)[!]: <summary>`, with at
  most 72 characters. The scope is the template, such as `plex`, or `ci`,
  `readme` or `agents`.
- The maintainer merges pull requests. Do not merge one yourself.
- A merge publishes nothing. Follow
  [Publish a release](README.md#publish-a-release), and push a tag only when
  the maintainer asks for a release.
