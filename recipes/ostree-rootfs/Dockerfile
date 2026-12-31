# ------------------------
# Base builder
# ------------------------
FROM rootfs-base AS rootfs

ARG MACHINE_NAME
ARG MACHINE_ARCH
ARG MACHINE_VIRT
ARG KERNEL_IMAGE
ARG SERIAL_PORT
ARG SERIAL_BAUD
ARG BOOT_DEV_PART
ARG UBOOT_ENV_SIZE
ARG PACKAGES=""
ARG USER="nulix"
ARG OSTREE_BRANCHNAME="stable/$MACHINE_NAME"
ARG DISTRO_VERSION="unknown"
ARG NULIX_EXTRA_PACKAGES=""
ARG OSTREE_MESSAGE="NULIX OS"
ARG NULIX_PARENT_COMMIT=""

ENV ROOTFS="/rootfs"

# ------------------------
# Bring in artifacts from other stages
# ------------------------
COPY --from=linux-kernel /kernel-artifacts.tar .
COPY --from=linux-kernel /kernel-modules.tar .
COPY --from=linux-kernel /version .
COPY --from=ostree-initramfs /initramfs.img .

# ------------------------
# Prepare rootfs
# ------------------------
RUN mkdir -p $ROOTFS

RUN mkdir -p $ROOTFS/etc/apk && \
    cp /etc/apk/repositories $ROOTFS/etc/apk/repositories && \
    cp -r /etc/apk/keys $ROOTFS/etc/apk/

# install base system directly into rootfs
RUN apk add --no-cache \
    --root $ROOTFS \
    --initdb \
    busybox ostree util-linux python3 openssl ca-certificates \
    $(echo "$PACKAGES,$NULIX_EXTRA_PACKAGES" | tr ',' ' ') \
    $( \
        if [ "$MACHINE_VIRT" = "docker" ]; then \
            echo "docker-engine docker-cli docker-openrc docker-compose"; \
        elif [ "$MACHINE_VIRT" = "lxc" ]; then \
            echo "lxc lxc-openrc"; \
        elif [ "$MACHINE_VIRT" = "podman" ]; then \
            echo "podman podman-openrc"; \
        fi \
    )

# ------------------------
# Install kernel, modules and initramfs
# ------------------------
RUN mkdir -p kernel-modules kernel-artifacts && \
    tar xf kernel-modules.tar -C kernel-modules && \
    tar xf kernel-artifacts.tar -C kernel-artifacts

RUN K_VER=$(ls kernel-modules) && \
    DEST="$ROOTFS/usr/lib/modules/$K_VER" && \
    mkdir -p $ROOTFS/usr/lib/modules && \
    cp -rv kernel-modules/$K_VER $ROOTFS/usr/lib/modules && \
    cp -v kernel-artifacts/$KERNEL_IMAGE $DEST/vmlinuz && \
    cp -v initramfs.img $DEST/initramfs.img

# ------------------------
# openrc setup
# ------------------------
# copy custom initd scripts
COPY openrc/tmpfiles.initd $ROOTFS/etc/init.d/tmpfiles
COPY openrc/resize-rootfs.initd $ROOTFS/etc/init.d/resize-rootfs
COPY openrc/touch-ostree.initd $ROOTFS/etc/init.d/touch-ostree

# nulix-agent: per-device keys are generated on the device at enrollment
COPY --chmod=0755 nulix-agent/nulix-agent.py $ROOTFS/usr/libexec/nulix-agent.py
COPY --chmod=0755 nulix-agent/nulix-agent.openrc $ROOTFS/etc/init.d/nulix-agent
RUN ln -s ../libexec/nulix-agent.py $ROOTFS/usr/sbin/nulix-agent

# make initd scripts executable
RUN chmod +x $ROOTFS/etc/init.d/tmpfiles && \
    chmod +x $ROOTFS/etc/init.d/resize-rootfs && \
    chmod +x $ROOTFS/etc/init.d/touch-ostree

