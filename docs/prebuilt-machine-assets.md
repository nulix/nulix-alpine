# Reusable build components in GHCR

NULIX publishes build inputs separately from the final SD image. Package paths
stay the same across versions; releases and channels are tags within each package.
Hardware packages are scoped per supported machine profile:

- `raspberry-pi-3` — Raspberry Pi 3 Model B
- `raspberry-pi-4` — Raspberry Pi 4 Model B

| Package under `ghcr.io/nulix/nulix-alpine/` | Example version tag |
| --- | --- |
| `rootfs-base/alpine` | `3.25.0` |
| `ostree-initramfs` | `1.0.1` |
| `raspberry-pi-3/linux-kernel` | `6.18.71` |
| `raspberry-pi-3/u-boot` | `2027.01-rc5` |
| `raspberry-pi-3/firmware` | `1.20260915` |
| `raspberry-pi-4/linux-kernel` | `6.18.71` |
| `raspberry-pi-4/u-boot` | `2027.01-rc5` |
| `raspberry-pi-4/firmware` | `1.20260915` |

Rootfs Base is an Alpine userspace image without Raspberry Pi settings. The
initramfs is also independent of the board; both currently target `linux/arm64`.
The package contents and input fingerprints account for architecture. Kernel
packages include matching modules and DTBs; U-Boot and firmware remain specific
to the machine. The hardware artifact packages are build inputs, not runnable
OS images.

Each package has an immutable `input-<publication-hash>` lookup tag and an
immutable version/build tag such as `6.18.71-<hash-prefix>`. Convenient full-version
and release-family aliases, such as `6.18.71` and `6.18`, may move when recipes
change. The `dev` channel uses `-dev` version aliases in the same package, such as
`6.18.71-dev` and `6.18-dev`; its input hash also includes the channel.
Builds always consume `@sha256:...`, never a mutable release alias.

## Combined GitHub Actions workflow

**Build and publish image** (`.github/workflows/build-and-publish.yml`) runs on a
GitHub-hosted ARM64 runner. On relevant pushes to `main`, it:

1. Tests asset locking and validates release metadata against Bake inputs for
   every machine.
2. Signs in to GHCR with `GITHUB_TOKEN` and publishes changed build tooling.
3. Looks up exact component input tags for each machine, reusing publications or
   building missing inputs.
4. Writes per-machine component digest locks and Bake overlays.
5. Builds each machine's rootfs and SD image using those exact digests and the
   published tooling.
6. Validates the XZ streams and uploads `nulix-os.img.xz` for seven days per machine.
7. Uploads digest pins for 30 days and proposes stable pin updates in a review PR.

Publication finishes before image assembly starts. Component source targets are
removed from the assembly graph, so the two stages do not compile them twice.
Component builds use registry caches, and rootfs/image assembly uses GitHub Actions
caches. Unchanged published components are reused without compilation. Rootfs Base
and initramfs are shared across machines; each machine's hardware compilation
uses its own recipe inputs and tags the shared images with its compatibility cohort.

Pull requests run tests and build images without signing in, publishing,
updating pins, or opening PRs. They discover exact publicly readable publications;
missing inputs can build from source. Discovery ignores committed locks for this
validation build so changed recipes are tested rather than rejected as stale pins.
Manual runs outside `main` also build without publishing.

Manual runs on `main` can select `stable` or `dev` and enable `components_only`
to publish inputs without assembling images. The old standalone publication
workflow has been retired. There is one automatic pipeline for component and OS
changes, avoiding competing publication and assembly jobs.

New package paths can return 403 before their first publication. Trusted runs
allow creation of those namespaces by default; manual dispatch can disable it.
Actual unauthorized responses still fail. New GHCR packages may start private:
make them public for anonymous local and pull-request builds, or configure pull
credentials separately on trusted hosts. Credentials are never stored in OS images.

Stable publication opens a digest-pin PR after image builds. If GitHub policy
blocks automatic PR creation, the job provides a compare link and the pins remain
available as an artifact. Image assembly already uses the generated pins from the
same run; it does not wait for the PR to merge. Merge pins to record the reviewed
component composition for later builds. Dev runs upload pins without proposing a
stable pin update.

## Release metadata and local use

Component release metadata lives in the Bake files themselves, alongside the
pinned source revisions. Each machine profile is a Bake file under `machines/`.
Each component target passes its version and upstream branch/tag through Bake `args`:

