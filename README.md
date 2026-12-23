# factorio-media-player

**English** · [简体中文](README.zh-CN.md)

Convert local video or audio into playable Factorio blueprints. Audio is reconstructed by waveform fitting against native Factorio instrument samples. The supported target is **Factorio 2.1.25 + Space Age DLC**.

## In-game Playback Demo

85-second in-game recording, including the playback controls and original game audio.

https://github.com/user-attachments/assets/45cdc880-6947-43ce-badd-40c516371145

## Download and use

**For direct use, download the [Windows package](https://github.com/KaishenChiang/factorio-media-player/releases/download/v1.0.3/factorio-media-player-1.0.3-windows.zip)**, extract the full folder, and double-click `factorio-media-player.exe`.

The v1.0.3 Windows package supports CPU fitting and includes CuPy auto-detection for the optional GPU path. A local candidate passed a CUDA kernel check and short audio conversion.

### Optional GPU acceleration

GPU acceleration only supports compatible NVIDIA GPUs and drivers. CPU fitting does not require Python or CUDA. To enable GPU acceleration:

1. Install the [Python 3.12.10 x64 Windows installer](https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe).
2. Open PowerShell and run this command. It downloads and installs CuPy and the required CUDA components, so no separate CuPy download or full CUDA Toolkit installation is needed.

   ```powershell
   py -3.12 -m pip install --user "cupy-cuda13x[ctk]"
   ```

   The components are large, so wait for the command to finish. PowerShell shows download and installation progress. Continue only after `Successfully installed` appears.

3. Restart the converter and select **GPU acceleration**. The updated app detects the installation automatically. A compatible NVIDIA driver is still required.

### Conversion steps

GitHub's automatic `Source code (zip)` is intended for developers and does not include a ready-to-run EXE. For direct use, download the Windows package above.

1. Choose a local video or audio file up to 300 seconds long.
2. Select output content, resolution, color depth, audio fitting quality, and fitting acceleration.
3. Click Generate. The blueprint TXT is saved beside the input file by default.
4. Import the complete TXT into Factorio, build and power it, then turn on the playback switch.
5. For the clearest presentation, keep only **Master volume** and **Alert sounds** enabled in the game's audio settings, turn off the other sound categories, then press `Ctrl+Shift+F4` to hide the game interface.

> [!WARNING]
> High-quality audio fitting can take a long time and may take hours. The app shows an estimate before it starts.
>
> If estimated blueprint TXT size exceeds 100 MB, copying or importing may stutter. Save the game before importing a large blueprint.

Each blueprint includes a solid rectangular space-platform foundation covering the circuit. Use it on a space platform. Separate electric poles are unnecessary. In a local full-length sample, the foundation added about 1.12 MB to the TXT.

The package includes the application runtime, core dependencies, Tk/Tcl, and FFmpeg, so Python installation is not required. Factorio audio samples are read from the local Factorio installation. Media, diagnostics, Factorio data, and fitting caches stay on the user's computer. The default cache location is `.factorio-media-player` beside the application.

## Options

| Option | Choices | Effect |
| --- | --- | --- |
| Output content | Audio-video, video only, audio only | Selects generated circuit sections |
| Resolution | 160×90, 128×72, 96×54 | Changes lamp count and import risk |
| Color | RGB555, RGB444, RGB333 | Changes color precision and video ROM size |
| Audio fitting quality | High-quality fitting, fast fitting | Trades fitting time against audio accuracy |
| Fitting device | GPU acceleration (default), CPU only | GPU acceleration requires a usable NVIDIA CUDA environment. The CPU still participates. |

Video processing is fixed at 30 FPS. The video ROM quantizes color to the selected RGB depth, packs two frames into each circuit word, and stores frame-to-frame color deltas. The blueprint string is then compressed, reducing the volume of video data the circuit must read compared with storing each full frame independently. Higher resolution, higher color depth, longer media, and complex footage still increase blueprint size and import memory.

High-quality fitting follows the accepted K3 lineage. Fast fitting skips optional separation and finishes sooner, with a higher risk of audible noise or transient error. If optional separation software is unavailable, high-quality fitting continues with the high-quality K3 baseline.

GPU acceleration can reduce high-quality fitting time, but it is optional. AMD, Intel, and integrated GPUs are unsupported. The app checks the CUDA device and runs a small kernel test. If unavailable, it explains why and offers CPU-only mode. Source users can install the project's `cuda12` or `cuda13` extra. One local full-length Hua Niao Feng Yue GPU fit took about 49 minutes. Actual time varies by hardware and media.

CPU fitting in the standard Windows package does not require Python, CuPy, or CUDA. GPU fitting still uses the CPU for part of preparation and export. One local full-length high-quality fit took about 100 minutes on CPU and 49 minutes with GPU acceleration. Actual time varies by hardware and media.


## More information and license

See [Usage](docs/USAGE.md), the [MIT License](LICENSE), and [third-party notices](THIRD_PARTY_NOTICES.md).
