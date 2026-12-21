# Contributing

Use Python 3.12 for the currently validated development workflow. Install the
base project and development requirements in an isolated environment. Technical
setup and build commands are documented in `docs/BUILDING.md`.

## Changes

- Keep video encoding, audio quality and execution device independent.
- Preserve existing output files and content-addressed checkpoints.
- Do not silently lower quality, change the game configuration or alter saves.
- Keep GUI updates on the Tk event loop and run expensive work in workers.
- Maintain Chinese and English UI strings together. Keep internal option IDs stable.
- Add deterministic tests with synthetic signals and images. Do not add songs,
  recordings, game sound samples, model weights, generated media ROMs or private paths.
- Distinguish measured results from estimates. Short tests do not establish
  whole-song performance, arbitrary-media quality or a game engine limit.

## Tests

Run `python -m unittest discover -s tests -v` with `PYTHONPATH=src` and
`OPENBLAS_NUM_THREADS=2`. CUDA numerical tests skip when their optional runtime
is absent. GUI tests require a working desktop display. A private game
installation is not required for the portable regression suite.

Use the synthetic demo generator for integration tests. Game import and
listening checks are separate, explicitly documented manual checks.

## Pull requests

Describe the change, validation performed and remaining limitations. Include UI
screenshots only from the application or redistributable synthetic examples.
Avoid publishing private paths in logs. Cite any external code or assets and
verify their licenses before including them.

The repository's own code is MIT-licensed. Contributions must be compatible
with that license. Third-party software and model weights retain their own terms.
