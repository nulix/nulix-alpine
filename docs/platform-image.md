# Platform image workflow

`.github/workflows/build-image.yml` is separate from component publishing and is
triggered by the NULIX platform. It supports `build-os` and `provision-image` with
only a validated request UUID and operation as inputs.

The recipe, component composition, Docker Bake targets, native SD-image assembly,
and build scripts live in this repository. The platform owns authentication,
queues, leases, artifact verification, signed storage access, logs, and the
checksummed protocol executor bundle it serves to this workflow. See the
[OS image build architecture](https://github.com/nulix/platform/blob/main/docs/os-build-architecture.md).

The workflow checks out this repository's small `scripts/platform-image.py`
adapter, obtains a short-lived GitHub OIDC token, and downloads a verified
executor bundle from the platform. That executor consumes the pinned
`nulix-alpine` recipe and OCI composition, verifies the image/OSTree artifacts,
and uploads them directly to platform storage. It does not publish components.

Both operations use your self-hosted Linux x86-64 runner, selected by the
`self-hosted`, `Linux`, `X64`, and `nulix-image` labels. OS assembly enables ARM64 binfmt/QEMU
before creating the Buildx builder and checks that ARM64 containers execute.
Disk-image assembly uses a native x86-64 tooling target built from the pinned
recipe's existing builder Dockerfile. Its Buildx state is retained across runs,
so tooling installation is cached. This avoids running an ARM64 libguestfs
appliance through nested emulation. Rootfs customization still executes ARM64
programs under binfmt/QEMU.
Provisioning uses native mtools and XZ and skips QEMU and Buildx setup.

The runner needs Docker/Buildx, Python 3, Git, and passwordless sudo for installing
OSTree, mtools, and XZ. QEMU setup also requires Docker privileged-container
support for registering binfmt interpreters.

The platform requires an Actions-write credential for workflow dispatch. The
workflow requires only `contents: read` and `id-token: write`; do not configure
a permanent NULIX runner token, storage credentials, or enrollment credentials
as GitHub secrets. The optional repository variable `NULIX_IMAGE_PLATFORM_URL`
defaults to `https://platform.nulix.io` and must match the platform OIDC audience
configuration.

Merge this workflow and adapter to main before enabling the platform's
`NULIX_IMAGE_BACKEND=github-actions` setting. The platform migration and full
activation instructions are in `platform/docs/github-image-builds.md`.

Run adapter tests with:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'platform_image_test.py'
```