# configure console
RUN cd $ROOTFS/etc/conf.d && \
    cp agetty agetty.$SERIAL_PORT && \
    sed -i "s/^#baud=\"\"/baud=\"$SERIAL_BAUD\"/" agetty.$SERIAL_PORT && \
    sed -i 's/^#agetty_options=""/agetty_options="--issue-file \/etc\/issue"/' agetty.$SERIAL_PORT && \
    cd $ROOTFS/etc/init.d && \
    ln -s agetty agetty.$SERIAL_PORT

# configure networking
RUN mkdir -p $ROOTFS/etc/network && \
    printf "auto lo\niface lo inet loopback\n\n\
auto eth0\niface eth0 inet dhcp\n" \
    > $ROOTFS/etc/network/interfaces

RUN set -eux; \
    \
    # create runlevel dirs
    for level in sysinit boot shutdown default; do \
        mkdir -p "$ROOTFS/etc/runlevels/$level"; \
    done; \
    \
    # sysinit
    ln -sf /etc/init.d/devfs "$ROOTFS/etc/runlevels/sysinit/devfs"; \
    ln -sf /etc/init.d/dmesg "$ROOTFS/etc/runlevels/sysinit/dmesg"; \
    ln -sf /etc/init.d/mdev "$ROOTFS/etc/runlevels/sysinit/mdev"; \
    ln -sf /etc/init.d/tmpfiles "$ROOTFS/etc/runlevels/sysinit/tmpfiles"; \
    ln -sf /etc/init.d/resize-rootfs "$ROOTFS/etc/runlevels/sysinit/resize-rootfs"; \
    \
    # boot
    ln -sf /etc/init.d/hwclock "$ROOTFS/etc/runlevels/boot/hwclock"; \
    ln -sf /etc/init.d/modules "$ROOTFS/etc/runlevels/boot/modules"; \
    ln -sf /etc/init.d/sysctl  "$ROOTFS/etc/runlevels/boot/sysctl"; \
    ln -sf /etc/init.d/hostname "$ROOTFS/etc/runlevels/boot/hostname"; \
    ln -sf /etc/init.d/bootmisc "$ROOTFS/etc/runlevels/boot/bootmisc"; \
    ln -sf /etc/init.d/syslog  "$ROOTFS/etc/runlevels/boot/syslog"; \
    \
    # shutdown
    ln -sf /etc/init.d/mount-ro "$ROOTFS/etc/runlevels/shutdown/mount-ro"; \
    ln -sf /etc/init.d/killprocs "$ROOTFS/etc/runlevels/shutdown/killprocs"; \
    ln -sf /etc/init.d/savecache "$ROOTFS/etc/runlevels/shutdown/savecache"; \
    \
    # default
    ln -sf /etc/init.d/nulix-agent "$ROOTFS/etc/runlevels/default/nulix-agent"; \
    ln -sf /etc/init.d/networking "$ROOTFS/etc/runlevels/default/networking"; \
    ln -sf /etc/init.d/touch-ostree "$ROOTFS/etc/runlevels/default/touch-ostree"; \
    ln -sf /etc/init.d/sshd "$ROOTFS/etc/runlevels/default/sshd"; \
    ln -sf /etc/init.d/agetty.${SERIAL_PORT} "$ROOTFS/etc/runlevels/default/agetty.${SERIAL_PORT}"; \
    ln -sf /etc/init.d/chronyd "$ROOTFS/etc/runlevels/default/chronyd"; \
    \
    # docker
    if [ "$MACHINE_VIRT" = "docker" ]; then \
        mkdir -p $ROOTFS/var/lib/docker && \
        ln -sf /etc/init.d/docker "$ROOTFS/etc/runlevels/default/docker"; \
    fi

