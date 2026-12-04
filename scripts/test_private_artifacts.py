import hashlib
import json
import pathlib
import tempfile
import unittest
import os
import subprocess
import io
import urllib.error
from unittest.mock import patch

import backup_private_artifacts as backup_module

from backup_private_artifacts import split_object
from restore_private_artifacts import restore


class ArtifactTests(unittest.TestCase):
    def test_rate_limit_retry_without_retrying_uncertain_post_errors(self):
        limited = urllib.error.HTTPError('https://gitee.com/api/v5/test', 429, 'limited', {}, None)
        with patch.dict(os.environ, {'GITEE_TOKEN': 'fixture'}), patch.object(backup_module.urllib.request, 'urlopen', side_effect=[limited, io.BytesIO(b'{"ok":true}')]), patch.object(backup_module.time, 'sleep') as sleep:
            self.assertTrue(backup_module.api('test', {'value': 'fixture'})['ok'])
            sleep.assert_called_once_with(10)
        server_error = urllib.error.HTTPError('https://gitee.com/api/v5/test', 500, 'server error', {}, None)
        with patch.dict(os.environ, {'GITEE_TOKEN': 'fixture'}), patch.object(backup_module.urllib.request, 'urlopen', side_effect=server_error) as request:
            with self.assertRaises(RuntimeError):
                backup_module.api('test', {'value': 'fixture'})
            self.assertEqual(request.call_count, 1)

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
                args = tuple(str(target) if value.startswith('https://oauth2:') else value for value in args)
                return original_git(path, *args, env=env)
            meta = {'id': 1, 'path': 'fixture-private-artifacts', 'private': True, 'owner': {'login': 'fixture'}}
            def fixture_api(path, data=None):
                if '/git/trees/' in path:
                    listing = original_git(target, 'ls-tree', '-r', 'main')
                    entries = []
                    for line in listing.splitlines():
                        mode, kind, rest = line.split(' ', 2)
                        sha, name = rest.split('\t', 1)
                        entries.append({'type': kind, 'sha': sha, 'path': name})
                    return {'tree': entries}
                if '/contents/' in path and data is not None:
                    failure['push_count'] += 1
                    if failure['push_count'] == 2:
                        failure['injected'] = True
                        raise RuntimeError('Injected second-part API upload failure')
                    import base64
                    work = root / ('api-' + str(failure['push_count']))
                    work.mkdir()
                    original_git(work, 'clone', '--quiet', str(target), '.')
                    original_git(work, 'checkout', '-B', 'main', 'origin/main')
                    name = path.split('/contents/', 1)[1]
                    file = work / name
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(base64.b64decode(data['content']))
                    original_git(work, 'add', '--', name)
                    original_git(work, '-c', 'user.name=test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'API part')
                    original_git(work, 'push', '--quiet', 'origin', 'main')
                    return {'content': {'sha': original_git(work, 'rev-parse', 'HEAD:' + name)}}
                return meta
            original_split = backup_module.split_object
            def fixture_split(source_path, archive, expected_oid, size):
                return original_split(source_path, archive, expected_oid, size, chunk_size=500)
            with patch.object(backup_module, 'api', side_effect=fixture_api), patch.object(backup_module, 'git', side_effect=fixture_git), patch.object(backup_module, 'split_object', side_effect=fixture_split), patch.dict(os.environ, {'GH_MIRROR_TOKEN': 'fixture', 'GITEE_TOKEN': 'fixture'}):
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
            (archive / 'objects' / oid / 'chunks-100' / 'part-0000').write_bytes(b'corrupt')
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
