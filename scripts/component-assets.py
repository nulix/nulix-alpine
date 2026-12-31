#!/usr/bin/env python3
"""Apply an API-validated, immutable GHCR composition without compiling hardware."""
import argparse
import json
import os
from pathlib import Path
import re

ROLES = ('base', 'kernel', 'uboot', 'firmware', 'initramfs')
ARTIFACTS = {'base': 'rootfs-base', 'kernel': 'linux-kernel', 'uboot': 'u-boot',
             'firmware': 'firmware', 'initramfs': 'ostree-initramfs'}
LEGACY = {'base': 'alpine-base', 'kernel': 'linux-kernel',
          'uboot': 'u-boot', 'firmware': 'firmware', 'initramfs': 'ostree-initramfs'}


def machine_profiles(root):
    directory = Path(root) / 'machines'
    if not directory.is_dir():
        return ()
    return tuple(sorted(path.stem for path in directory.glob('*.hcl')
                        if path.is_file() and not path.is_symlink()
                        and re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', path.stem)))


def allowed_repositories(namespace, role, machines=()):
    names = {ARTIFACTS[role], LEGACY[role]}
    for machine in machines:
        names.add(machine + '/' + ARTIFACTS[role])
        names.add(machine + '-' + ARTIFACTS[role])
    return ['ghcr.io/' + namespace + '/' + name for name in names]


def prepare(root, configuration):
    root = Path(root).resolve()
    selection = configuration.get('components')
    if not selection:
        return None
    namespace = os.environ.get('NULIX_COMPONENT_GHCR_NAMESPACE', 'nulix/nulix-alpine')
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._/-]*', namespace) or '..' in namespace:
        raise ValueError('Invalid component registry namespace')
    if not isinstance(selection, dict) or selection.get('schemaVersion') != 1 or set(selection) != {'schemaVersion', *ROLES}:
        raise ValueError('Incomplete component composition')
    machines = machine_profiles(root)
    for role in ROLES:
        ref = selection[role]
        if not isinstance(ref, str) or '..' in ref:
            raise ValueError('Component must use an immutable GHCR digest: ' + role)
        allowed = allowed_repositories(namespace, role, machines)
        prefix = r'(?:/[a-z0-9][a-z0-9._-]{0,79}){0,4}@sha256:[a-f0-9]{64}'
        if not any(re.fullmatch(re.escape(base) + prefix, ref) for base in allowed):
            raise ValueError('Component must use the expected machine, role and immutable GHCR digest: ' + role)
    directory = root / '.nulix'
    if directory.is_symlink() or directory.exists() and not directory.is_dir():
        raise ValueError('The composition directory must be a real directory')
    directory.mkdir(mode=0o700, exist_ok=True)
    recipe = root / 'recipes/ostree-rootfs/Dockerfile'
    if recipe.is_symlink() or not recipe.is_file():
        raise ValueError('The rootfs recipe must be a regular file')
    if not re.search(r'^FROM rootfs-base AS rootfs$', recipe.read_text(), re.M):
        raise ValueError('The OS recipe does not expose the native rootfs-base context')
    roles = {'rootfs-base': 'base', 'linux-kernel': 'kernel', 'u-boot': 'uboot',
             'firmware': 'firmware', 'ostree-initramfs': 'initramfs'}
    lines = ['# Immutable GHCR composition selected in Software.',
             'group "default" { targets = ["ostree-rootfs", "ostree-sd-image"] }']
    for target, contexts in [('ostree-rootfs', ['rootfs-base', 'linux-kernel', 'ostree-initramfs']),
                             ('ostree-sd-image', ['linux-kernel', 'u-boot', 'firmware'])]:
        lines += ['', 'target "' + target + '" {', '  contexts = {']
        lines += ['    ' + name + ' = "docker-image://' + selection[roles[name]] + '"' for name in contexts]
        lines += ['  }', '}']
    overlay = directory / 'selected-components.hcl'
    if overlay.is_symlink():
        raise ValueError('The component overlay cannot be a symlink')
    overlay.write_text('\n'.join(lines) + '\n')
    return {'overlay': '.nulix/selected-components.hcl', 'reused': list(roles), 'compiled': [], 'mode': 'selected'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    parser.add_argument('--configuration', required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(args.project, json.loads(Path(args.configuration).read_text()))))
    except (ValueError, OSError) as error:
        parser.exit(1, 'Component composition: ' + str(error) + '\n')
