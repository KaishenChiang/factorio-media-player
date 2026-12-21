# Third-party components and redistribution

## Project code

The root MIT license covers this project's original code. It does not relicense dependencies, pretrained model weights, Factorio assets, input media, or media encoded into a generated blueprint. Preserve the original notices and terms of every redistributed component.

The project is independently developed and is not affiliated with or endorsed by Wube Software. Factorio and its assets belong to their respective owners. A user must supply a legitimate local game installation for native instrument samples. Game audio samples, prototypes and complete game assets are excluded from source and application distributions.

## Python dependencies

The following table summarizes the inspected dependencies. The exact wheel, version and bundled native libraries determine the complete terms. Use the generated notice inventory for the actual build.

| Component | Role | Declared terms and review |
| --- | --- | --- |
| NumPy | Numerical arrays and FFT | BSD-3-Clause and additional bundled-component terms in its license files |
| SciPy | Signal processing and optimization | BSD-3-Clause and bundled native-library notices |
| Pillow | Image handling | MIT-CMU and bundled image-library notices |
| SoundFile | Audio input/output | Python wrapper uses BSD-3-Clause. Its libsndfile library is separately licensed, including LGPL terms |
| threadpoolctl | Numerical thread-pool limits | BSD-3-Clause |
| CFFI and pycparser | SoundFile runtime dependencies | Preserve their installed license texts |
| CuPy | Optional CUDA numerical backend | MIT for CuPy, with additional terms for optional CUDA libraries |
| demucs-infer | Optional local source-separation implementation | MIT code, based on the original Demucs implementation |
| PyTorch | Optional separation runtime | BSD-style project license and numerous bundled third-party terms. The inspected wheel declares a compound license expression |
| PyInstaller | Windows application build tool | GPL with a bootloader exception. The exception permits distributing an application under its own license when its conditions are met |
| Python, Tcl and Tk | Desktop interpreter and UI runtime | Their runtime licenses apply independently of the project's MIT license |

Official component sources are available from [NumPy](https://github.com/numpy/numpy), [SciPy](https://github.com/scipy/scipy), [Pillow](https://github.com/python-pillow/Pillow), [SoundFile](https://github.com/bastibe/python-soundfile), [libsndfile](https://github.com/libsndfile/libsndfile), [threadpoolctl](https://github.com/joblib/threadpoolctl), [CuPy](https://github.com/cupy/cupy), [demucs-infer](https://github.com/openmirlab/demucs-infer), [PyTorch](https://github.com/pytorch/pytorch), and the [PyInstaller license documentation](https://pyinstaller.org/en/stable/license.html).

Installed package metadata is recorded as evidence. It does not establish that every license condition has been satisfied. In particular, collecting an LGPL text alone does not replace any applicable library-replacement, relinking, corresponding-source or source-offer obligation. Review the exact native libraries distributed with a binary.

## Demucs model weights

**The MIT license of the separation code must not be treated as permission for unrestricted use or redistribution of its pretrained weights.**

The current high-quality path uses the `htdemucs` model. In [the original Demucs issue 508](https://github.com/facebookresearch/demucs/issues/508), a maintainer stated that the weights were provided for research purposes. The separation package's MIT code declaration does not resolve separate model-weight rights or the rights in its training data.

This repository does not contain or mirror model checkpoints. A compatible local separation runtime may obtain weights from its configured upstream on first use. Users must review the terms applicable to the exact model and their intended use. Model weights are excluded from the source archive and desktop application. Unrestricted commercial model usage or redistribution is not claimed.

Any future model choice, bundled model download mechanism or model mirror must receive a separate rights review. Retain the selected model name, source and checkpoint identity in conversion reports.

## FFmpeg and CUDA runtimes

The source archive does not contain FFmpeg. The Windows single-package build can
include a separately reviewed executable at `tools/ffmpeg/ffmpeg.exe`. FFmpeg's
effective license depends on its exact build options. The current local
candidate includes `--enable-gpl` and `--enable-version3`, so it must be
described and distributed under its applicable GPL terms, never as MIT or
LGPL-only. See the [official FFmpeg legal guidance](https://ffmpeg.org/legal.html)
and the output of `ffmpeg -version` for the exact executable.

The package generator writes `notices/FFMPEG_BUNDLED.txt` with the binary hash,
version and build configuration. Before a public release, attach the applicable
FFmpeg license text, retain the required notices and provide the corresponding
source or a valid source-offer path for that exact build. If those obligations
are not accepted for the selected build, use a separately reviewed LGPL build or
leave FFmpeg external.

CuPy and PyTorch may load NVIDIA CUDA libraries from separately installed environments. Some inspected CUDA packages declare NVIDIA-proprietary terms. Their presence does not make those libraries MIT-licensed. The current desktop build excludes CuPy, PyTorch, CUDA libraries and pretrained models, and can use separately configured local environments. Do not copy a CUDA environment into a public application archive without reviewing the applicable redistribution terms.

## Media and generated output

No user songs, recordings, third-party music videos, private screenshots or fitted media coefficients belong in a source release. Public availability of a media file does not establish redistribution permission. A generated blueprint can encode protected music or video, so the converter's license does not grant permission to publish that encoded content.

Use the synthetic demonstration generator for distributable examples. Provide input media and game recordings in a public showcase only when the necessary rights are established.

## Attribution records

Development records describe consulting public Factorio API material, audio-reconstruction explanations, multi-resolution spectral-loss research and ROM-packing examples. The implementation is described in those records as independently written. A source-header audit found no copied third-party project license block, but that observation is not proof of complete code provenance.

Do not claim that public explanations or a project with no clear license authorize copying its code. Future contributions that adapt external code must retain the applicable notices and identify their source.

## Generating notices for a build

Run the collector with the interpreter and dependency environment used for the artifact.

```powershell
python scripts/collect_dependency_notices.py --scope core --output build/notices-core
python scripts/collect_dependency_notices.py --scope quality --output build/notices-quality
python scripts/collect_dependency_notices.py --scope cuda --output build/notices-cuda
```

Collect each environment separately when installed versions conflict. `--site-packages` can inspect explicit local package directories without importing optional runtimes, and `--python-home` selects the interpreter runtime whose notices should be copied. Build-tool notices can be collected with `--scope build`.

The output contains a package inventory, copied license texts and hashes, native-binary names, and manual-review items. It intentionally omits absolute environment paths. Include the relevant notices in a binary release and review transitive native components. Regenerate the inventory when build dependencies change.

## 中文摘要

项目MIT授权只覆盖自有代码。依赖、模型权重、FFmpeg、CUDA运行库、游戏音样与输入素材各自适用其原有条款。当前高质量路径使用的Demucs权重存在上游“研究用途”说明，不宣称可不受限制地商业使用或再分发。代码开源与模型授权须分别判断。

源码与程序不包含游戏音样、用户歌曲、录音或模型权重。二进制发行须附实际依赖的法律文本，并单独核对原生库的再分发条件。收集许可证文本和元数据不等于法律合规认证。
