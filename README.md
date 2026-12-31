<p align="center">
  <img src="docs/logo.png" width="420" alt="NULIX Alpine OSTree"/>
</p>

<h1 align="center">NULIX</h1>

<p align="center">
  <strong>Alpine Linux + OSTree</strong><br/>
  Minimal, immutable, and reproducible Linux for embedded and edge systems
</p>

<p align="center">
  <img src="https://img.shields.io/github/actions/workflow/status/nulix/nulix-alpine/build-and-publish.yml?branch=main" />
  <img src="https://img.shields.io/github/license/nulix/nulix-alpine" />
  <img src="https://img.shields.io/github/last-commit/nulix/nulix-alpine" />
  <img src="https://img.shields.io/github/repo-size/nulix/nulix-alpine" />
</p>

---

## 🚀 What is NULIX?

**NULIX** is a lightweight, immutable Linux distribution built on top of Alpine Linux and powered by OSTree.

It is designed for:

- 🧩 Embedded systems (e.g. Raspberry Pi)
- 🌐 Edge computing
- 🔒 Secure and reproducible deployments
- 🔄 Atomic updates and rollbacks

---

## ⚙️ Build

```bash
docker bake -f docker-bake.hcl -f machines/raspberry-pi-3.hcl
# or for Raspberry Pi 4:
docker bake -f docker-bake.hcl -f machines/raspberry-pi-4.hcl
```

> [!NOTE]
> Replace `raspberry-pi-3` with `raspberry-pi-4` in the machine file and output
> paths when building for a Raspberry Pi 4.

---

## 🤖 Flash the image

```bash
xzcat out/raspberry-pi-3/ostree-sd-image/nulix-os.img.xz | sudo dd of=/dev/rdisk<N> bs=4M conv=fsync status=progress
```

> [!NOTE]
> Replace the `/dev/rdisk<N>` with the actual device.

---

## 🧠 Core Concepts

### 🏔️ Alpine Linux

- Minimal footprint
- Fast boot times
- musl-based, security-focused
- Simple package management via `apk`

### 🌳 OSTree

- Git-like versioned filesystem
- Atomic system upgrades
- Rollback support
- Content-addressed storage

---

## ⚙️ How it works

NULIX builds a complete system image using:

- Custom Linux kernel
- U-Boot bootloader
- Alpine root filesystem
- OSTree-managed deployment

The system is assembled via reproducible Docker-based builds and exported as:

- 📦 Root filesystem archive
- 💾 OSTree repository
- 💿 Bootable disk image

---

## 🔄 Atomic Updates

NULIX uses OSTree to deliver:

- Safe system upgrades
- Instant rollback on failure
- Read-only base system
- Persistent user data separation

---

## 🏗️ Build Pipeline

The build process is fully automated using:

- Docker Buildx + Bake
- Cross-compilation for ARM targets
- Layered artifact generation
- CI/CD integration via GitHub Actions

---

## 🎯 Target Platforms

- Raspberry Pi 3 / 4
- ARM64 embedded devices
- Virtualized environments (Docker / LXC / Podman)

---

## 📦 Features

- Immutable root filesystem
- Minimal Alpine-based system
- Integrated container runtime support
- Custom init system configuration (OpenRC)
- Network + SSH preconfigured
- Modular build pipeline

---

## 🧪 Status

🚧 Active development — APIs and structure may change.

---

## 📜 License

See [LICENSE](LICENSE)

---

## Versioned OCI components

Rootfs Base and initramfs are shared ARM64 packages; kernel, bootloader and
firmware use machine-specific packages such as
`ghcr.io/nulix/nulix-alpine/raspberry-pi-3/linux-kernel` and
`ghcr.io/nulix/nulix-alpine/raspberry-pi-4/linux-kernel`. Versions are tags, and
builds consume immutable digests. The **Build and publish image** workflow
publishes changed components before assembling each machine's SD image.
See [component publication and consumption](docs/prebuilt-machine-assets.md) for
release metadata, stable/dev namespaces, reuse rules and GitHub Actions setup.
