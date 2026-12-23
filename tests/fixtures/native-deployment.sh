#!/bin/sh
set -eu
apk add --no-cache ostree python3 >/dev/null
mkdir -p /tmp/root/usr/lib/modules/test /tmp/root/usr/etc /tmp/root/usr/libexec
cp /agent.py /tmp/root/usr/libexec/nulix-agent.py
printf 'ID=nulix\nNAME=NULIX\nPRETTY_NAME=NULIX\n' > /tmp/root/usr/etc/os-release
printf 'test kernel' > /tmp/root/usr/lib/modules/test/vmlinuz
printf 'test initramfs' > /tmp/root/usr/lib/modules/test/initramfs.img
ostree --repo=/tmp/source init --mode=archive-z2
commit=$(ostree --repo=/tmp/source commit --branch=stable --tree=dir=/tmp/root --subject='Test update')
mkdir -p /tmp/bundle/ostree-repo
cp -a /tmp/source/. /tmp/bundle/ostree-repo/
tar czf /tmp/repository.tar.gz -C /tmp/bundle ostree-repo
ostree --repo=/tmp/sanitized init --mode=archive-z2
python3 - <<'PY'
import importlib.util
from pathlib import Path
spec=importlib.util.spec_from_file_location('agent','/agent.py')
agent=importlib.util.module_from_spec(spec);spec.loader.exec_module(agent)
agent.extract_repository('/tmp/repository.tar.gz',Path('/tmp/sanitized'),10*1024**2)
PY
ostree --repo=/tmp/sanitized refs --create=nulix-update "$commit"
ostree --repo=/tmp/sanitized fsck --quiet
COMMIT="$commit" python3 - <<'PYCODE'
import importlib.util,os
spec=importlib.util.spec_from_file_location('agent','/agent.py')
agent=importlib.util.module_from_spec(spec);spec.loader.exec_module(agent)
agent.ensure_update_agent('/tmp/sanitized',os.environ['COMMIT'])
PYCODE
mkdir -p /tmp/sysroot
ostree admin --sysroot=/tmp/sysroot init-fs --modern /tmp/sysroot
ostree admin --sysroot=/tmp/sysroot os-init nulix
mkdir -p /tmp/sysroot/boot/loader.0
ln -s loader.0 /tmp/sysroot/boot/loader
touch /tmp/sysroot/boot/loader/uEnv.txt
ostree --repo=/tmp/sysroot/ostree/repo pull-local --untrusted /tmp/sanitized "$commit"
ostree admin --sysroot=/tmp/sysroot deploy --os=nulix --retain-rollback "$commit"
ostree admin --sysroot=/tmp/sysroot status
printf '\nNative OSTree extraction, fsck, untrusted import and U-Boot staging passed.\n'
