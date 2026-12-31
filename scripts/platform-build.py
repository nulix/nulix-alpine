#!/usr/bin/env python3
"""Prepare a platform OS build from the pinned, native NULIX recipe.

The platform supplies only validated data. This script stages profile and
parent inputs into the recipe context, chooses the reviewed asset/tooling/SD
overlays, and returns the exact Bake command for the caller to execute.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

MACHINE_PATTERN = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
MIN_VERSION = re.compile(r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$')
SHA = re.compile(r'^[a-f0-9]{64}$')
PACKAGE = re.compile(r'^[a-z0-9][a-z0-9+_.-]{0,79}$')
MAX_PACKAGES = 64
COMPONENTS = ('linux-kernel', 'u-boot', 'firmware', 'ostree-initramfs')
REQUIRED_RECIPE = (
    'ARG NULIX_EXTRA_PACKAGES=',
    'ARG OSTREE_MESSAGE=',
    'ARG NULIX_PARENT_COMMIT=',
    'COPY nulix-profile/',
    'COPY nulix-parent/',
    '$(echo "$PACKAGES,$NULIX_EXTRA_PACKAGES" | tr',
    '--subject="$OSTREE_MESSAGE"',
    '/usr/share/nulix/os-version',
)


class BuildError(Exception):
    pass


def regular(directory, name):
    path = Path(directory) / name
    if path.is_symlink() or not path.is_file():
        raise BuildError('Unsupported foundation recipe: ' + name + ' is unavailable')
    return path


def run(args, cwd, timeout):
    try:
        result = subprocess.run(args, cwd=cwd, text=True, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BuildError('Foundation build preparation failed: ' + type(error).__name__) from None
    if result.returncode:
        lines = [line.strip() for line in (result.stderr or result.stdout).splitlines() if line.strip()]
        raise BuildError(lines[-1][:300] if lines else 'Foundation build preparation failed')
    return result.stdout


def configuration(value):
    if value is None or value == {}:
        return {'schemaVersion': 1, 'sdCardGb': 8, 'ssh': {'enabled': False, 'publicKey': ''},
                'packages': [], 'appStack': None}
    if not isinstance(value, dict):
        raise BuildError('Invalid build configuration')
    if value.get('schemaVersion') not in (None, 1):
        raise BuildError('Unsupported build configuration version')
    packages = value.get('packages', [])
    if not isinstance(packages, list) or len(packages) > MAX_PACKAGES or any(not isinstance(item, str) or not PACKAGE.fullmatch(item) for item in packages):
        raise BuildError('Invalid build packages')
    if value.get('sdCardGb') not in (4, 8, 16, 32, 64):
        raise BuildError('Invalid SD card capacity')
    ssh = value.get('ssh') or {}
    if not isinstance(ssh, dict) or not isinstance(ssh.get('enabled'), bool):
        raise BuildError('Invalid SSH configuration')
    key = ssh.get('publicKey', '')
    if ssh.get('enabled'):
        if not isinstance(key, str) or len(key) > 4096 or any(ord(ch) < 32 for ch in key) or not key.startswith(('ssh-ed25519 ', 'ssh-rsa ')):
            raise BuildError('Invalid SSH public key')
    if 'components' in value and value['components'] is not None and not isinstance(value['components'], dict):
        raise BuildError('Invalid component selection')
    return value


def machine_profiles(project):
    directory = Path(project) / 'machines'
    if not directory.is_dir():
        return set()
    return {path.stem for path in directory.glob('*.hcl')
            if path.is_file() and not path.is_symlink() and MACHINE_PATTERN.fullmatch(path.stem)}


def validate_job(job, machines=None):
    if not isinstance(job, dict) or job.get('schemaVersion') != 1:
        raise BuildError('Invalid build job')
    machine = job.get('machine')
    if not isinstance(machine, str) or not MACHINE_PATTERN.fullmatch(machine) or machines is not None and machine not in machines:
        raise BuildError('Unsupported build machine')
    version, message = job.get('version'), job.get('message')
    if not isinstance(version, str) or not MIN_VERSION.fullmatch(version):
        raise BuildError('Invalid build version')
    if not isinstance(message, str) or len(message) > 300 or any(ord(ch) < 32 or ord(ch) == 127 for ch in message):
        raise BuildError('Invalid build message')
    config = configuration(job.get('configuration'))
    parent = job.get('parentCommit')
    if parent is not None and (not isinstance(parent, str) or not SHA.fullmatch(parent)):
        raise BuildError('Invalid parent commit')
    agent = job.get('fleetEnrollmentAgent', 0)
    if agent not in (0, 1, False, True):
        raise BuildError('Invalid fleet enrollment requirement')
    return machine, version, message, config, parent, bool(agent)


def replace_private(directory):
    directory = Path(directory)
    if directory.is_symlink():
        raise BuildError('Recipe input directory cannot be a symlink')
    if directory.exists():
        if not directory.is_dir():
            raise BuildError('Recipe input directory must be a directory')
        shutil.rmtree(directory)
    directory.mkdir(mode=0o700, parents=True)


def reader(path):
    file = Path(path)
    if file.is_symlink() or not file.is_file():
        raise BuildError('Unsupported foundation recipe: missing native build support')
    text = file.read_text()
    if any(marker not in text for marker in REQUIRED_RECIPE):
        raise BuildError('Unsupported foundation recipe: the pinned OS version does not implement the native platform build contract')
    return text


def stage_profile(project, config):
    directory = project / 'recipes/ostree-rootfs/nulix-profile'
    replace_private(directory)
    (directory / 'profile.json').write_text(json.dumps(config) + '\n')
    ssh = config.get('ssh') or {}
    if ssh.get('enabled'):
        (directory / 'authorized_keys').write_text(ssh['publicKey'] + '\n')


def stage_parent(project, archive, commit):
    directory = project / 'recipes/ostree-rootfs/nulix-parent'
    replace_private(directory)
    if not archive:
        if commit:
            raise BuildError('Parent commit requires an archive')
        (directory / '.gitkeep').touch(mode=0o600)
        return
    if not commit:
        raise BuildError('Parent archive requires a commit')
    archive = Path(archive)
    if archive.is_symlink() or not archive.is_file():
        raise BuildError('Parent archive is unavailable')
    size = 0
    count = 0
    budget = min(8_000_000_000, max(0, (shutil.disk_usage(directory).free - 8_000_000_000) // 3))
    try:
        with tarfile.open(archive, 'r:gz') as tar:
            for member in tar:
                count += 1
                size += member.size
                name = Path(member.name)
                if count > 200000 or size > budget or name.is_absolute() or '..' in name.parts or not name.parts or name.parts[0] != 'ostree-repo' or not (member.isdir() or member.isfile()):
                    raise BuildError('Unsafe parent archive')
                if len(name.parts) == 1:
                    if not member.isdir():
                        raise BuildError('Unsafe parent archive')
                    continue
                target = directory.joinpath(*name.parts[1:])
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(member) as source, target.open('xb') as output:
                        for chunk in iter(lambda: source.read(1024 * 1024), b''):
                            output.write(chunk)
    except (OSError, EOFError, tarfile.TarError) as error:
        raise BuildError('Unsafe parent archive: ' + type(error).__name__) from None
    if not (directory / 'config').is_file():
        raise BuildError('Parent archive does not contain an OSTree repository')


def machine_overlays(project, machine, config, report):
    selection = config.get('components')
    if selection:
        spec = importlib.util.spec_from_file_location('component_assets', Path(__file__).with_name('component-assets.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        try:
            result = module.prepare(project, config)
        except ValueError as error:
            raise BuildError(str(error)) from None
        report['machineAssets'] = result
        return [result['overlay']], True
    lock_file = 'machine-assets-' + machine + '.lock.json'
    overlay_file = 'hosted-machine-assets-' + machine + '.hcl'
    pins = [project / lock_file, project / overlay_file]
    if any(path.exists() or path.is_symlink() for path in pins):
        if not all(path.is_file() and not path.is_symlink() for path in (*pins, project / 'scripts/machine-assets.py')):
            raise BuildError('Incomplete or invalid committed machine asset pins')
        run([sys.executable, 'scripts/machine-assets.py', 'check', '--machine', machine], project, 120)
        report['machineAssets'] = {'mode': 'committed', 'reused': list(COMPONENTS), 'compiled': []}
        return [overlay_file], False
    if not (project / ('machines/' + machine + '.hcl')).is_file():
        return [], False
    output = run([sys.executable, 'scripts/resolve-machine-assets.py', '--project', str(project), '--machine', machine], project, 180)
    try:
        resolved = json.loads(output)
    except ValueError:
        raise BuildError('Invalid machine asset resolution') from None
    if resolved.get('overlay') not in (None, '.nulix/machine-assets.hcl'):
        raise BuildError('Invalid machine asset resolution')
    report['machineAssets'] = resolved
    return ([resolved['overlay']] if resolved.get('overlay') else []), False


def builder_overlay(project, overlays, require):
    if not (project / 'builder/Dockerfile').is_file():
        return None
    args = [sys.executable, 'scripts/builder-image.py', 'resolve', '--project', str(project)]
    if require:
        args.append('--require')
    for overlay in overlays:
        args += ['--bake-file', overlay]
    output = run(args, project, 180)
    try:
        resolved = json.loads(output)
    except ValueError:
        raise BuildError('Invalid build tooling resolution') from None
    if resolved.get('overlay') not in (None, '.nulix/builder-image.hcl'):
        raise BuildError('Invalid build tooling resolution')
    return resolved.get('overlay')


def native_overlay(project):
    if not (project / 'builder/Dockerfile').is_file():
        raise BuildError('Native image assembly requires the builder recipe')
    if not (project / 'recipes/ostree-sd-image/Dockerfile.native').is_file():
        raise BuildError('Unsupported foundation recipe: native Linux image assembly is unavailable')
    directory = project / '.nulix'
    if directory.is_symlink() or directory.exists() and not directory.is_dir():
        raise BuildError('Invalid build state directory')
    directory.mkdir(mode=0o700, exist_ok=True)
    overlay = directory / 'native-image.hcl'
    if overlay.is_symlink():
        raise BuildError('Invalid native image overlay')
    overlay.write_text('\n'.join([
        '# Native x86-64 image assembly for the Linux runner.',
        'target "nulix-native-builder" {',
        '  context = "./builder"',
        '  platforms = ["linux/amd64"]',
        '}',
        '',
        'target "ostree-sd-image" {',
        '  dockerfile = "Dockerfile.native"',
        '  platforms = ["linux/amd64"]',
        '  contexts = { builder = "target:nulix-native-builder" }',
        '}',
    ]) + '\n')
    return '.nulix/native-image.hcl'


def prepare(project, job, parent=None, builder=None, native=False):
    project = Path(project).resolve()
    machine, version, message, config, parent_commit, fleet_agent = validate_job(job)
    recipe = reader(project / 'recipes/ostree-rootfs/Dockerfile')
    if not re.search(r'^FROM rootfs-base AS rootfs$', recipe, re.M):
        raise BuildError('Unsupported foundation recipe: rootfs-base context is unavailable')
    agent = regular(project / 'recipes/ostree-rootfs/nulix-agent', 'nulix-agent.py')
    if fleet_agent and 'FLEET_ENROLLMENT_PROTOCOL = 1' not in agent.read_text():
        raise BuildError('Fleet enrollment requires a reviewed agent with protocol support')
    if parent and not parent_commit:
        raise BuildError('Parent archive requires a commit')
    stage_profile(project, config)
    stage_parent(project, parent, parent_commit)
    report = {'schemaVersion': 1, 'machine': machine, 'nativeImage': bool(native)}
    overlays, selected = machine_overlays(project, machine, config, report)
    tooling = builder_overlay(project, overlays, selected)
    if tooling:
        overlays.append(tooling)
    if native:
        overlays.append(native_overlay(project))
    args = ['docker', 'buildx', 'bake']
    if builder:
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}', builder):
            raise BuildError('Invalid buildx builder name')
        args += ['--builder', builder]
    args += ['-f', 'docker-bake.hcl', '-f', 'machines/' + machine + '.hcl']
    for overlay in overlays:
        args += ['-f', overlay]
    packages = config.get('packages', [])
    args += [
        '--set', 'ostree-rootfs.args.NULIX_EXTRA_PACKAGES=' + ','.join(packages),
        '--set', 'ostree-rootfs.args.OSTREE_MESSAGE=' + message,
        '--set', 'ostree-rootfs.args.OSTREE_BRANCHNAME=stable/' + machine,
        '--set', 'ostree-rootfs.args.DISTRO_VERSION=' + version,
        '--set', 'ostree-sd-image.args.OSTREE_BRANCHNAME=stable/' + machine,
    ]
    if parent_commit:
        args += ['--set', 'ostree-rootfs.args.NULIX_PARENT_COMMIT=' + parent_commit]
    report.update({'args': args, 'packages': packages,
                   'outputs': {'rootfs': 'out/' + machine + '/ostree-rootfs',
                               'image': 'out/' + machine + '/ostree-sd-image'}})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare'])
    parser.add_argument('--project', default='.')
    parser.add_argument('--job', required=True)
    parser.add_argument('--parent')
    parser.add_argument('--builder')
    parser.add_argument('--native-image', action='store_true')
    args = parser.parse_args()
    try:
        job = json.loads(Path(args.job).read_text())
        print(json.dumps(prepare(args.project, job, args.parent, args.builder, args.native_image)))
    except BuildError as error:
        parser.exit(1, 'Platform build preparation: ' + str(error) + '\n')
    except (ValueError, OSError) as error:
        parser.exit(1, 'Platform build preparation failed: ' + type(error).__name__ + '\n')


if __name__ == '__main__':
    main()
