"""Mirror code refs normally, or deterministically exclude configured private artifacts.

Source objects are never changed. Target pushes must fast-forward; unrelated target
branches (metadata/wiki backups) are preserved. No credentials are printed.
"""
import argparse
import json
import pathlib
import subprocess


class Mirror:
    def __init__(self, directory, excluded=()):
        self.directory = directory
        self.excluded = {p.encode() for p in excluded}
        self.commits = {}
        self.trees = {}

    def git(self, *args, data=None):
        p = subprocess.run(['git', '-C', str(self.directory), *args], input=data,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode:
            # Remote URLs may contain credentials. Do not echo git diagnostics.
            raise RuntimeError('Git operation failed: ' + args[0])
        return p.stdout

    def tree(self, original):
        if original not in self.trees:
            entries = self.git('ls-tree', '-z', original).split(b'\0')
            entries = [e for e in entries if e and e.split(b'\t', 1)[1] not in self.excluded]
            data = b'\0'.join(entries) + (b'\0' if entries else b'')
            self.trees[original] = self.git('mktree', '-z', data=data).strip().decode()
        return self.trees[original]

    def commit(self, head):
        if not self.excluded:
            return head
        for original in self.git('rev-list', '--reverse', '--topo-order', head).decode().splitlines():
            if original in self.commits:
                continue
            header, message = self.git('cat-file', 'commit', original).split(b'\n\n', 1)
            lines = header.splitlines()
            changed = False
            rewritten = []
            for line in lines:
                if line.startswith(b'tree '):
                    new = b'tree ' + self.tree(line[5:].decode()).encode()
                elif line.startswith(b'parent '):
                    parent = line[7:].decode()
                    new = b'parent ' + self.commits[parent].encode()
                else:
                    new = line
                changed |= new != line
                rewritten.append(new)
            if changed:
                # A signature attests the original object, never its filtered copy.
                clean = []
                skip = False
                for line in rewritten:
                    if not line.startswith(b' '):
                        skip = line.startswith((b'gpgsig ', b'gpgsig-sha256 ', b'mergetag '))
                    if not skip:
                        clean.append(line)
                content = b'\n'.join(clean) + b'\n\n' + message
                result = self.git('hash-object', '-t', 'commit', '-w', '--stdin', data=content).strip().decode()
            else:
                result = original
            self.commits[original] = result
        return self.commits[head]

    def object(self, oid):
        kind = self.git('cat-file', '-t', oid).strip()
        if kind == b'commit':
            return self.commit(oid)
        if kind != b'tag':
            if self.excluded:
                raise RuntimeError('Filtered mirrors require tags to point to commits')
            return oid
        content = self.git('cat-file', 'tag', oid)
        first, rest = content.split(b'\n', 1)
        target = first[7:].decode()
        mapped = self.object(target)
        if mapped == target:
            return oid
        # Signed release tags cannot be silently re-signed by a mirror.
        if b'-----BEGIN ' in rest:
            raise RuntimeError('Signed tag needs explicit filtered release policy')
        return self.git('hash-object', '-t', 'tag', '-w', '--stdin',
                        data=b'object ' + mapped.encode() + b'\n' + rest).strip().decode()

    def run(self, remote='gitee', push=True):
        refs = {}
        for line in self.git('for-each-ref', '--format=%(objectname) %(refname)',
                             'refs/remotes/origin/', 'refs/tags/').decode().splitlines():
            oid, ref = line.split(' ', 1)
            if ref == 'refs/remotes/origin/HEAD':
                continue
            target = ref.replace('refs/remotes/origin/', 'refs/heads/', 1)
            refs[target] = self.object(oid)
        if not refs:
            raise RuntimeError('No source refs found')
        if push:
            for ref, oid in refs.items():
                self.git('push', '--quiet', remote, oid + ':' + ref)
            actual = dict((ref, oid) for oid, ref in
                          (line.split() for line in self.git('ls-remote', '--refs', remote).decode().splitlines()))
            if any(actual.get(ref) != oid for ref, oid in refs.items()):
                raise RuntimeError('Target reference verification failed')
        return refs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', required=True)
    parser.add_argument('--repository', required=True)
    parser.add_argument('--no-push', action='store_true')
    args = parser.parse_args()
    policy = json.loads((pathlib.Path(__file__).parent / 'mirror-policies.json').read_text())
    excluded = policy.get(args.repository.casefold(), {}).get('exclude_root_entries', [])
    refs = Mirror(args.directory, excluded).run(push=not args.no_push)
    print('Verified code refs:', len(refs), '; filtered private artifacts:', bool(excluded))


if __name__ == '__main__':
    main()
