# Alloy updater

Build with `-DWITH_ALLOY_UPDATER=ON` to include the helper beside Blender.
Set `ALLOY_UPDATE_VERSION` to the full release version and
`ALLOY_UPDATE_REPOSITORY` to the GitHub release repository. A build without a
trusted key can check for updates and open the release page, but cannot install
anything. Automatic checks are off by default and respect Blender's online
access setting. Enable them in **Help > Automatic Update Checks** to check at
startup and at most once every six hours. A manual check always reports its
result.

## Release artifacts

For self-updating bundles also build with `-DALLOY_UPDATE_PORTABLE=ON` and set
`ALLOY_UPDATE_PUBLIC_KEY` to the lowercase hex encoding of the 32-byte Ed25519
public key. Do not set the portable flag for a package-manager install or an
installer. Users on such installs should use their package manager or the
release page. Linux in-place updates require a user-owned install and a kernel
with pidfd support (Linux 5.3 or newer); Windows in-place updates require a
portable directory in the user's profile outside package-managed locations.

Upload an x86-64 `.tar.xz` or `.tar.gz` for Linux, or a `.zip` for Windows.
Use the executable, helper, libraries, version directory and marker from the
same installed build. The archive must be flat or inside a single directory
named after the archive without its extension. AppImages, standalone binaries
and Windows installers are shown as manual downloads, not executed by the
updater.

After packaging, invoke `alloy-updater manifest-entry TAG MIN_VERSION ARCHIVE`
using the helper for the archive's target. This produces the unsigned entry,
including its SHA-256. Pass that JSON file to
`alloy-updater manifest-message ENTRY.json` to obtain the exact signing bytes:
the ASCII prefix `alloy-update-manifest-v1` and LF, followed by compact UTF-8
JSON in this field order (no final LF):

`schema`, `repository`, `tag`, `version`, `channel`, `target_triple`,
`archive_url`, `sha256`, `min_compatible_version`.

Sign the bytes with the Ed25519 private key held in release automation. Upload
`alloy-update-<target_triple>.json` on the same release as the archive. Its
contents are `{"entry": <unsigned entry object>, "ed25519_sig": "<128 lowercase hex digits>"}`.
The tag is `v` followed by a semantic version (the `v` is optional). Stable
builds do not select prereleases. The signed URL must be the archive's exact
`https://github.com/<owner>/<repo>/releases/download/<tag>/<name>` URL.

No signing key or signed release is supplied by the source tree. Release
automation must supply the public key at build time and sign and upload each
finished artifact's manifest.

## Applying and recovering

The helper downloads, verifies and unpacks before Blender asks to restart.
Save the open project first. The detached helper waits for that Blender
process to exit, journals same-filesystem renames of the managed payload,
and relaunches the saved project with automatic script execution disabled.
It leaves portable configuration, licenses,
and known local providers in place. The backup remains until the new app
acknowledges startup. If startup fails, the helper restores the previous
release and reports the error on relaunch.

If the update helper itself is interrupted during a swap, leave
`.alloy-update` intact, close all instances of this installation, and invoke
`.alloy-update/recovery/alloy-updater recover INSTALL_ROOT` (append `.exe` to
the helper name on Windows). This reverses an incomplete transaction or
cleans up a committed one. If recovery reports a conflict, keep the backup
and resolve the conflict before retrying.
