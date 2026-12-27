# Working on AA-CLI

## Keep each change easy to follow

- Start with the [code walkthrough](docs/architecture.md). Keep shared decisions in the package that owns them. Both the GUI and terminal use the same command grammar and live worker.
- Look for an existing helper or test fixture before adding another implementation. Keep the common path inexpensive. Reuse readings from the same frame and do extra work only when a change or a failed check calls for it.
- Write for a Python reader who is new to game automation and image processing. Explain what each module and function receives, what it returns or changes, and why any non-obvious check is needed. Expand a new abbreviation on first use.
- When working with images, say whether a point uses reference pixels, a fraction of the game window or a physical desktop position. Explain how the next screen confirms the intended action.
- Keep tests in the corresponding folder under `tests/`. Share reusable screen builders, clocks and input doubles in `tests/support/`.
- Update the walkthrough if a responsibility moves. Keep user commands in the README and release notes in the changelog. Change the package version in `aa_cli/__init__.py`.

## Verify the change

Run the relevant tests as you work. From the project environment, use these checks before publishing a restructuring or release.

```powershell
python -m ruff check aa_cli tests
python -m ruff format --check aa_cli tests
python -m unittest discover -s tests -t . -q
git diff --cached --check
```

The [development instructions](README.md#development) cover the optional tools, capture-dependent tests and the stand-in desktop check. State which checks ran and which were skipped. A live match sends real input and may spend in-game resources. Respect the operator's current decision about live testing.

## Publish small, complete changes

For work authorized by the maintainer in the Jerrytd579/AA-CLI checkout, commit each complete change or version separately. Use a short subject and a detailed body explaining the problem, the behavior after the change and how it was checked. Push tested commits to the agreed GitHub branch regularly during longer work and verify that GitHub shows the intended commit.

Review the staged paths before pushing. Keep private captures, settings, reports, credentials and unrelated local edits out of the public repository. Preserve existing remote commits and never force-push over another contributor's work. If the current request asks for a local draft or a pause, follow that request.
