# Build and verification procedure

## Scope

The validated development target is Windows with Python 3.12. CPU fitting,
optional CUDA and optional stem separation are separate runtime capabilities.
No game process is required to build the Python package or application.

README and project presentation are maintained separately. Integrate those
approved files before producing a final public source archive.

## Development environment

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e . -r requirements-dev.txt
$env:PYTHONPATH='src'
$env:PYTHONUTF8='1'
$env:OPENBLAS_NUM_THREADS='2'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

`requirements-lock.txt` records the inspected base numerical environment.
`pyproject.toml` defines direct runtime and optional requirements. The lock
does not cover CUDA, model weights or an entire operating system. Do not install
both CuPy CUDA wheel variants into the same environment.

Optional high-quality separation uses the pinned `quality` extra or a separate
configured interpreter. The model's terms are independent of the code license.
The optional environments are not prerequisites for base CPU imports.

## Synthetic integration input

```powershell
python scripts/make_demo.py --output outputs/demo --seconds 2
python scripts/make_demo.py --output outputs/audio-demo --seconds 2 --audio-only
```

Video generation requires an existing FFmpeg executable. The WAV-only command
uses the Python standard library. The generator refuses to overwrite an existing
demo. Generated media do not belong in the source archive.

## Public source selection

The development workspace contains historical experiments that are not product
entry points. Review the selected product import closure instead of uploading
the entire workspace.

```powershell
python scripts/check_release.py --report work/source-audit.json
python scripts/prepare_source_release.py --output work/source-review
```

The default output is a local component-review tree and ZIP, with SHA256 and a
file manifest. It excludes README pending its separate editorial task, so that
default tree is intentionally not a final buildable source release.

After the approved README is integrated, use a fresh output directory.

```powershell
python scripts/prepare_source_release.py --include-readme --output work/final-source
```

Run the checks and build from that staged tree. The selection excludes private
configuration, development history, media, game samples, weights and caches.
The scanner is a deterministic content check, not a guarantee of complete
security or licensing review.

## Python distributions

From the reviewed, README-integrated source tree run the following commands.

```powershell
python -m build --outdir dist
python -m pip install --no-deps --target build/import-check dist/<built-wheel>.whl
```

`<built-wheel>` refers to the actual generated filename. Inspect wheel and
sdist contents for private files and verify entry points and packaged profile
resources. Do not build a public wheel directly from the full historical workspace.

## Windows desktop application

Install the development requirements, then build from the reviewed source tree.

```powershell
python scripts/build_local.py --output dist/windows-local --work-root build/desktop
```

The build uses a directory-based EXE. Keep its entire folder together. It
includes the basic CPU runtime and source files required by checkpoint identity
and external optional interpreters. CUDA, separation runtimes, FFmpeg, game
samples and model weights are not bundled.

For a local CUDA-enabled package, install exactly one matching CUDA extra into
the build environment and select it explicitly.

    python -m pip install -e ".[cuda13]"
    python scripts/build_local.py --output build/windows-cuda13 --cuda-variant cuda13 --ffmpeg path/to/ffmpeg.exe

The CUDA variant collects CuPy, the selected CUDA component files and a
separate dependency-notice inventory. A compatible NVIDIA display driver is
still required at runtime. The generated notice inventory is not a legal
certification. Review every included native component and its applicable
redistribution terms before publishing or sending the package.

`--private-runtime` is for machine-local trials only. Never upload an artifact
containing that configuration. A clean artifact still needs dependency and
model setup validation on another computer before it is described as portable.

## Binary notices and checks

```powershell
python scripts/collect_dependency_notices.py --scope core --output build/notices-core
```

Copy the relevant notice texts and inventory into the desktop directory. Review
native-library source/relinking obligations separately. Build tools, optional
GPU environments and separation environments use separate notice scopes.

The EXE supports hidden `--self-check output.json` and
`--gui-self-check output.json` validation modes. Worker integration requests
use local JSON event files and logs. These modes do not start the game.

## Automation boundaries

The CI configuration tests the base project and builds Python artifacts. The
Windows workflow is manually triggered and stores an Actions artifact only.
It does not publish a GitHub Release or upload user media. A workflow file
existing locally does not establish that it has run successfully on GitHub.
