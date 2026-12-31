import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('platform_build', Path(__file__).resolve().parents[1] / 'scripts/platform-build.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

DOCKERFILE = '''FROM rootfs-base AS rootfs
ARG NULIX_EXTRA_PACKAGES=""
ARG OSTREE_MESSAGE="NULIX OS"
ARG NULIX_PARENT_COMMIT=""
RUN $(echo "$PACKAGES,$NULIX_EXTRA_PACKAGES" | tr ',' ' ')
COPY nulix-profile/ /tmp/nulix-profile/
COPY nulix-parent/ /tmp/nulix-parent/
RUN mkdir -p $ROOTFS/usr/share/nulix && echo 1 > $ROOTFS/usr/share/nulix/os-version
RUN ostree commit --subject="$OSTREE_MESSAGE"
'''
AGENT = '#!/usr/bin/env python3\nFLEET_ENROLLMENT_PROTOCOL = 1\n'


def fixture(root):
    recipe = root / 'recipes/ostree-rootfs/Dockerfile'
    recipe.parent.mkdir(parents=True)
    recipe.write_text(DOCKERFILE)
    agent = root / 'recipes/ostree-rootfs/nulix-agent/nulix-agent.py'
    agent.parent.mkdir(parents=True)
    agent.write_text(AGENT)
    (root / 'machines').mkdir()
    (root / 'machines/raspberry-pi-3.hcl').write_text('')
    (root / 'builder').mkdir()
    (root / 'builder/Dockerfile').write_text('FROM ubuntu:24.04\n')
    (root / 'scripts').mkdir()
    (root / 'scripts/component-assets.py').write_text((Path(__file__).resolve().parents[1] / 'scripts/component-assets.py').read_text())
    native = root / 'recipes/ostree-sd-image/Dockerfile.native'
    native.parent.mkdir(parents=True)
    native.write_text('FROM builder AS build\n')


SYMLINK = object()


def archive(root, members):
    file = root / 'parent.tar.gz'
    with tarfile.open(file, 'w:gz') as tar:
        for name, content in members:
            item = tarfile.TarInfo(name)
            if content is None:
                item.type = tarfile.DIRTYPE
                tar.addfile(item)
            elif content is SYMLINK:
                item.type = tarfile.SYMTYPE
                item.linkname = '/etc/passwd'
                tar.addfile(item)
            else:
                item.size = len(content)
                tar.addfile(item, io.BytesIO(content))
    return file


def job(**extra):
    return {'schemaVersion': 1, 'machine': 'raspberry-pi-3', 'version': '1.2.3', 'message': 'Monthly update',
            'configuration': {'schemaVersion': 1, 'sdCardGb': 8, 'ssh': {'enabled': True, 'publicKey': 'ssh-ed25519 AAAA test'},
                              'packages': ['jq', 'git'], 'appStack': None},
            'fleetEnrollmentAgent': 1, 'parentCommit': 'b' * 64, **extra}


class PlatformBuildTests(unittest.TestCase):
    def test_prepare_stages_profile_and_parent_and_returns_native_bake_command(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture(root)
            parent = archive(root, [('ostree-repo', None), ('ostree-repo/config', b'[core]'),
                                    ('ostree-repo/objects/ab/cd', b'object')])
            calls = []

            def run(args, cwd, timeout):
                calls.append(args)
                if args[1] == 'scripts/resolve-machine-assets.py':
                    return json.dumps({'overlay': '.nulix/machine-assets.hcl', 'reused': ['linux-kernel'], 'compiled': []})
                if args[1] == 'scripts/builder-image.py':
                    return json.dumps({'overlay': '.nulix/builder-image.hcl'})
                raise AssertionError(args)

            with patch.object(build, 'run', side_effect=run):
                report = build.prepare(root, job(), parent=parent, builder='nulix-os', native=True)
            profile = root / 'recipes/ostree-rootfs/nulix-profile/profile.json'
            self.assertEqual(json.loads(profile.read_text())['packages'], ['jq', 'git'])
            self.assertEqual((root / 'recipes/ostree-rootfs/nulix-profile/authorized_keys').read_text(), 'ssh-ed25519 AAAA test\n')
            self.assertEqual((root / 'recipes/ostree-rootfs/nulix-parent/config').read_bytes(), b'[core]')
            self.assertEqual((root / 'recipes/ostree-rootfs/nulix-parent/objects/ab/cd').read_bytes(), b'object')
            args = report['args']
            self.assertEqual(args[:6], ['docker', 'buildx', 'bake', '--builder', 'nulix-os', '-f'])
            self.assertIn('-f', args)
            self.assertIn('.nulix/machine-assets.hcl', args)
            self.assertIn('.nulix/builder-image.hcl', args)
            self.assertIn('.nulix/native-image.hcl', args)
            self.assertIn('ostree-rootfs.args.NULIX_EXTRA_PACKAGES=jq,git', args)
            self.assertEqual(build.configuration({'packages': ['nginx', 'python3-requests'], 'sdCardGb': 8, 'ssh': {'enabled': False}})['packages'], ['nginx', 'python3-requests'])
            self.assertIn('ostree-rootfs.args.NULIX_PARENT_COMMIT=' + 'b' * 64, args)
            self.assertIn('ostree-rootfs.args.OSTREE_MESSAGE=Monthly update', args)
            self.assertIn('ostree-rootfs.args.DISTRO_VERSION=1.2.3', args)
            self.assertEqual(report['outputs'], {'rootfs': 'out/raspberry-pi-3/ostree-rootfs', 'image': 'out/raspberry-pi-3/ostree-sd-image'})
            native = (root / '.nulix/native-image.hcl').read_text()
            self.assertIn('dockerfile = "Dockerfile.native"', native)
            self.assertIn('builder = "target:nulix-native-builder"', native)

    def test_raspberry_pi_4_build_uses_its_profile_and_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture(root)
            (root / 'machines/raspberry-pi-4.hcl').write_text('')
            calls = []

            def run(args, cwd, timeout):
                calls.append(args)
                if args[1] == 'scripts/resolve-machine-assets.py':
                    self.assertIn('--machine', args)
                    self.assertEqual(args[args.index('--machine') + 1], 'raspberry-pi-4')
                    return json.dumps({'overlay': '.nulix/machine-assets.hcl', 'reused': ['linux-kernel'], 'compiled': []})
                if args[1] == 'scripts/builder-image.py':
                    return json.dumps({'overlay': '.nulix/builder-image.hcl'})
                raise AssertionError(args)

            with patch.object(build, 'run', side_effect=run):
                report = build.prepare(root, job(machine='raspberry-pi-4', parentCommit=None))
            self.assertIn('machines/raspberry-pi-4.hcl', report['args'])
            self.assertEqual(report['outputs'], {'rootfs': 'out/raspberry-pi-4/ostree-rootfs', 'image': 'out/raspberry-pi-4/ostree-sd-image'})
            self.assertIn('ostree-rootfs.args.OSTREE_BRANCHNAME=stable/raspberry-pi-4', report['args'])

    def test_selected_components_use_canonical_overlay_without_rewriting_the_recipe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture(root)
            original = (root / 'recipes/ostree-rootfs/Dockerfile').read_text()
            selection = {'schemaVersion': 1, **{role: 'ghcr.io/nulix/nulix-alpine/' + name + '@sha256:' + str(index + 1) * 64 for index, (role, name) in enumerate({
                'base': 'alpine-base', 'kernel': 'raspberry-pi-3-linux-kernel', 'uboot': 'raspberry-pi-3-u-boot',
                'firmware': 'raspberry-pi-3-firmware', 'initramfs': 'raspberry-pi-3-ostree-initramfs'}.items())}}
            item = job(parentCommit=None)
            item['configuration'] = {**item['configuration'], 'components': selection}

            def run(args, cwd, timeout):
                if args[1] == 'scripts/builder-image.py':
                    self.assertIn('--require', args)
                    self.assertIn('--bake-file', args)
                    self.assertIn('.nulix/selected-components.hcl', args)
                    return json.dumps({'overlay': '.nulix/builder-image.hcl'})
                raise AssertionError(args)

            with patch.object(build, 'run', side_effect=run):
                report = build.prepare(root, item)
            self.assertEqual((root / 'recipes/ostree-rootfs/Dockerfile').read_text(), original)
            self.assertIn('.nulix/selected-components.hcl', report['args'])
            self.assertEqual(report['machineAssets']['mode'], 'selected')
            self.assertFalse((root / 'recipes/ostree-rootfs/nulix-parent/config').exists())

    def test_unsupported_recipes_bad_inputs_and_unsafe_parent_archives_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture(root)
            recipe = root / 'recipes/ostree-rootfs/Dockerfile'
            recipe.write_text('FROM alpine:3.22 AS rootfs\n')
            with self.assertRaisesRegex(build.BuildError, 'native platform build contract'):
                build.prepare(root, job())
            recipe.write_text(DOCKERFILE)
            for change in ({'machine': 'other'}, {'version': '1'}, {'message': 'bad\nmessage'},
                           {'configuration': {'packages': ['bad package'], 'sdCardGb': 8, 'ssh': {'enabled': False}}}):
                with self.assertRaises(build.BuildError):
                    build.prepare(root, {**job(), **change})
            (root / 'recipes/ostree-rootfs/nulix-agent/nulix-agent.py').write_text(AGENT.replace('= 1', '= 0'))
            with self.assertRaisesRegex(build.BuildError, 'protocol'):
                build.prepare(root, job())
            (root / 'recipes/ostree-rootfs/nulix-agent/nulix-agent.py').write_text(AGENT)
            for members in ([('../escape', b'x')], [('/tmp/escape', b'x')], [('rootfs/file', b'x')],
                            [('ostree-repo/link', SYMLINK)]):
                bad = archive(root, members)
                with self.assertRaises(build.BuildError):
                    build.prepare(root, job(), parent=bad)
            with patch.object(build, 'run', return_value=json.dumps({'overlay': None})):
                report = build.prepare(root, job(parentCommit=None))
            self.assertIn('.gitkeep', [p.name for p in (root / 'recipes/ostree-rootfs/nulix-parent').iterdir()])
            self.assertFalse(any('NULIX_PARENT_COMMIT' in value for value in report['args']))


if __name__ == '__main__':
    unittest.main()
