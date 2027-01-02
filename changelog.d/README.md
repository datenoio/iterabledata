# Changelog fragments

Add a file here instead of editing `CHANGELOG.md`. Pull requests that edit the
same section of `CHANGELOG.md` conflict with each other after every merge.

- Name: `<name>.<category>.md`. Use the branch topic as the name, for example
  `gml-repeated-properties.fixed.md`.
- Category: `added`, `changed`, `deprecated`, `removed`, `fixed` or `security`.
- Content: a Markdown list, in the form it will have in `CHANGELOG.md`:

  ```markdown
  - **GML keeps all values of a repeated property.** They are read as a list.
    - Details go in nested items.
  ```

A pull request can add several fragments. Changes that users cannot notice, such
as CI or tests, need none.

`python dev/scripts/changelog.py check` validates the fragments.
`python dev/scripts/changelog.py collect` moves them to the `[Unreleased]`
section of `CHANGELOG.md`; run it when you prepare a release.
