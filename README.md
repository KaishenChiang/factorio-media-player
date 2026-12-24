# factorio-media-player

**English** · [简体中文](README.zh-CN.md)

A video and audio converter for Factorio that generates playable circuit-network blueprints. Watch videos on lamp displays, with audio reconstructed by waveform fitting against native Factorio instrument samples.

Supports **Factorio 2.1.25 + Space Age DLC**.

## In-game Playback Demo

https://github.com/user-attachments/assets/44147f71-6938-4f96-bcc1-34ce876dfedc

## Download and use

**For direct use, download the [Windows package](https://github.com/KaishenChiang/factorio-media-player/releases/download/v1.0.4/factorio-media-player-1.0.4-windows.zip)**, extract the full folder, and double-click `factorio-media-player.exe`.

1. Choose a local video or audio file up to 300 seconds long.
2. Select output content, resolution, color depth, audio fitting quality, and fitting acceleration. Select **CPU only** if GPU acceleration is not configured.
3. Click **Generate blueprint**. The blueprint TXT is saved beside the input file by default.
4. Import the complete TXT into Factorio, build and power it, then turn on the playback switch.
5. For the clearest presentation, keep only **Master volume** and **Alert sounds** enabled in the game's audio settings, turn off the other sound categories, then press `Ctrl+Shift+F4` to hide the game interface.

> [!WARNING]
> High-quality audio fitting can take hours. Time estimates are approximate and updated during conversion.
>
> Copying or importing a blueprint TXT larger than 100 MB may stutter.

The blueprint includes a space-platform foundation. Using it on a space platform is recommended. Electric poles are unnecessary.

### Optional GPU acceleration

GPU acceleration only supports compatible NVIDIA GPUs and drivers. To enable GPU acceleration, follow these steps.

1. Install the [Python 3.12.10 x64 Windows installer](https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe).
2. Open PowerShell and run the following command. It automatically downloads and installs CuPy and the required CUDA components.

   ```powershell
   py -3.12 -m pip install --user "cupy-cuda13x[ctk]"
   ```

   PowerShell shows download and installation progress. Wait for the command to finish.

3. After installation, restart the converter and select **GPU acceleration**. The app detects the installed environment automatically.

The package includes the application runtime, core dependencies, Tk/Tcl, and FFmpeg. CPU fitting does not require a separate Python installation. Factorio audio samples are read from the local Factorio installation. Media, diagnostics, Factorio data, and fitting caches stay on the user's computer. The default cache location is `.factorio-media-player` beside the application.

## Options

| Option | Choices | Effect |
| --- | --- | --- |
| Output content | Audio-video, video only, audio only | Selects generated circuit sections |
| Resolution | 160×90, 128×72, 96×54 | Changes lamp count and video ROM size |
| Color | RGB555, RGB444, RGB333 | Changes color precision and video ROM size |
| Audio fitting quality | High-quality fitting, fast fitting | Trades fitting time against audio accuracy |
| Fitting acceleration | GPU acceleration, CPU only | GPU acceleration requires NVIDIA CUDA. The CPU still participates. |

Video processing is fixed at 30 FPS. The video ROM quantizes colors to the selected RGB depth, stores differences between adjacent frames, and packs pairs of consecutive pixel values or deltas into 32-bit signal values. The blueprint string is then compressed. Higher resolution, higher color depth, longer media, and complex footage still increase blueprint size and import memory.

Fast fitting finishes sooner, with a higher risk of audible noise or transient error.

GPU acceleration requires an NVIDIA GPU and compatible driver. It uses CUDA and CuPy for GPU computation, while fitting preparation and some calculations remain on the CPU. On this machine, high-quality fitting of the full-length 《花鳥風月》 took 100 minutes using only the CPU and 49 minutes with GPU acceleration. Actual time varies by hardware and media.

## More information and license

See [Usage (Chinese)](docs/USAGE.md), the [MIT License](LICENSE), and [third-party notices](THIRD_PARTY_NOTICES.md).
