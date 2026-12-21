# Third-party notices

The project's own source code is distributed under the root MIT license.
Dependencies and external assets retain their original licenses.

See `docs/THIRD_PARTY.md` for the distribution boundaries and
`docs/DEPENDENCIES.md` for the inspected runtime components.

Before distributing a binary, generate notices from the exact build environment.

```text
python scripts/collect_dependency_notices.py --scope core --output build/notices-core
```

Include the resulting `licenses` directory, `dependency_notices.json` and its
generated notice summary alongside the binary. The generated inventory records
installed metadata and legal texts. It does not certify source-offer,
relinking or other obligations for bundled native libraries.

Python, Tcl/Tk, NumPy, SciPy, Pillow, SoundFile, CFFI and their native components
may appear in the base desktop runtime. Optional PyTorch, CuPy and NVIDIA
components require separate inventories if redistributed. The current local
trial uses external optional environments and does not bundle them.

The source archive does not include FFmpeg. The Windows single-package build may
include an independently reviewed FFmpeg binary under `tools/ffmpeg/`. That
binary keeps its own license and notices and is not covered by the project's MIT
license. `notices/FFMPEG_BUNDLED.txt` records the exact build and hash. Do not
publish a bundled FFmpeg until its build terms, notices and corresponding-source
obligations have been reviewed.

Factorio sound samples, model weights and user media are not included in either
source preparation or the application build. Demucs implementation licensing
does not establish unrestricted rights to its pretrained weights. Do not mirror
or bundle weights without confirming their specific terms.

No copyrighted demonstration songs, recordings or media-derived blueprint ROMs
are supplied. Generate the synthetic example locally for reproducible tests.