- `ALPINE_VERSION` — Alpine release family is derived from the version
- `KERNEL_BRANCH` — kernel version is read from the pinned `KERNEL_REV` Makefile
- `UBOOT_BRANCH` — U-Boot version is read from the pinned `UBOOT_REV` Makefile
- `FIRMWARE_BRANCH` — used as the firmware version when pinned to a release tag
- `INITRAMFS_VERSION` — release family is derived from the version

`scripts/machine-assets.py` reads the args from `docker buildx bake --print`.
Kernel and U-Boot versions come from that commit's Makefile, so changing either
source revision requires updating the matching metadata and publishing fresh
components. Firmware `1.20260915` is the upstream release tag and commit
`6f0881cb…`. `DISTRO_VERSION` is the separate NULIX OS version used in the login
banner and OSTree commit metadata. For the initramfs, bump its version when boot
behavior changes.

Pins are stored per machine:

- `machine-assets-raspberry-pi-3.lock.json` and `hosted-machine-assets-raspberry-pi-3.hcl`
- `machine-assets-raspberry-pi-4.lock.json` and `hosted-machine-assets-raspberry-pi-4.hcl`

Inspect versions without building:

```sh
python3 scripts/machine-assets.py versions --machine raspberry-pi-4
```

Publish from a clean, committed checkout on an authenticated ARM64 Docker host:

```sh
python3 scripts/builder-image.py publish --repository nulix/nulix-alpine
python3 scripts/builder-image.py resolve --require --ignore-lock
for machine in raspberry-pi-3 raspberry-pi-4; do
  python3 scripts/machine-assets.py publish --machine "$machine" \
    --repository nulix/nulix-alpine \
    --bake-file .nulix/builder-image.hcl --create-namespaces
done
python3 scripts/machine-assets.py check --machine raspberry-pi-3
python3 scripts/machine-assets.py check --machine raspberry-pi-4

docker buildx bake -f docker-bake.hcl -f machines/raspberry-pi-4.hcl \
  -f hosted-machine-assets-raspberry-pi-4.hcl -f .nulix/builder-image.hcl \
  ostree-rootfs ostree-sd-image
# Add --channel dev for development release tags.
```

Without publishing, discover matching components and build:

```sh
python3 scripts/resolve-machine-assets.py --machine raspberry-pi-4 --ignore-pins
python3 scripts/builder-image.py resolve --ignore-lock
# Add the tooling overlay only if the resolver reports one.
docker buildx bake -f docker-bake.hcl -f machines/raspberry-pi-4.hcl \
  -f .nulix/machine-assets.hcl ostree-rootfs ostree-sd-image
```

Committed locks remain strict by default: `machine-assets.py check --machine <id>`
rejects changed inputs or altered overlays. `--ignore-pins` and `--ignore-lock`
explicitly request current-input discovery rather than consuming a selected
composition.

## Migration and tooling

Former package paths such as `raspberry-pi-3/linux-kernel/6.12`,
`raspberry-pi-3/rootfs-base/3.22` and `raspberry-pi-3-linux-kernel` remain readable.
The publisher probes exact old publication hashes and legacy input fingerprints
before compiling. When matching layers exist, it republishes them with updated OCI
labels in the new package; this does not compile a kernel or rebuild the base.
Changed inputs still require new builds. Existing digest locks keep working while
their recipes remain unchanged. No new publications are written to the retired
paths. Keep old packages until saved compositions and locks referencing them have
been migrated. Legacy `machine-assets.lock.json`/`hosted-machine-assets.hcl` pins
remain readable for older Raspberry Pi 3 foundations.

`build-tools/arm64` contains the Ubuntu compiler and tooling used by component and
image builds. Its fingerprint includes the builder recipe and effective Bake
arguments. Publication writes `builder-image.lock.json`, and resolution generates
`.nulix/builder-image.hcl`. The combined workflow passes that overlay to component
compilation and image assembly, so tooling is not installed again in each stage.

## Device update boundary

The SD-image recipe directly exports `nulix-os.img.xz`. The flashable image includes
bootloader and boot firmware. OSTree updates do not automatically replace U-Boot
or all boot-partition firmware; use a newly flashed image until a supported boot-file
update path is implemented and tested.
