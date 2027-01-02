# Releasing

Releases are made from a version tag such as `v1.2.3`. The `Release` workflow
builds the wheel and source distribution once, checks their metadata and
contents, installs the wheel in a clean environment, and uploads those exact
artifacts for publication and the GitHub release.

PyPI publication runs in the protected `pypi` environment using the
`PYPI_API_TOKEN` repository secret. Prefer migrating to GitHub OIDC Trusted
Publishing once a matching PyPI publisher is registered for this repository,
workflow, and `pypi` environment.

For a normal release:

1. Run `python dev/scripts/changelog.py collect` to move the fragments from `changelog.d/` to the
   `[Unreleased]` section of `CHANGELOG.md`. Rename that section to the new version and add an empty
   `[Unreleased]` section.
2. Update `iterable/__init__.py`.
3. Run the full CI matrix on the release branch with `gh workflow run ci.yml --ref <branch>`. Pull requests
   run only part of it. Merge when it passes.
4. Create and push an annotated `v<version>` tag.
5. Review the build, wheel smoke test, provenance, and GitHub release jobs.

The manual workflow trigger accepts a tag for recovery or a pre-approved
release rerun. If PyPI publication is unavailable, keep the protected build
artifacts and resolve the environment or publisher configuration before a
rerun; do not add a long-lived token or rebuild a different artifact locally.
