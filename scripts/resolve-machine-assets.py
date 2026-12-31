#!/usr/bin/env python3
"""Resolve exact recipe-matching GHCR components without requiring a merged pin PR.

Also distributed as scripts/resolve-machine-assets.py in nulix-alpine and installed
beside the hosted runner. Keep those deployment copies identical.
"""
import argparse
import runpy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import subprocess

COMPONENTS = ('linux-kernel', 'u-boot', 'firmware', 'ostree-initramfs')
ROOT = Path(__file__).resolve().parents[1]
MACHINES = tuple(sorted(path.stem for path in (ROOT / 'machines').glob('*.hcl')
                        if path.is_file() and not path.is_symlink()
                        and re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', path.stem)))
MACHINE = MACHINES[0] if MACHINES else ''


def fingerprint(root, machine=None):
    machine = machine or MACHINE
    # Keep compatible with the publisher's input hash, including older foundation
    # revisions that predate the publishing script itself.
    plan = json.loads(subprocess.run(['docker', 'buildx', 'bake', '-f', 'docker-bake.hcl',
        '-f', 'machines/' + machine + '.hcl', '--print', *COMPONENTS], cwd=root,
        check=True, text=True, stdout=subprocess.PIPE, timeout=60).stdout)['target']
    recipes = {name: {key: value for key, value in plan[name].items()
                     if key in ('context', 'dockerfile', 'args', 'contexts', 'platforms')}
               for name in ('nulix-builder', *COMPONENTS)}
    files = {}
    for directory in ('builder', *(f'recipes/{name}' for name in COMPONENTS)):
        for file in sorted((root / directory).rglob('*')):
            if file.is_symlink():
                raise ValueError('Machine recipes must not contain symlinks')
            if file.is_file():
                files[file.relative_to(root).as_posix()] = hashlib.sha256(file.read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps({'recipes': recipes, 'files': files}, sort_keys=True).encode()).hexdigest()


def inspect(image):
    try:
        result = subprocess.run(['docker', 'buildx', 'imagetools', 'inspect', image,
                                 '--format', '{{json .Manifest}}'],
                                capture_output=True, text=True, timeout=40)
        if result.returncode:
            error = result.stderr.lower()
            reason = 'access denied' if any(word in error for word in ('unauthorized', 'denied', 'forbidden')) else 'not published' if any(word in error for word in ('not found', 'manifest unknown', 'name unknown')) else 'registry unavailable'
            return None, reason
        digest = json.loads(result.stdout).get('digest', '')
        if not re.fullmatch(r'sha256:[a-f0-9]{64}', digest):
            raise ValueError('Registry returned an invalid component digest')
        return image.rsplit(':', 1)[0] + '@' + digest, None
    except (subprocess.TimeoutExpired, OSError):
        return None, 'registry unavailable'


def render(components):
    lines = ['# Resolved for this build; references are immutable GHCR digests.',
             'group "default" { targets = ["ostree-rootfs", "ostree-sd-image"] }']
    for target, names in [('ostree-rootfs', (('rootfs-base',) if 'rootfs-base' in components else ()) + ('linux-kernel', 'ostree-initramfs')),
                          ('ostree-sd-image', ('linux-kernel', 'u-boot', 'firmware'))]:
        lines += ['', f'target "{target}" {{', '  contexts = {']
        lines += [f'    {name} = "docker-image://{components[name]}"' for name in names if name in components]
        lines += ['  }', '}']
    return '\n'.join(lines) + '\n'


def prepare(root, repository='nulix/nulix-alpine', probe=inspect, ignore_pins=False, machine=None):
    root = Path(root).resolve()
    machine = machine or MACHINE
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9._-]*', repository):
        raise ValueError('Invalid foundation registry repository')
    if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', machine):
        raise ValueError('Invalid foundation machine profile')
    lock_file = 'machine-assets-' + machine + '.lock.json'
    overlay_file = 'hosted-machine-assets-' + machine + '.hcl'
    tool = root / 'scripts/machine-assets.py'
    pins = [root / lock_file, root / overlay_file]
    if not ignore_pins and any(file.exists() or file.is_symlink() for file in pins):
        if not all(file.is_file() and not file.is_symlink() for file in (*pins, tool)):
            raise ValueError('Incomplete or invalid committed machine asset pins')
        subprocess.run(['python3', str(tool), 'check', '--machine', machine], cwd=root, check=True,
                       stdout=subprocess.PIPE, text=True, timeout=120)
        return {'overlay': overlay_file, 'reused': list(COMPONENTS), 'compiled': [], 'mode': 'committed'}
    if not (root / ('machines/' + machine + '.hcl')).is_file():
        return {'overlay': None, 'reused': [], 'compiled': list(COMPONENTS), 'mode': 'source',
                'reason': 'Foundation does not provide the supported machine profile'}
    hcl_file = root / ('machines/' + machine + '.hcl')
    version_file = root / ('machines/' + machine + '.components.json')
    names = COMPONENTS
    source_inputs = {}
    has_release_metadata = version_file.is_file() or 'KERNEL_VERSION' in hcl_file.read_text()
    if has_release_metadata and tool.is_file():
        publisher = runpy.run_path(str(tool))
        versions = publisher['release_versions'](machine)
        names = publisher['PUBLISHED_COMPONENTS']
        inputs = publisher['fingerprint'](machine=machine)
        source_inputs = {name:publisher['fingerprint'](name, machine=machine) for name in names}
        images = [publisher['release_descriptor'](repository, name, versions[name], source_inputs[name], machine=machine)['tag'] for name in names]
    else:
        inputs = fingerprint(root, machine)
        images = [f'ghcr.io/{repository}/{machine}-{name}:{inputs}' for name in names]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(probe, images))
    # During namespace migration, reuse exact old input pins before considering
    # source compilation. These are not latest/version guesses.
    if source_inputs:
        for index,name in enumerate(names):
            if results[index][0]:
                continue
            if 'release_descriptor' in publisher and versions[name].get('version'):
                old = publisher['release_descriptor'](repository, name, versions[name], source_inputs[name], legacy=True, machine=machine)
                ref, reason = probe(old['tag'])
                if ref:
                    results[index] = (ref, None)
                    continue
            if name not in COMPONENTS:
                continue
            old=f'ghcr.io/{repository}/{machine}-{name}'
            for tag in ('input-'+source_inputs[name],inputs):
                ref,reason=probe(old+':'+tag)
                if ref:
                    results[index]=(ref,None)
                    break
    components = {name: ref for name, (ref, _) in zip(names, results) if ref}
    # Partial availability is useful: only unresolved contexts retain source targets.
    report = {'overlay': '.nulix/machine-assets.hcl', 'inputsSha256': inputs,
              'components': components, 'mode': 'discovered', 'reused': list(components),
              'compiled': [name for name in names if name not in components],
              'fallbacks': {name: reason for name, (_, reason) in zip(names, results) if reason}}
    directory = root / '.nulix'
    if directory.is_symlink() or directory.exists() and not directory.is_dir():
        raise ValueError('.nulix must be a real directory')
    directory.mkdir(mode=0o700, exist_ok=True)
    for name, contents in [('machine-assets.hcl', render(components)),
                           ('resolved-machine-assets.json', json.dumps(report, indent=2) + '\n')]:
        file = directory / name
        if file.is_symlink():
            raise ValueError('Resolved machine asset output must not be a symlink')
        file.write_text(contents)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ignore-pins', action='store_true', help='Discover current inputs instead of using committed locks')
    parser.add_argument('--project', default='.')
    parser.add_argument('--repository', default='nulix/nulix-alpine')
    parser.add_argument('--machine', default=MACHINE)
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(args.project, args.repository, ignore_pins=args.ignore_pins, machine=args.machine)))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, 'Machine asset discovery failed: ' + str(error) + '\n')
