import importlib.util
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('component_assets', Path(__file__).resolve().parents[1] / 'scripts/component-assets.py')
assets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(assets)


class ComponentAssetsTests(unittest.TestCase):
    def selection(self):
        return {'schemaVersion': 1, **{key: 'ghcr.io/nulix/nulix-alpine/' + suffix + '@sha256:' + str(index + 1) * 64 for index, (key, suffix) in enumerate({
            'base': 'alpine-base', 'kernel': 'raspberry-pi-3-linux-kernel', 'uboot': 'raspberry-pi-3-u-boot',
            'firmware': 'raspberry-pi-3-firmware', 'initramfs': 'raspberry-pi-3-ostree-initramfs'}.items())}}

    def test_selected_components_use_native_contexts_without_editing_the_recipe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipe = root / 'recipes/ostree-rootfs/Dockerfile'
            recipe.parent.mkdir(parents=True)
            (root / 'machines').mkdir()
            (root / 'machines/raspberry-pi-3.hcl').write_text('')
            (root / 'machines/raspberry-pi-4.hcl').write_text('')
            original = 'FROM rootfs-base AS rootfs\nRUN echo base\n'
            recipe.write_text(original)
            selected = self.selection()
            result = assets.prepare(root, {'components': selected})
            self.assertEqual(result['compiled'], [])
            self.assertEqual(recipe.read_text(), original)
            overlay = (root / result['overlay']).read_text()
            self.assertIn('rootfs-base = "docker-image://' + selected['base'] + '"', overlay)
            self.assertIn('linux-kernel = "docker-image://' + selected['kernel'] + '"', overlay)
            self.assertIn('ostree-initramfs = "docker-image://' + selected['initramfs'] + '"', overlay)
            self.assertNotIn('target "rootfs-base"', overlay)

    def test_missing_tags_cross_repository_refs_and_symlinks_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipe = root / 'recipes/ostree-rootfs/Dockerfile'
            recipe.parent.mkdir(parents=True)
            (root / 'machines').mkdir()
            (root / 'machines/raspberry-pi-3.hcl').write_text('')
            (root / 'machines/raspberry-pi-4.hcl').write_text('')
            recipe.write_text('FROM rootfs-base AS rootfs\n')
            selection = self.selection()
            for invalid in [{**selection, 'kernel': 'ghcr.io/other/kernel@sha256:' + 'a' * 64},
                            {**selection, 'base': 'ghcr.io/nulix/nulix-alpine/alpine-base:latest'},
                            {**selection, 'unknown': 'value'}]:
                with self.assertRaises(ValueError):
                    assets.prepare(root, {'components': invalid})
            (root / '.nulix').symlink_to(root, target_is_directory=True)
            with self.assertRaises(ValueError):
                assets.prepare(root, {'components': selection})

    def test_machine_and_version_line_component_repositories_are_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipe = root / 'recipes/ostree-rootfs/Dockerfile'
            recipe.parent.mkdir(parents=True)
            (root / 'machines').mkdir()
            (root / 'machines/raspberry-pi-3.hcl').write_text('')
            (root / 'machines/raspberry-pi-4.hcl').write_text('')
            recipe.write_text('FROM rootfs-base AS rootfs\n')
            names = {'base': 'rootfs-base/alpine', 'kernel': 'raspberry-pi-3/linux-kernel',
                     'uboot': 'raspberry-pi-3/u-boot', 'firmware': 'raspberry-pi-3/firmware',
                     'initramfs': 'raspberry-pi-3/ostree-initramfs'}
            selection = {'schemaVersion': 1, **{role: 'ghcr.io/nulix/nulix-alpine/' + suffix + '@sha256:' + str(index + 1) * 64 for index, (role, suffix) in enumerate(names.items())}}
            selection['kernel'] = selection['kernel'].replace('@sha256:', '/6.18@sha256:')
            report = assets.prepare(root, {'components': selection})
            self.assertIn(selection['kernel'], (root / report['overlay']).read_text())
            with self.assertRaises(ValueError):
                recipe.write_text('FROM alpine:3.22 AS rootfs\n')
                assets.prepare(root, {'components': selection})

    def test_raspberry_pi_4_machine_components_are_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipe = root / 'recipes/ostree-rootfs/Dockerfile'
            recipe.parent.mkdir(parents=True)
            (root / 'machines').mkdir()
            (root / 'machines/raspberry-pi-3.hcl').write_text('')
            (root / 'machines/raspberry-pi-4.hcl').write_text('')
            recipe.write_text('FROM rootfs-base AS rootfs\n')
            names = {'base': 'rootfs-base/alpine', 'kernel': 'raspberry-pi-4/linux-kernel',
                     'uboot': 'raspberry-pi-4/u-boot', 'firmware': 'raspberry-pi-4/firmware',
                     'initramfs': 'ostree-initramfs'}
            selection = {'schemaVersion': 1, **{role: 'ghcr.io/nulix/nulix-alpine/' + suffix + '@sha256:' + str(index + 1) * 64 for index, (role, suffix) in enumerate(names.items())}}
            report = assets.prepare(root, {'components': selection})
            overlay = (root / report['overlay']).read_text()
            self.assertIn('linux-kernel = "docker-image://' + selection['kernel'] + '"', overlay)
            self.assertIn('u-boot = "docker-image://' + selection['uboot'] + '"', overlay)
            with self.assertRaises(ValueError):
                assets.prepare(root, {'components': {**selection, 'kernel': selection['kernel'].replace('/linux-kernel', '/firmware')}})


if __name__ == '__main__':
    unittest.main()
