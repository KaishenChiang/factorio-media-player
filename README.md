# factorio-media-player

**English** · [简体中文](README.zh-CN.md)

Convert local video and audio into playable vanilla Factorio circuit blueprints for **Factorio 2.1.25 with Space Age**.

The generated circuit uses lamps for video, programmable speakers for audio, and a compact control circuit for playback. The project is designed for local processing. Media, diagnostics, Factorio game data, and fitting caches stay on the user's computer.

## Download

For ordinary Windows users, download the [Windows package](https://github.com/KaishenChiang/factorio-media-player/releases/download/v1.0.0/factorio-media-player-1.0.0-windows.zip) directly. You can also browse the [Release page](https://github.com/KaishenChiang/factorio-media-player/releases). Extract the entire folder and run `factorio-media-player.exe`.

The Windows package includes the application runtime, core numerical libraries, Tk/Tcl, and the release-selected FFmpeg build with separate third-party notices. Python installation is not required.

You need a local installation of **Factorio 2.1.25 and the official Space Age DLC**. The converter discovers the Factorio `data` directory automatically through common Steam locations. If the installation is in a custom location, choose the `data` directory in the runtime settings. Factorio game files and audio samples are not redistributed with this project.

## Basic use

1. Start `factorio-media-player.exe`.
2. Choose an MP4 or another supported local media file.
3. Select output content, resolution, color depth, audio fitting quality, and fitting device.
4. Generate the blueprint TXT. It is written beside the input file by default.
5. Import the complete TXT into Factorio, build and power the circuit, then use the playback control.

The interface supports Chinese and English. Output names are stable across languages.

## Options

| Option | Choices | Main effect |
| --- | --- | --- |
| Output content | Audio-video, video only, audio only | Selects which circuit sections are generated |
| Resolution | 160×90, 128×72, 96×54 | Changes lamp count and ROM risk |
| Color | RGB555, RGB444, RGB333 | Changes color precision and video ROM size |
| Audio fitting quality | High-quality fitting, fast fitting | Trades fitting time against audio accuracy |
| Fitting device | Automatic, GPU acceleration, CPU only | Selects optional CUDA acceleration for supported stages |

The video pipeline uses fixed 30 FPS processing. Higher resolution, higher color depth, longer media, and visually complex footage generally increase blueprint size and import memory. The converter estimates resource use and warns about high-risk selections without silently lowering quality.

High-quality fitting follows the accepted K3 lineage. If optional stem-separation software is unavailable, it continues with the high-quality K3 baseline and reports that fallback. Fast fitting skips separation and completes sooner, with a higher risk of audible noise or transient error. CUDA is optional and affects conversion only. Factorio playback does not use CUDA.

## Workflow

```mermaid
flowchart TB
    input([MP4 / WAV]) --> video[Video frames]
    input --> audio[Audio waveform]
    video --> image[Decode · scale · color quantization · ROM encoding]
    audio --> fit[Match native Factorio samples · fit per-tick controls]
    image --> circuit[Factorio circuit: lamps · combinators · speakers]
    fit --> circuit
    circuit --> blueprint[Blueprint JSON]
    blueprint --> output([Compressed blueprint TXT])
```

## Compatibility and limits

- Tested target is Factorio 2.1.25 with the official Space Age DLC.
- Input duration is limited to 300 seconds.
- Supported video colors are RGB555, RGB444, and RGB333.
- Large blueprints can require substantial clipboard, import, save, and runtime memory.
- A successful conversion does not guarantee smooth playback in every factory or client configuration.
- The converter does not upload media or modify Factorio saves and client settings.

## Recommended in-game audio settings

For the clearest presentation, keep only **Master volume** and **Alert sounds** enabled in the game's audio settings, and turn off the other sound categories. Press `Ctrl+Shift+F4` to hide the game interface while viewing the player.

## Development and project files

Developer installation and build instructions are in [docs/BUILDING.md](docs/BUILDING.md). Runtime behavior and troubleshooting are in [docs/USAGE.md](docs/USAGE.md). The public source selection excludes user media, Factorio data, models, caches, and private runtime settings.

## License

Original project code is released under the [MIT License](LICENSE). FFmpeg, Python packages, native libraries, optional CUDA components, model code, model weights, and Factorio assets have separate licenses and notices. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md).
