#!/usr/bin/env python3
"""Publish versioned OCI build inputs and immutable digest locks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def discover_machines(root=ROOT):
    directory = Path(root) / 'machines'
    if not directory.is_dir():
        return ()
    return tuple(sorted(path.stem for path in directory.glob('*.hcl')
                        if path.is_file() and not path.is_symlink()
                        and re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', path.stem)))


MACHINES = discover_machines()
MACHINE = MACHINES[0] if MACHINES else ''
COMPONENTS = ('linux-kernel', 'u-boot', 'firmware', 'ostree-initramfs')
PUBLISHED_COMPONENTS = ('rootfs-base', *COMPONENTS)
RELEASE_VERSION_ARGS = {'rootfs-base': 'ALPINE_VERSION', 'ostree-initramfs': 'INITRAMFS_VERSION'}
RELEASE_BRANCH_ARGS = {'linux-kernel': 'KERNEL_BRANCH', 'u-boot': 'UBOOT_BRANCH', 'firmware': 'FIRMWARE_BRANCH'}


def machine_name(machine=None):
    return machine or MACHINE


def lock_name(machine=None):
    return 'machine-assets-' + machine_name(machine) + '.lock.json'


def overlay_name(machine=None):
    return 'hosted-machine-assets-' + machine_name(machine) + '.hcl'


LOCK = lock_name()
OVERLAY = overlay_name()


def run(args, capture=False):
    return subprocess.run(args, cwd=ROOT, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def bake(machine=None):
    return ['docker', 'buildx', 'bake', '-f', 'docker-bake.hcl', '-f', 'machines/' + machine_name(machine) + '.hcl']


def fingerprint(component=None, machine=None):
    # Preserve the hardware-only fingerprint for adoption of existing publications.
    selected = COMPONENTS if component is None else (component,)
    if any(name not in PUBLISHED_COMPONENTS for name in selected):
        raise ValueError('Unknown machine component')
    plan = json.loads(run(bake(machine) + ['--print', *selected], capture=True))['target']
    uses_builder = component not in ('rootfs-base', 'ostree-initramfs')
    targets = (('nulix-builder',) if uses_builder else ()) + selected
    recipes = {}
    for name in targets:
        target = {key: value for key, value in plan[name].items()
                  if key in ('context', 'dockerfile', 'args', 'contexts', 'platforms')}
        if 'args' in target:
            metadata_args = {RELEASE_VERSION_ARGS.get(name), RELEASE_BRANCH_ARGS.get(name)} - {None, 'ALPINE_VERSION'}
            target['args'] = {key: value for key, value in target['args'].items() if key not in metadata_args}
        recipes[name] = target
    files = {}
    machine = machine_name(machine)
    for directory in (('builder',) if uses_builder else ()) + tuple('recipes/' + name for name in selected):
        for file in sorted((ROOT / directory).rglob('*')):
            if file.is_symlink():
                raise ValueError('Component recipes must not contain symlinks')
            relative = file.relative_to(ROOT)
            # Machine-specific board files do not invalidate another board's components.
            if len(relative.parts) >= 4 and relative.parts[0] == 'recipes' and relative.parts[2] == 'files' and relative.parts[3] in MACHINES and relative.parts[3] != machine:
                continue
            if file.is_file():
                files[relative.as_posix()] = hashlib.sha256(file.read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps({'recipes': recipes, 'files': files}, sort_keys=True).encode()).hexdigest()


def makefile_version(text):
    values = {}
    for line in text.splitlines():
        match = re.match(r'^(VERSION|PATCHLEVEL|SUBLEVEL|EXTRAVERSION)\s*=\s*(.*?)\s*$', line)
        if match:
            values[match.group(1)] = match.group(2)
    if not values.get('VERSION') or not values.get('PATCHLEVEL'):
        raise ValueError('Invalid source Makefile version fields')
    version = values['VERSION'] + '.' + values['PATCHLEVEL']
    if values.get('SUBLEVEL'):
        version += '.' + values['SUBLEVEL']
    return version + values.get('EXTRAVERSION', '')


def source_makefile_version(repository, revision):
    match = re.fullmatch(r'https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?', repository or '')
    if not match or not re.fullmatch(r'[a-f0-9]{40}', revision or ''):
        raise ValueError('Invalid pinned source repository or revision')
    url = 'https://raw.githubusercontent.com/' + match.group(1) + '/' + revision + '/Makefile'
    try:
        with urlopen(url, timeout=30) as response:
            if response.status != 200:
                raise ValueError('Source Makefile request failed')
            text = response.read(131072).decode('utf-8')
    except OSError as error:
        raise ValueError('Could not read source Makefile: ' + type(error).__name__) from None
    return makefile_version(text)


def release_versions(machine=None):
    machine = machine_name(machine)
    plan = json.loads(run(bake(machine) + ['--print', *PUBLISHED_COMPONENTS], capture=True))['target']
    versions = {}
    for component in PUBLISHED_COMPONENTS:
        args = plan.get(component, {}).get('args', {})
        branch = args.get(RELEASE_BRANCH_ARGS.get(component), '')
        if component in RELEASE_BRANCH_ARGS and (not isinstance(branch, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,119}', branch)):
            raise ValueError('Invalid source branch: ' + component)
        revision_arg = {'linux-kernel': 'KERNEL_REV', 'u-boot': 'UBOOT_REV', 'firmware': 'FIRMWARE_REV'}.get(component)
        revision = None
        if revision_arg:
            revision = args.get(revision_arg)
            if not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{40}', revision):
                raise ValueError('Component publication requires a pinned source revision: ' + component)
        if component in ('linux-kernel', 'u-boot'):
            repository = args.get('KERNEL_REPO' if component == 'linux-kernel' else 'UBOOT_REPO')
            version = source_makefile_version(repository, revision)
        elif component == 'firmware':
            version = branch
        else:
            version = args.get(RELEASE_VERSION_ARGS[component], '')
        if not isinstance(version, str) or not re.fullmatch(r'[0-9][a-zA-Z0-9._-]{0,70}', version):
            raise ValueError('Invalid release version: ' + component)
        line = '.'.join(version.split('.')[:2])
        if not re.fullmatch(r'[0-9][a-z0-9._-]{0,40}', line):
            raise ValueError('Invalid release version family: ' + component)
        info = {'version': version, 'line': line}
        if revision_arg:
            info['sourceRevision'] = revision
        versions[component] = info
    if plan['linux-kernel'].get('args', {}).get('MACHINE_ARCH') != 'arm64' or plan['firmware'].get('args', {}).get('MACHINE_NAME') != machine:
        raise ValueError('Component publication requires the reviewed ARM64 Raspberry Pi profile')
    if plan['rootfs-base'].get('args', {}).get('ALPINE_VERSION') != versions['rootfs-base']['version']:
        raise ValueError('Rootfs Base version must match ALPINE_VERSION in Bake')
    return versions


def release_descriptor(repository, component, info, source_hash, channel='stable', legacy=False, machine=None):
    machine = machine_name(machine)
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9._-]*', repository) or channel not in ('stable', 'dev'):
        raise ValueError('Invalid repository or release channel')
    if component not in PUBLISHED_COMPONENTS:
        raise ValueError('Unknown component')
    metadata = {'schemaVersion': 2 if legacy else 3, 'machine': machine, 'component': component,
                'release': info, 'sourceInputsSha256': source_hash, 'channel': channel}
    if not legacy and component in ('rootfs-base', 'ostree-initramfs'):
        metadata.pop('machine')
        metadata['platform'] = 'linux/arm64'
    publication_hash = hashlib.sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest()
    if legacy:
        path = f'{machine}/{component}/{info["line"]}' + ('-dev' if channel == 'dev' else '')
    elif component == 'rootfs-base':
        path = 'rootfs-base/alpine'
    elif component == 'ostree-initramfs':
        path = 'ostree-initramfs'
    else:
        path = f'{machine}/{component}'
    image = f'ghcr.io/{repository}/{path}'
    suffix = '-dev' if channel == 'dev' else ''
    return {'image': image, 'tag': image + ':input-' + publication_hash,
            'versionTag': image + ':' + info['version'] + suffix + '-' + publication_hash[:12],
            'aliases': [image + ':' + version + suffix for version in dict.fromkeys((info['version'], info['line']))],
            'publicationHash': publication_hash}


def published_digest(image, allow_missing_namespace=False):
    result = subprocess.run(['docker', 'buildx', 'imagetools', 'inspect', image,
                             '--format', '{{json .Manifest}}'], cwd=ROOT,
                            capture_output=True, text=True, timeout=40)
    if result.returncode:
        error = result.stderr.lower()
        if allow_missing_namespace and ('403' in error or 'denied' in error) and 'unauthorized' not in error:
            return None
        if any(word in error for word in ('unauthorized', 'denied', 'forbidden')):
            raise ValueError('GHCR access denied; no compilation started for ' + image)
        if any(word in error for word in ('not found', 'manifest unknown', 'name unknown')):
            return None
        raise ValueError('GHCR lookup failed; refusing unnecessary compilation for ' + image)
    digest = json.loads(result.stdout).get('digest', '')
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', digest):
        raise ValueError('GHCR returned an invalid component digest')
    return digest


def overlay(lock, machine=None):
    machine = machine_name(machine)
    components = lock.get('components', {})
    expected = set(PUBLISHED_COMPONENTS if lock.get('schemaVersion') == 2 else COMPONENTS)
    if lock.get('schemaVersion') not in (1, 2) or lock.get('machine') != machine or set(components) != expected:
        raise ValueError('Invalid component digest lock')
    for name, ref in components.items():
        if not isinstance(ref, str) or not re.fullmatch(r'ghcr\.io/[a-z0-9][a-z0-9._/-]+@sha256:[a-f0-9]{64}', ref) or '..' in ref:
            raise ValueError('Component must use a GHCR sha256 digest: ' + name)
    lines = ['# Generated by scripts/machine-assets.py; commit with ' + lock_name(machine) + '.',
             'group "default" {', '  targets = ["ostree-rootfs", "ostree-sd-image"]', '}']
    for target, names in [('ostree-rootfs', (('rootfs-base',) if 'rootfs-base' in components else ()) + ('linux-kernel', 'ostree-initramfs')),
                          ('ostree-sd-image', ('linux-kernel', 'u-boot', 'firmware'))]:
        lines += ['', f'target "{target}" {{', '  contexts = {']
        lines += [f'    {name} = "docker-image://{components[name]}"' for name in names]
        lines += ['  }', '}']
    return '\n'.join(lines) + '\n'


def check(machine=None):
    machine = machine_name(machine)
    lock = json.loads((ROOT / lock_name(machine)).read_text())
    if lock.get('inputsSha256') != fingerprint(machine=machine):
        raise ValueError('Hardware recipes changed. Publish new components before building.')
    if lock.get('schemaVersion') == 2:
        if lock.get('componentVersions') != release_versions(machine) or any(lock.get('componentInputs', {}).get(c) != fingerprint(c, machine) for c in PUBLISHED_COMPONENTS):
            raise ValueError('Component inputs or release versions changed. Publish fresh pins.')
    if (ROOT / overlay_name(machine)).read_text() != overlay(lock, machine):
        raise ValueError('Component overlay does not match the digest lock')
    plan = json.loads(run(bake(machine) + ['-f', overlay_name(machine), '--print'], capture=True))
    forbidden = PUBLISHED_COMPONENTS if lock.get('schemaVersion') == 2 else COMPONENTS
    if set(plan['group']['default']['targets']) != {'ostree-rootfs', 'ostree-sd-image'} or any(name in plan['target'] for name in forbidden):
        raise ValueError('Pinned builds must not compile component source targets')
    print('Verified pinned components for ' + machine)


def add_tag(tag, source, digest, strict=True, create_namespaces=False):
    existing = published_digest(tag, allow_missing_namespace=create_namespaces)
    if existing == digest:
        return
    if existing is not None:
        if strict:
            raise ValueError('Refusing to overwrite an existing immutable component tag: ' + tag)
    run(['docker', 'buildx', 'imagetools', 'create', '--prefer-index=false', '--tag', tag, source])


def pin_file(name):
    return name == 'builder-image.lock.json' or re.fullmatch(
        r'(?:machine-assets(?:-[a-z0-9-]+)?\.lock\.json|hosted-machine-assets(?:-[a-z0-9-]+)?\.hcl)', name) is not None


def publish(repository, channel='stable', create_namespaces=False, bake_files=(), machine=None):
    machine = machine_name(machine)
    if machine not in MACHINES:
        raise ValueError('Unsupported build machine')
    repository = repository.lower()
    revision = run(['git', 'rev-parse', 'HEAD'], capture=True).strip()
    dirty=run(['git','status','--porcelain','--untracked-files=normal'],capture=True)
    if any(line.strip() and not pin_file(line[3:]) for line in dirty.splitlines()):
        raise ValueError('Commit component source and release metadata before publishing so OCI provenance identifies the exact source revision')
    versions = release_versions(machine)
    inputs = fingerprint(machine=machine)
    source_inputs = {c: fingerprint(c, machine) for c in PUBLISHED_COMPONENTS}
    # A common immutable tag identifies the reviewed hardware combination. Rootfs
    # Base has its own independent inputs and never forces hardware recompilation.
    cohort = hashlib.sha256(json.dumps({'inputs': inputs, 'versions': {c: versions[c] for c in COMPONENTS}, 'channel': channel}, sort_keys=True).encode()).hexdigest()
    output = ROOT / 'out' / 'machine-assets';output.mkdir(parents=True, exist_ok=True)
    components = {};reused = [];built = [];repacked = []
    for component in PUBLISHED_COMPONENTS:
        info = versions[component]
        descriptor = release_descriptor(repository, component, info, source_inputs[component], channel, machine=machine)
        image, tag = descriptor['image'], descriptor['tag']
        digest = published_digest(tag, allow_missing_namespace=create_namespaces)
        legacy_image = f'ghcr.io/{repository}/{machine}-{component}'
        legacy_digest = None
        if digest is None:
            # Move exact publications from the former release-family packages.
            for old_channel in (channel, 'dev' if channel == 'stable' else 'stable'):
                old = release_descriptor(repository, component, info, source_inputs[component], old_channel, legacy=True, machine=machine)
                legacy_digest = published_digest(old['tag'], allow_missing_namespace=True)
                if legacy_digest:
                    legacy_image = old['image']
                    break
        if digest is None and legacy_digest is None and component in COMPONENTS:
            legacy_digest = published_digest(legacy_image + ':input-' + source_inputs[component], allow_missing_namespace=True)
            if legacy_digest is None:
                legacy_digest = published_digest(legacy_image + ':' + inputs, allow_missing_namespace=True)
        if digest is None and legacy_digest is None:
            # Promote exact inputs between stable/dev families without compiling.
            # An absent optional peer namespace is not an error for the target.
            peer = release_descriptor(repository, component, info, source_inputs[component], 'dev' if channel == 'stable' else 'stable', machine=machine)
            legacy_digest = published_digest(peer['tag'], allow_missing_namespace=True)
            if legacy_digest:
                legacy_image = peer['image']
        labels = {'org.opencontainers.image.source': 'https://github.com/' + repository,
                  'org.opencontainers.image.revision': revision, 'org.opencontainers.image.version': info['version'],
                  'io.nulix.machine': machine, 'io.nulix.component': component,
                  'io.nulix.release.line': info['line'], 'io.nulix.channel': channel,
                  'io.nulix.inputs.sha256': source_inputs[component]}
        if component in ('rootfs-base', 'ostree-initramfs'):
            labels.pop('io.nulix.machine')
            labels['org.opencontainers.image.architecture'] = 'arm64'
        if component == 'rootfs-base':
            labels['io.nulix.alpine.version'] = info['version']
        if info.get('sourceRevision'):
            labels['io.nulix.upstream.revision'] = info['sourceRevision']
        metadata = output / (component + '.json')
        if digest:
            reused.append(component)
        elif legacy_digest:
            # Reuse the exact old layers. Only the OCI config/labels are repackaged;
            # no kernel/firmware/bootloader compiler or source target is executed.
            with tempfile.TemporaryDirectory(prefix='nulix-component-') as directory:
                dockerfile = Path(directory) / 'Dockerfile'
                dockerfile.write_text('FROM ' + legacy_image + '@' + legacy_digest + '\n' +
                                      '\n'.join('LABEL ' + key + '=' + json.dumps(value) for key, value in labels.items()) + '\n')
                run(['docker', 'buildx', 'build', '--platform', 'linux/arm64', '--provenance=false', '--tag', tag,
                     '--push', '--metadata-file', str(metadata), directory])
            digest = json.loads(metadata.read_text())['containerimage.digest']
            repacked.append(component)
        else:
            args = bake(machine) + [arg for file in bake_files for arg in ('-f', file)] + [component, '--set', component + '.output=type=image,push=true', '--set', component + '.tags=' + tag]
            for key, value in labels.items():
                args += ['--set', component + '.labels.' + key + '=' + value]
            args += ['--set', component + '.cache-from=type=registry,ref=' + image + ':buildcache',
                     '--set', component + '.cache-to=type=registry,ref=' + image + ':buildcache,mode=max',
                     '--provenance=false', '--metadata-file', str(metadata)]
            run(args)
            digest = json.loads(metadata.read_text())[component]['containerimage.digest']
            built.append(component)
        if not re.fullmatch(r'sha256:[a-f0-9]{64}', digest):
            raise ValueError('BuildKit returned an invalid component digest')
        components[component] = image + '@' + digest
        add_tag(descriptor['versionTag'], components[component], digest, create_namespaces=create_namespaces)
        for alias in descriptor['aliases']:
            add_tag(alias, components[component], digest, strict=False, create_namespaces=create_namespaces)
        if component in COMPONENTS:
            add_tag(image + ':' + cohort, components[component], digest, create_namespaces=create_namespaces)
    lock_file, overlay_file = lock_name(machine), overlay_name(machine)
    previous = json.loads((ROOT / lock_file).read_text()) if (ROOT / lock_file).is_file() else {}
    if previous.get('inputsSha256') == inputs and previous.get('components') == components:
        revision = previous.get('sourceCommit', revision)
    lock = {'schemaVersion': 2, 'machine': machine, 'sourceCommit': revision, 'inputsSha256': inputs,
            'componentInputs': source_inputs, 'componentVersions': versions, 'components': components}
    backups={name:(ROOT/name).read_bytes() if (ROOT/name).exists() else None for name in (lock_file,overlay_file)}
    try:
        (ROOT / lock_file).write_text(json.dumps(lock, indent=2) + '\n')
        (ROOT / overlay_file).write_text(overlay(lock, machine))
        check(machine)
    except Exception:
        for name,contents in backups.items():
            if contents is None:(ROOT/name).unlink(missing_ok=True)
            else:(ROOT/name).write_bytes(contents)
        raise
    summary = '\n'.join(label + ': ' + (', '.join(items) or 'none') for label, items in [('Reused', reused), ('Repackaged (no compilation)', repacked), ('Built', built)])
    print(summary)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as stream:
            stream.write('\n### Versioned component publication (' + machine + ')\n\n' + summary.replace('\n', '  \n') + '\n\n' + '\n'.join('- `' + ref + '`' for ref in components.values()) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('publish', 'check', 'versions'))
    parser.add_argument('--machine', choices=MACHINES, default=MACHINE)
    parser.add_argument('--repository', default='nulix/nulix-alpine')
    parser.add_argument('--channel', choices=('stable', 'dev'), default='stable')
    parser.add_argument('--bake-file', action='append', default=[], help='Additional Bake overlay used for component builds')
    parser.add_argument('--create-namespaces', action='store_true', help='Explicit first-publication bootstrap for GHCR namespaces that return 403 before creation')
    args = parser.parse_args()
    try:
        if args.command == 'publish': publish(args.repository, args.channel, args.create_namespaces, args.bake_file, args.machine)
        elif args.command == 'check': check(args.machine)
        else: print(json.dumps(release_versions(args.machine), indent=2))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, 'Component publication: ' + str(error) + '\n')
