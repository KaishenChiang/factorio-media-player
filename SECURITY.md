# Security reporting

This pre-release local converter has no hosted media-processing service.
Reports should identify the affected version, operating system, input type and
minimal reproduction. Use a synthetic or redistributable input whenever possible.

Do not post credentials, private paths, copyrighted media or unredacted local
logs in public issues. If a report may expose confidential information, use
GitHub private vulnerability reporting after the maintainers enable it for the
published repository. If that channel is unavailable, open a public issue
requesting a private reporting channel without including exploit data or secrets.

The maintainers have not published a supported-version security policy or
response-time commitment yet. No external audit or security certification is claimed.

## Local data handling

- Media conversion and fitting run locally. The application does not upload
  inputs or diagnostic logs.
- Optional separation libraries can download model weights. GPU and model
  dependencies are separate from the base runtime.
- Runtime configuration can select local interpreters and executables. Treat
  configuration files as executable trust decisions and do not load untrusted ones.
- Reports and checkpoints can contain input paths and media-derived data.
  Review them before sharing or publishing.
- Keep Python, FFmpeg, game files and optional compute dependencies updated
  through trusted distribution channels.
