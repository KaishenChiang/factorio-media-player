# factorio-media-player

**English** · [简体中文](README.zh-CN.md)

Convert local video and audio into playable vanilla Factorio circuit blueprints. Audio is reconstructed by waveform fitting against native Factorio instrument samples. The supported target is **Factorio 2.1.25 + Space Age DLC**.

## Download and use

Download the [Windows package](https://github.com/KaishenChiang/factorio-media-player/releases/download/v1.0.0/factorio-media-player-1.0.0-windows.zip), extract the complete folder, and run `factorio-media-player.exe`.

1. Choose a local MP4, video, WAV, or other supported media file.
2. Select output content, resolution, color depth, audio fitting quality, and fitting device.
3. Click Generate. The blueprint TXT is saved beside the input file by default.
4. Import the complete TXT into Factorio, build and power the circuit, then use the playback control.

The package includes the application runtime, core dependencies, Tk/Tcl, and FFmpeg. Python installation is not required. Factorio audio samples are read from the local Factorio installation. If automatic discovery does not find the `data` folder, choose it in runtime settings.

## Options

| Option | Choices | Effect |
| --- | --- | --- |
| Output content | Audio-video, video only, audio only | Selects generated circuit sections |
| Resolution | 160×90, 128×72, 96×54 | Changes lamp count and import risk |
| Color | RGB555, RGB444, RGB333 | Changes color precision and video ROM size |
| Audio fitting quality | High-quality fitting, fast fitting | Trades fitting time against audio accuracy |
| Fitting device | Automatic, GPU acceleration, CPU only | Selects optional CUDA acceleration |

Video processing is fixed at 30 FPS. Higher resolution, higher color depth, longer media, and complex footage generally increase blueprint size and import memory. The converter estimates risk and warns without silently changing the selected options.

High-quality fitting follows the accepted K3 lineage. Fast fitting skips optional separation and finishes sooner, with a higher risk of audible noise or transient error. If optional separation software is unavailable, high-quality fitting continues with the high-quality K3 baseline.

## Recommended in-game settings

For the clearest presentation, keep only **Master volume** and **Alert sounds** enabled in the game's audio settings, and turn off the other sound categories. Press `Ctrl+Shift+F4` to hide the game interface while viewing the player.

More details are available in [Usage](docs/USAGE.md). The project code uses the [MIT License](LICENSE). Third-party components have separate notices in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