# install openrc-init reboot and poweroff scripts
COPY openrc/poweroff.in $ROOTFS/sbin/
COPY openrc/reboot.in $ROOTFS/sbin/
RUN mv $ROOTFS/sbin/poweroff.in $ROOTFS/sbin/poweroff && \
    mv $ROOTFS/sbin/reboot.in $ROOTFS/sbin/reboot && \
    chmod +x $ROOTFS/sbin/poweroff && \
    chmod +x $ROOTFS/sbin/reboot

# ------------------------
# Init
# ------------------------
# OpenRC 0.64.3 opens its shutdown FIFO before sysinit creates /run/openrc.
# Use a wrapper until Alpine ships an OpenRC with upstream commit 6e78509c.
RUN rm -f $ROOTFS/sbin/init
COPY --chmod=0755 openrc/init.in $ROOTFS/sbin/init

# openrc-init does not use /etc/inittab
RUN rm $ROOTFS/etc/inittab

# ------------------------
# Basic system config
# ------------------------
# disable root login
RUN chroot $ROOTFS passwd -l root

# provision regular user
RUN chroot $ROOTFS adduser -D ${USER}
RUN echo "${USER}:nulix" | chroot $ROOTFS chpasswd
RUN echo "${USER} ALL=(ALL) ALL" > $ROOTFS/etc/sudoers.d/nulix && \
    chmod 0440 $ROOTFS/etc/sudoers.d/nulix

# add login console
RUN grep -q "$SERIAL_PORT" $ROOTFS/etc/securetty || echo "$SERIAL_PORT" >> $ROOTFS/etc/securetty

# cleanups
COPY --chmod=0644 files/issue.in $ROOTFS/etc/issue
COPY --chmod=0644 files/setup_env.sh $ROOTFS/etc/profile.d/
COPY --chmod=0644 files/panic.conf $ROOTFS/etc/sysctl.d/99-panic.conf
RUN sed -i "s/x.y.z/$DISTRO_VERSION/" $ROOTFS/etc/issue
RUN sed -i "s/^#RESOLV_CONF=\"\/tmp/RESOLV_CONF=\"\/run/" $ROOTFS/etc/udhcpc/udhcpc.conf
RUN printf "" > $ROOTFS/etc/motd
RUN printf "" > $ROOTFS/etc/fstab

# SSH setup
RUN echo "PermitRootLogin no" > $ROOTFS/etc/ssh/sshd_config.d/sshd.conf && \
    echo "PasswordAuthentication no" >> $ROOTFS/etc/ssh/sshd_config.d/sshd.conf

# platform profile data (never shell code)
COPY nulix-profile/ /tmp/nulix-profile/
RUN if [ -f /tmp/nulix-profile/profile.json ]; then \
        mkdir -p "$ROOTFS/usr/share/nulix" && \
        cp /tmp/nulix-profile/profile.json "$ROOTFS/usr/share/nulix/build-profile.json" && \
        printf "KbdInteractiveAuthentication no\n" >> "$ROOTFS/etc/ssh/sshd_config.d/sshd.conf" && \
        if [ -f /tmp/nulix-profile/authorized_keys ]; then \
            cp /tmp/nulix-profile/authorized_keys "$ROOTFS/usr/share/nulix/authorized_keys" && \
            chmod 644 "$ROOTFS/usr/share/nulix/authorized_keys" && \
            printf "Match User ${USER}\n  AuthorizedKeysFile /usr/share/nulix/authorized_keys\n" >> "$ROOTFS/etc/ssh/sshd_config.d/sshd.conf"; \
        else \
            rm -f "$ROOTFS/etc/runlevels/default/sshd"; \
        fi; \
    fi

# package manifest
RUN mkdir -p /out  && \
    apk --root $ROOTFS info -vv > /out/package.manifest

