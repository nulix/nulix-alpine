import base64
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('platform_image', Path(__file__).resolve().parents[1] / 'scripts/platform-image.py')
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)


class PlatformImageTests(unittest.TestCase):
    def bundle(self):
        content = b'validated executor code'
        return {'schemaVersion': 1, 'files': [{'name': name, 'content': base64.b64encode(content).decode(),
                                            'sha256': hashlib.sha256(content).hexdigest()} for name in adapter.FILES]}

    def test_verified_bundle_materializes_only_expected_code_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'executor'
            adapter.validate_bundle(self.bundle(), root)
            self.assertEqual({p.name for p in root.iterdir()}, adapter.FILES)
            self.assertTrue(all(p.stat().st_mode & 0o777 == 0o600 for p in root.iterdir()))

    def test_rejects_traversal_duplicates_and_tampering_before_writing(self):
        for change in ('path', 'duplicate', 'checksum', 'base64', 'schema'):
            bundle = self.bundle()
            if change == 'path': bundle['files'][0]['name'] = '../runner.py'
            if change == 'duplicate':
                bundle['files'].append(dict(bundle['files'][0]))
                bundle['schemaVersion'] = 1
            if change == 'checksum': bundle['files'][0]['sha256'] = 'a' * 64
            if change == 'base64': bundle['files'][0]['content'] = 'not base64'
            if change == 'schema': bundle['schemaVersion'] = 2
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / 'executor'
                with self.assertRaises(ValueError): adapter.validate_bundle(bundle, root)
                self.assertFalse(root.exists())


if __name__ == '__main__': unittest.main()
