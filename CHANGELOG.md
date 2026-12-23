# Changelog

## 1.0.4 — 2026-12-23

- Return to the main window after switching from unavailable GPU acceleration to CPU only. Conversion starts only after Generate blueprint is clicked again.
- Apply the same behavior to both GPU preflight failures and GPU errors during conversion startup.
- Add regression coverage for switching, cancellation, and restarting from the Generate blueprint button.
- Include an 85-second in-game playback demo in both READMEs and use an English heading on the English page.

## 1.0.3 — 2026-12-23

- Default fitting acceleration to GPU and keep CPU-only as the alternative.
- Check GPU availability before conversion and offer a clear CPU-only switch when the CUDA environment is unavailable.
- Document optional CUDA and CuPy requirements for Windows and source installations.
- Add an explicit CUDA-enabled local Windows build mode with a separate dependency-notice inventory.
- Keep GPU failure dialogs free of download links and provide setup steps in the README.
- Apply the gear artwork directly to the Tk window icon as well as the Windows executable.
- Detect matching user-installed CuPy CUDA components from Python 3.12 without bundling NVIDIA runtimes in the standard Windows package.

## 1.0.2 — 2026-12-22

- Fix ROM preflight handling of resolution choices in the desktop interface.
- Accept and validate both product resolution IDs and explicit width-height pairs.
- Close sampled video frame mappings before Windows removes preflight files.

## 1.0.1 — 2026-12-22

- Show compact ROM and fitting-time warnings before full conversion begins.
- Estimate ROM from brief, distributed video samples and keep the estimate advisory.
- Make the Windows application the clearest download path for first-time users.
- Reduce the public Windows package's external worker source to the required runtime modules.

## 1.0.0 — 2026-12-21

- Fall back from zero or invalid SoundFile MP4 duration to the FFmpeg stream banner.
- Pad a decoded video by its final frame when the audio duration grid has one more frame.
- Use a project-owned gear icon in Windows builds instead of PyInstaller's default feather.
- Provide a single Windows package with bundled FFmpeg and separate GPL notices.
- Add English and Simplified Chinese README pages with direct release downloads.
- Document recommended in-game audio settings for the clearest presentation.

This was the first public Windows release of factorio-media-player.

## 0.1.4 — unreleased

- Move the input file action to the left with a clear primary-action treatment.
- Add matching thin outlines around the Video and Audio option groups.
- Use a single bilingual font family and reserved bilingual label widths.
- Keep control positions and font metrics stable when switching languages at
  default and smaller window sizes.

## 0.1.3 — unreleased

- Add matching Video and Audio section headings.
- Use explicit system font fallbacks and a consistent typography scale.
- Add MIT licensing and repository maintenance, test, build and source-review files.
- Prepare a curated source tree that excludes private experiments, media and caches.
- Keep publication and final README integration separate from local preparation.

## 0.1.2 — local trial

- Replace filled option tiles with circular radio choices and a flat progress track.
- Show estimated total conversion time after measured work becomes available.
- Use a common original-name, resolution, color and quality TXT naming scheme.

## 0.1.1 — local trial

- Adopt the factorio-media-player name.
- Add Chinese and English UI selection and safe TXT export next to the input.
- Move environment detection into the background and technical logs into Details.

## 0.1.0 — local trial

- Integrate resolution and color options, two K3 audio fitting qualities and
  independent CPU/CUDA selection.
- Add local desktop workers, checkpoint resume and import-risk reporting.

These versions have not been published as GitHub releases.
