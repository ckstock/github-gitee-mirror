import hashlib
import json
import pathlib
import tempfile
import unittest
import os
import subprocess
from unittest.mock import patch

import backup_private_artifacts as backup_module

from backup_private_artifacts import split_object
from restore_private_artifacts import restore


class ArtifactTests(unittest.TestCase):
    def test_private_backup_upload_readback_and_repeat(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            source, target = root / 'source', root / 'target.git'
            source.mkdir()
            for command in (['git', 'init', str(source)], ['git', 'init', '--bare', str(target)]):
                subprocess.check_call(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            data = b'private fixture' * 100
            oid = hashlib.sha256(data).hexdigest()
            obj = source / '.git' / 'lfs' / 'objects' / oid[:2] / oid[2:4] / oid
            obj.parent.mkdir(parents=True)
            obj.write_bytes(data)
            original_git = backup_module.git
            failure = {'push_count': 0, 'injected': False}
            def fixture_git(path, *args, env=None):
                if args[:3] == ('lfs', 'ls-files', '--all'):
                    return json.dumps({'files': [{'name': 'private-release/package.zip', 'oid': oid, 'size': len(data)}]})
                if args[:2] == ('lfs', 'fetch'):
                    return ''
                if args[:1] == ('push',):
                    failure['push_count'] += 1
                    if failure['push_count'] == 3:
                        failure['injected'] = True
                        raise RuntimeError('Injected second-part upload failure')
                args = tuple(str(target) if value.startswith('https://oauth2:') else value for value in args)
                return original_git(path, *args, env=env)
            meta = {'id': 1, 'path': 'fixture-private-artifacts', 'private': True, 'owner': {'login': 'fixture'}}
            original_split = backup_module.split_object
            def fixture_split(source_path, archive, expected_oid, size):
                return original_split(source_path, archive, expected_oid, size, chunk_size=500)
            with patch.object(backup_module, 'api', return_value=meta), patch.object(backup_module, 'git', side_effect=fixture_git), patch.object(backup_module, 'split_object', side_effect=fixture_split), patch.dict(os.environ, {'GH_MIRROR_TOKEN': 'fixture', 'GITEE_TOKEN': 'fixture'}):
                with self.assertRaises(RuntimeError):
                    backup_module.backup(source, 'fixture', 'fixture', 'fixture')
                self.assertTrue(failure['injected'])
                self.assertNotIn('manifest.json', original_git(target, 'ls-tree', '-r', '--name-only', 'main'))
                backup_module.backup(source, 'fixture', 'fixture', 'fixture')
                first = original_git(target, 'rev-parse', 'main')
                backup_module.backup(source, 'fixture', 'fixture', 'fixture')
                self.assertEqual(original_git(target, 'rev-parse', 'main'), first)
            with patch.object(backup_module, 'api', return_value=dict(meta, private=False)):
                with self.assertRaises(RuntimeError):
                    backup_module.backup(source, 'fixture', 'fixture', 'fixture')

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
