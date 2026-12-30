# Windows Caddy runtime cache

The Windows launcher stores the official Caddy executable here as:

`tools/caddy/caddy.exe`

The executable is downloaded automatically by `setup_windows.ps1` and on demand by `start_caddy.ps1` for the detected Windows architecture. It is intentionally ignored by Git so the repository does not carry a large platform-specific binary in its history.

- Upstream project: https://github.com/caddyserver/caddy
- Version pinned by the installer: v2.11.9
- License: Apache-2.0; see `third_party_licenses/CADDY-LICENSE.txt`
- Download source: official Caddy GitHub release assets
- The installer verifies the archive SHA-512 before extraction. The x64 archive is also checked against a SHA-256 hash.

The installer supports Windows x64 and ARM64. Update the version, official release URLs, and architecture hashes together when upgrading Caddy.
