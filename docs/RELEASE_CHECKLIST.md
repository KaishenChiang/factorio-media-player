# Release checklist

## Repository content

- [x] Project name and stable Python import package recorded
- [x] MIT license selected for original project code
- [x] Contribution, conduct and security-reporting files prepared
- [x] Issue forms and pull-request checklist prepared
- [x] Synthetic example generator provided without copyrighted media
- [x] Runtime example contains no machine-specific paths
- [x] Product-only source selection and privacy/content audit tools prepared
- [ ] Approved README and project presentation integrated by the separate editorial task
- [ ] Repository owner, description, topics and final release version confirmed

## Validation

- [ ] Re-run base tests in the final staged tree
- [ ] Re-run optional CUDA numerical checks on the intended supported runtime
- [ ] Exercise GUI at default size and a smaller size in both languages
- [ ] Check synthetic video, audio, stop/resume and safe TXT naming
- [ ] Check package metadata, wheel import, profile resources and entry points
- [ ] Exercise the clean desktop artifact on a computer without development paths
- [ ] Document tested game version, DLC and performance limitations
- [ ] Record manual listening/visual checks separately from headless signal checks
- [ ] Run configured CI after the repository is created

Some checks may already have local evidence. Re-run them for the actual release
candidate. Do not mark an online CI or clean-machine check complete based only
on a local development test.

## Rights and dependencies

- [ ] Confirm that the source archive contains only redistributable project material
- [ ] Recollect notices from the exact binary build environment
- [ ] Include Python, Tcl/Tk and bundled native-library notices
- [ ] Review source availability, relinking and other native-library obligations
- [ ] Verify the model checkpoint's terms independently of separator code
- [ ] Keep game samples, models, songs, recordings and media-encoded ROMs out of public artifacts
- [ ] Review optional CUDA and NVIDIA redistribution terms before bundling any runtime
- [ ] Confirm that FFmpeg is external or separately distributed with appropriate obligations

## 单一 Windows 用户包

- [ ] Build the Windows onedir ZIP with `scripts/build_local.py --ffmpeg <reviewed-ffmpeg.exe>`
- [ ] Verify the package includes `tools/ffmpeg/ffmpeg.exe` and `notices/FFMPEG_BUNDLED.txt`
- [ ] Ensure the FFmpeg notice contains no developer username or absolute local path
- [ ] Verify the package runs without Python or project dependencies installed separately
- [ ] Verify Factorio 2.1.25 + Space Age data discovery on the target clean machine
- [ ] Keep Factorio game data and audio samples outside the package

## Artifacts

- [ ] Prepare a fresh source tree with the approved README
- [ ] Inspect source ZIP, wheel, sdist and desktop directory separately
- [ ] Exclude private runtime settings, usernames, logs and caches
- [ ] Include a dependency inventory and checksums
- [ ] Preserve the exact release-candidate build manifest
- [ ] Sign binaries if a suitable signing process is available, or disclose that they are unsigned
- [ ] Prepare release notes that distinguish features, measurements, estimates and unknowns

## Publication

- [ ] Obtain explicit approval to create or publish the GitHub repository/release
- [ ] Enable the intended issue and private security-reporting features
- [ ] Upload only reviewed source and artifacts
- [ ] Verify download contents, checksums and instructions from the published location

This is a reusable preparation checklist, not a live release-status page. Its
checkboxes describe evidence to gather for a candidate and may remain open after
a publication. Check the GitHub Releases page for published artifacts. Local
preparation scripts do not push or create releases.
