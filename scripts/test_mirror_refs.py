import pathlib
import subprocess
import tempfile
import unittest

from mirror_refs import Mirror


class MirrorTest(unittest.TestCase):
    def test_empty_filtered_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.check_call(['git', 'init', '--bare', directory], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            mirror = Mirror(directory, ['private-release'])
            empty = mirror.git('mktree', data=b'').strip().decode()
            root = mirror.git('mktree', data=('040000 tree ' + empty + '\tprivate-release\n').encode()).strip().decode()
            self.assertEqual(mirror.tree(root), empty)

    def test_future_commits_repeat_and_divergence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            source, target = root / 'source', root / 'target.git'
            def git(*args, cwd=source):
                return subprocess.check_output(['git', '-C', str(cwd), *args], stderr=subprocess.DEVNULL).decode().strip()
            source.mkdir()
            git('init', '-b', 'main')
            git('config', 'user.name', 'Mirror test')
            git('config', 'user.email', 'test@example.invalid')
            (root / 'empty-hooks').mkdir()
            git('config', 'core.hooksPath', str(root / 'empty-hooks'))
            for option in ('process', 'clean', 'smudge'):
                git('config', 'filter.lfs.' + option, '')
            git('config', 'filter.lfs.required', 'false')
            (source / 'code.txt').write_text('one')
            git('add', '.')
            git('commit', '-m', 'base')
            base = git('rev-parse', 'HEAD')
            subprocess.check_call(['git', 'init', '--bare', str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            git('remote', 'add', 'gitee', str(target))
            git('push', 'gitee', 'main')
            (source / 'private-release').mkdir()
            (source / 'private-release' / 'private.zip').write_text('version https://git-lfs.github.com/spec/v1\noid sha256:' + '0'*64 + '\nsize 120268090\n')
            (source / '.gitattributes').write_text('private-release/*.zip filter=lfs diff=lfs merge=lfs -text\n')
            (source / 'code.txt').write_text('two')
            git('add', '.')
            # Avoid global Git LFS clean/smudge filters in this isolated fixture.
            git('-c', 'filter.lfs.required=false', '-c', 'filter.lfs.clean=', 'commit', '-m', 'source update')
            head = git('rev-parse', 'HEAD')
            git('update-ref', 'refs/remotes/origin/main', head)
            git('tag', 'lightweight', head)
            git('tag', '-a', 'release', '-m', 'release', head)
            excluded = ['private-release', '.gitattributes']
            mirror = Mirror(source, excluded)
            refs = mirror.run()
            first = refs['refs/heads/main']
            self.assertEqual(refs['refs/tags/lightweight'], first)
            self.assertEqual(git('rev-parse', refs['refs/tags/release'] + '^{}'), first)
            self.assertEqual(Mirror(source).object(head), head)
            signed = mirror.git('cat-file', 'tag', git('rev-parse', 'release')) + b'\n-----BEGIN PGP SIGNATURE-----\nfixture\n'
            signed_oid = mirror.git('hash-object', '-t', 'tag', '-w', '--stdin', data=signed).strip().decode()
            with self.assertRaises(RuntimeError):
                mirror.object(signed_oid)
            self.assertNotEqual(first, head)
            git('merge-base', '--is-ancestor', base, first)
            self.assertEqual(git('ls-tree', '-r', '--name-only', first), 'code.txt')
            self.assertEqual(git('show', first + ':code.txt'), 'two')
            self.assertEqual(Mirror(source, excluded).run()['refs/heads/main'], first)
            (source / 'code.txt').write_text('three')
            git('add', 'code.txt')
            git('commit', '-m', 'future update')
            git('update-ref', 'refs/remotes/origin/main', git('rev-parse', 'HEAD'))
            second = Mirror(source, excluded).run()['refs/heads/main']
            git('merge-base', '--is-ancestor', first, second)
            self.assertEqual(git('show', second + ':code.txt'), 'three')
            (source / 'private-release' / 'notes.txt').write_text('private-only update')
            git('add', 'private-release/notes.txt')
            git('commit', '-m', 'private artifacts only')
            git('update-ref', 'refs/remotes/origin/main', git('rev-parse', 'HEAD'))
            third = Mirror(source, excluded).run()['refs/heads/main']
            self.assertEqual(git('rev-parse', second + '^{tree}'), git('rev-parse', third + '^{tree}'))
            git('merge-base', '--is-ancestor', second, third)
            # A target-only commit must be preserved and reject further mirroring.
            diverged = subprocess.check_output(['git', '-C', str(source), 'commit-tree', third + '^{tree}', '-p', third], input=b'target-only\n').decode().strip()
            git('push', 'gitee', diverged + ':refs/heads/main')
            with self.assertRaises(RuntimeError):
                Mirror(source, excluded).run()
            self.assertEqual(git('rev-parse', 'refs/heads/main', cwd=target), diverged)


if __name__ == '__main__':
    unittest.main()
