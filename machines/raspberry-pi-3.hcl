variable "MACHINE_NAME" {
  default = "raspberry-pi-3"
}

variable "MACHINE_ARCH" {
  default = "arm64"
}

variable "KERNEL_IMAGE" {
  default = "Image"
}

variable "UBOOT_ENV_SIZE" {
  default = "0x4000"
}

target "firmware" {
  args = {
    MACHINE_NAME = "${MACHINE_NAME}"
    FIRMWARE_REPO = "https://github.com/raspberrypi/firmware.git"
    FIRMWARE_REV = "6f0881cba8bea8ec24956a5718714730e9936ec5"
    FIRMWARE_BRANCH = "1.20260915"
  }
}

target "u-boot" {
  args = {
    MACHINE_NAME = "${MACHINE_NAME}"
    UBOOT_REPO = "https://github.com/u-boot/u-boot.git"
    UBOOT_REV = "904d52b8cc8ae5e7983fc2a328a1fde200702c93"
    UBOOT_BRANCH = "v2027.01-rc5"
    UBOOT_DEFCONFIG = "rpi_3_b_plus_defconfig"
    UBOOT_ENV_SIZE = "${UBOOT_ENV_SIZE}"
  }
}

target "linux-kernel" {
  args = {
    MACHINE_ARCH = "${MACHINE_ARCH}"
    KERNEL_REPO = "https://github.com/raspberrypi/linux.git"
    KERNEL_REV = "664804e82bca22c2e318d8b626e5d2b235e73466"
    KERNEL_BRANCH = "rpi-6.18.y"
    KERNEL_DEFCONFIG = "bcm2711_defconfig"
    KERNEL_IMAGE = "${KERNEL_IMAGE}"
  }
}

target "ostree-rootfs" {
  args = {
    KERNEL_IMAGE = "${KERNEL_IMAGE}"
    SERIAL_PORT = "ttyS0"
    SERIAL_BAUD = "115200"
    BOOT_DEV_PART = "mmcblk0p1"
    UBOOT_ENV_SIZE = "${UBOOT_ENV_SIZE}"
  }
}
