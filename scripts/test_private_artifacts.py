import hashlib
import json
import pathlib
import tempfile
import unittest

from backup_private_artifacts import split_object
from restore_private_artifacts import restore


class ArtifactTests(unittest.TestCase):
    def test_restore_corruption_and_existing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            source = root / 'source.zip'
            data = b'private-package-fixture' * 100
            source.write_bytes(data)
            oid = hashlib.sha256(data).hexdigest()
            archive = root / 'archive'
            item = split_object(source, archive, oid, len(data), chunk_size=100)
            self.assertGreater(len(item['parts']), 1)
            (archive / 'manifest.json').write_text(json.dumps({'objects': [item]}))
            self.assertEqual(restore(archive, root / 'restored'), 1)
            self.assertEqual((root / 'restored' / (oid + '.zip')).read_bytes(), data)
            with self.assertRaises(FileExistsError):
                restore(archive, root / 'restored')
            existing = root / 'existing-partial'
            existing.mkdir()
            partial = existing / (oid + '.zip.partial')
            partial.write_bytes(b'user-owned partial')
            with self.assertRaises(FileExistsError):
                restore(archive, existing)
            self.assertEqual(partial.read_bytes(), b'user-owned partial')
            (archive / 'objects' / oid / 'part-0000').write_bytes(b'corrupt')
            with self.assertRaises(ValueError):
                restore(archive, root / 'corrupted')
            self.assertFalse((root / 'corrupted' / (oid + '.zip')).exists())
            self.assertFalse((root / 'corrupted' / (oid + '.zip.partial')).exists())

    def test_bad_source_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            source = root / 'source'
            source.write_bytes(b'wrong')
            with self.assertRaises(ValueError):
                split_object(source, root / 'archive', '0' * 64, 5)


if __name__ == '__main__':
    unittest.main()
