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
    FIRMWARE_REV = "c3948a1826c8fd56c5068f5554954a99007b7359"
  }
}

target "u-boot" {
  args = {
    MACHINE_NAME = "${MACHINE_NAME}"
    UBOOT_REPO = "https://github.com/u-boot/u-boot.git"
    UBOOT_REV = "496cb67596cf83a0c75a9ccf138c6fb4069c730f"
    UBOOT_DEFCONFIG = "rpi_3_b_plus_defconfig"
    UBOOT_ENV_SIZE = "${UBOOT_ENV_SIZE}"
  }
}

target "linux-kernel" {
  args = {
    MACHINE_ARCH = "${MACHINE_ARCH}"
    KERNEL_REPO = "https://github.com/raspberrypi/linux.git"
    KERNEL_REV = "7b0090ac2e6ef164e94320a1a8e1617f542510f7"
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
