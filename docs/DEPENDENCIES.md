# Dependency and build inventory

## Supported configuration

The inspected desktop development configuration uses Windows and Python 3.12. The public installation instructions and `pyproject.toml` define the required runtime dependencies. A historical development-environment freeze can contain unrelated experimental tools and must not be treated as the minimal application dependency set.

| Feature | Required components | Distribution boundary |
| --- | --- | --- |
| Video conversion | NumPy, SciPy, Pillow and FFmpeg | Python packages can be installed from their distributors. FFmpeg is supplied separately |
| Fast audio fitting | Core numerical packages, SoundFile, threadpoolctl and a local Factorio installation | Game samples remain on the user's computer |
| High-quality audio fitting | Fast-audio dependencies, demucs-infer, PyTorch and a compatible model | Code, runtime and model terms are separate. Model weights are excluded from releases |
| CUDA fitting | A compatible CuPy CUDA 12/13 installation, NVIDIA GPU/driver and CUDA runtime dependencies | Optional. The v1.0.3 Windows package detects CuPy in a matching Python 3.12 user/system environment. |
| Desktop UI | Python's Tkinter, Tcl and Tk | Included in the inspected local Windows application build |
| Windows packaging | PyInstaller and build tools | Development dependency, separate from application requirements |

The standard CPU package leaves CuPy and NVIDIA CUDA runtime files outside the application directory and detects a matching user installation. Frozen-app CUDA kernel checks and a short audio conversion passed using a separate Python user installation on the development computer. This does not establish compatibility with every Windows machine or driver.

## Inspected versions

These values describe the local inspection performed on December 21, 2026. They are evidence about one build environment and are not a promise that the latest release of each dependency is compatible.

| Scope | Inspected packages |
| --- | --- |
| Core | NumPy 2.5.5, SciPy 1.18.1, Pillow 13.0.0, SoundFile 0.14.0, threadpoolctl 3.8.0 |
| Core transitive dependencies | CFFI 2.1.1, pycparser 3.12, typing_extensions 4.16.0 |
| Optional CUDA | cupy-cuda13x 14.3.0 |
| Optional separation | demucs-infer 4.4.0, PyTorch 2.16.0+cu132 |
| Packaging | PyInstaller 6.22.3 |
| Desktop interpreter | Python 3.12.10 with Tcl/Tk 8.6 runtime files |

NVIDIA runtime packages and numerous transitive PyTorch components have their own versions and notices. Consult the generated inventory for the exact installed set. Do not replace that evidence with the short table above.

The installed demucs-infer 4.4.0 metadata declares MIT for its code. Upstream package distribution and installation directions can change. Upgrade the optional separation package deliberately and re-run quality, cache-identity and compatibility checks before changing the supported version.

## Minimal dependency records

The published runtime requirements should contain the application's direct dependencies and the reproducible versions chosen for a release. Experimental acquisition, transcription, MIDI or analysis tools are not required merely because they were installed in a development environment.

The earlier environment freeze included `yt-dlp`, `pycryptodomex`, `mido` and other research tools. Do not add these to a clean end-user installation unless a public, supported feature actually requires them. Audit imports in the production entry points before expanding requirements.

CUDA 12 and CUDA 13 CuPy variants are alternatives for different environments. Installing both variants together is unsupported by this project. Choose an appropriate wheel for the actual driver/runtime combination and verify it with the environment worker. CPU-only users do not need CUDA packages.

## Notice collection

The standard-library collector reads distribution metadata and installed legal-text files without importing CuPy, PyTorch or the separator. For a core inventory run the following command in the build environment.

```powershell
python scripts/collect_dependency_notices.py --scope core --output build/notices-core
```

Use a separate output for each optional environment. The collector walks normal dependency declarations, evaluates available environment markers, copies discovered legal texts, and records hashes. If marker evaluation or a required package is unavailable, it records that limitation instead of declaring the collection complete.

The inspected core inventory resolves eight installed packages. The inspected separation inventory resolves 26 packages when read with marker support, and the effective CuPy environment resolves six. These counts are environment-specific and do not constitute a software bill of materials for a future artifact.

Inspect `manual_review_required` in the generated JSON. A binary inventory also needs the Python, Tcl/Tk and native-library notices from the exact build. A file matcher intentionally excludes Python code located inside a `licenses` package from being mistaken for a legal text.

## External executables and model checkpoints

Record the FFmpeg version and build configuration used for a conversion or release validation. Do not assume that all FFmpeg downloads have identical terms.

The model name and checkpoint source must be reviewed separately from the separator implementation. See [the third-party notice](THIRD_PARTY.md) for the upstream research-use statement associated with Demucs weights. The project does not mirror or bundle those weights and makes no unrestricted commercial-model-use claim.

## 中文摘要

基础依赖、GPU环境、音轨分离环境和打包工具分别管理。历史开发环境锁文件可能含实验工具，不应整体当成用户必装依赖。升级依赖后要重新验证数值、缓存、音质和打包，不把“当前可安装”当作已经兼容。

公开源码不包含任何机器环境目录。发行包的依赖清单须从实际构建环境重新生成，第三方模型和原生运行库仍需分别核对授权。
