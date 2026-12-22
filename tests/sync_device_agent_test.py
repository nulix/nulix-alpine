import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('sync_device_agent', Path(__file__).resolve().parents[1] / 'scripts/sync-device-agent.py')
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)


class SyncDeviceAgentTests(unittest.TestCase):
    def test_copies_public_agent_files_into_the_recipe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            platform = root / 'platform'
            public = platform / 'public' / 'device-agent'
            public.mkdir(parents=True)
            for name in sync.AGENT_FILES:
                (public / name).write_text('content for ' + name)
            recipe = root / 'alpine' / 'recipes' / 'ostree-rootfs'
            recipe.mkdir(parents=True)
            (recipe / 'Dockerfile').write_text('COPY nulix-agent/nulix-agent.py /tmp/\nRUN apk add python3 openssl\n')
            target = sync.sync(platform, root / 'alpine')
            for name in sync.AGENT_FILES:
                self.assertEqual((target / name).read_text(), 'content for ' + name)
                self.assertEqual((target / name).stat().st_mode & 0o777, 0o755)

    def test_rejects_incomplete_sources_and_missing_recipe_support(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            platform = root / 'platform'
            public = platform / 'public' / 'device-agent'
            public.mkdir(parents=True)
            recipe = root / 'alpine' / 'recipes' / 'ostree-rootfs'
            recipe.mkdir(parents=True)
            (recipe / 'Dockerfile').write_text('FROM alpine\n')
            with self.assertRaisesRegex(ValueError, 'install Python/OpenSSL'):
                sync.sync(platform, root / 'alpine')
            (recipe / 'Dockerfile').write_text('COPY nulix-agent/nulix-agent.py /tmp/\nRUN apk add python3 openssl\n')
            with self.assertRaisesRegex(ValueError, 'Missing public device agent file'):
                sync.sync(platform, root / 'alpine')


if __name__ == '__main__':
    unittest.main()