# ------------------------
# Machine specific files
# ------------------------
COPY machine/fstab.in $ROOTFS/etc/fstab
COPY machine/fw_env.config.in $ROOTFS/etc/fw_env.config
RUN sed -i "s/@@BOOT_DEV@@/${BOOT_DEV_PART}/" $ROOTFS/etc/fstab
RUN sed -i "s/@@ENV_SIZE@@/${UBOOT_ENV_SIZE}/" $ROOTFS/etc/fw_env.config

# ----------------------
# OSTree preparations
# ----------------------
# Build-host tools are separate from packages installed into $ROOTFS.
RUN apk add --no-cache ostree python3

# placeholder for ostree boot files
RUN mkdir $ROOTFS/boot

# replicate usrmerge
RUN mkdir -p $ROOTFS/usr/bin && \
    mv -v $ROOTFS/bin/* $ROOTFS/usr/bin && \
    rm -rf $ROOTFS/bin && \
    ln -s usr/bin $ROOTFS/bin && \
    mkdir -p $ROOTFS/usr/sbin && \
    mv -v $ROOTFS/sbin/* $ROOTFS/usr/sbin && \
    rm -rf $ROOTFS/sbin && \
    ln -s usr/sbin $ROOTFS/sbin && \
    mkdir -p $ROOTFS/usr/lib && \
    cp -va $ROOTFS/lib/* $ROOTFS/usr/lib && \
    rm -rf $ROOTFS/lib && \
    ln -s usr/lib $ROOTFS/lib && \
    \
    if [ -d "$ROOTFS/lib64" ]; then \
        mkdir -p $ROOTFS/usr/lib64 \
        cp -va $ROOTFS/lib64/* $ROOTFS/usr/lib64/ \
        rm -rf $ROOTFS/lib64 \
        ln -s usr/lib64 $ROOTFS/lib64; \
    fi

# preserve var/lib/$MACHINE_VIRT
RUN if [ -d "$ROOTFS/var/lib/$MACHINE_VIRT" ]; then \
        mv $ROOTFS/var/lib/$MACHINE_VIRT var-lib-$MACHINE_VIRT; \
    fi

# preserve var/local
RUN if [ -d "$ROOTFS/var/local" ]; then \
        mv $ROOTFS/var/local var-local; \
    fi

# completely remove var
RUN rm -rf $ROOTFS/var/lib && \
    rm -rf $ROOTFS/var/cache && \
    rm -rf $ROOTFS/var && \
    mkdir $ROOTFS/var

# get back var/local
RUN if [ -d var-local ]; then \
        mv var-local $ROOTFS/var/local; \
    fi

# get back var/lib/$MACHINE_VIRT
RUN if [ -d "var-lib-$MACHINE_VIRT" ]; then \
        mkdir $ROOTFS/var/lib; \
        mv var-lib-$MACHINE_VIRT $ROOTFS/var/lib/$MACHINE_VIRT; \
    fi

# create sysroot directory to which physical sysroot will be mounted
RUN mkdir -p $ROOTFS/sysroot && \
    ln -sf sysroot/ostree $ROOTFS/ostree && \
    mkdir -p $ROOTFS/usr/rootdirs && \
    mv $ROOTFS/etc $ROOTFS/usr/

# set hostname
RUN echo -n "${MACHINE_NAME}" > $ROOTFS/usr/etc/hostname

# make this symlink otherwise '/etc/resolv.conf' will be reported
# as modified when running `ostree admin config-diff` because
# it will eventually be updated in the runtime
RUN ln -sf /run/resolv.conf $ROOTFS/usr/etc/resolv.conf

# preserve OSTREE_BRANCHNAME for future information
RUN mkdir -p $ROOTFS/usr/share/sota && \
    echo -n "${OSTREE_BRANCHNAME}" > $ROOTFS/usr/share/sota/branchname

RUN mkdir -p $ROOTFS/usr/share/nulix && \
    printf "%s\n" "$DISTRO_VERSION" > $ROOTFS/usr/share/nulix/os-version

# ----------------------
# Rootdirs layout
# ----------------------
RUN mkdir -p "$ROOTFS/var/rootdirs" && \
    \
    # move /home
    if [ -d "$ROOTFS/home" ]; then \
        mv "$ROOTFS/home" "$ROOTFS/var/rootdirs/"; \
    fi && \
    ln -sf var/rootdirs/home "$ROOTFS/home" && \
    \
    # standard dirs
    for dir in media mnt opt srv; do \
        rm -rf "$ROOTFS/$dir" && \
        ln -sf "var/rootdirs/$dir" "$ROOTFS/$dir"; \
    done && \
    \
    # root home
    if [ -d "$ROOTFS/root" ]; then \
        mv "$ROOTFS/root" "$ROOTFS/var/roothome"; \
    fi && \
    ln -sf var/roothome "$ROOTFS/root"

# The account home already exists under /var/rootdirs; keep it private.
RUN chmod 750 "$ROOTFS/var/rootdirs/home/nulix"

# ----------------------
# usr/local handling
# ----------------------
RUN rm -rf $ROOTFS/usr/local && \
    ln -sf ../var/usrlocal $ROOTFS/usr/local

# build-time SBOM is part of the immutable OSTree tree
COPY nulix-agent/build-sbom.py /tmp/build-sbom.py
RUN python3 /tmp/build-sbom.py "$ROOTFS" "$(ls $ROOTFS/usr/lib/modules | head -n 1)" && \
    cp "$ROOTFS/usr/share/nulix/sbom.spdx.json" /out/sbom.spdx.json

# ------------------------
# OSTree commit
# ------------------------
RUN rm -rf $ROOTFS/dev $ROOTFS/proc $ROOTFS/sys $ROOTFS/run && \
    mkdir -p $ROOTFS/dev $ROOTFS/proc $ROOTFS/sys $ROOTFS/run

# seed the previous OSTree repository when requested
RUN mkdir -p /out/ostree-repo
COPY nulix-parent/ /out/ostree-repo/
RUN rm -f /out/ostree-repo/.gitkeep && \
    if [ -n "$NULIX_PARENT_COMMIT" ]; then \
        if [ ! -f /out/ostree-repo/config ] || [ ! -d /out/ostree-repo/objects ]; then \
            echo "seeded parent OSTree repository is incomplete" >&2; exit 1; \
        fi; \
        ostree --repo=/out/ostree-repo refs --force --create="$OSTREE_BRANCHNAME" "$NULIX_PARENT_COMMIT"; \
    fi

# init empty repo if needed
RUN if [ -f /out/ostree-repo/config ] && [ -d /out/ostree-repo/objects ] && \
       ostree --repo=/out/ostree-repo refs > /dev/null 2>&1; then \
        echo "reusing existing ostree repo with the following branches:"; \
        ostree --repo=/out/ostree-repo refs; \
    else \
        echo "creating new ostree repo..."; \
        rm -rf /out/ostree-repo && mkdir -p /out/ostree-repo && \
        ostree --repo=/out/ostree-repo init --mode=archive-z2; \
    fi

# commit the result
RUN ostree_commit_hash=$(ostree --repo=/out/ostree-repo commit \
        --tree=dir=$ROOTFS \
        --skip-if-unchanged \
        --branch=$OSTREE_BRANCHNAME \
        --subject="$OSTREE_MESSAGE" \
        --body="Version $DISTRO_VERSION" \
        --add-metadata-string=version="$DISTRO_VERSION" \
        ${EXTRA_OSTREE_COMMIT}) && \
    echo "$ostree_commit_hash" > /out/ostree.commit && \
    ostree --repo=/out/ostree-repo summary -u

# ------------------------
# Final artifacts
# ------------------------
RUN tar czf /out/rootfs.tar.gz -C $ROOTFS . && \
    tar czf /out/ostree-repo.tar.gz -C /out ostree-repo

# ------------------------
# Export stage
# ------------------------
FROM scratch AS export
COPY --from=rootfs /out /
