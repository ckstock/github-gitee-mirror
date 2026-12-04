"""Store real LFS bytes as ordinary Git chunks in a private Gitee repository."""
import argparse
import base64
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

CHUNK_SIZE = 512 * 1024
MARKER = 'private-lfs-chunks-v1'


def git(directory, *args, env=None):
    try:
        p = subprocess.run(['git', '-c', 'http.version=HTTP/1.1',
                            '-c', 'http.postBuffer=67108864',
                            '-c', 'http.lowSpeedLimit=1024', '-c', 'http.lowSpeedTime=120',
                            '-C', str(directory), *args], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=env, timeout=900)
    except subprocess.TimeoutExpired:
        raise RuntimeError('Artifact Git operation timed out: ' + args[0]) from None
    if p.returncode:
        raise RuntimeError('Artifact Git operation failed: ' + args[0])
    return p.stdout.decode().strip()


def api(path, data=None):
    token = os.environ['GITEE_TOKEN']
    headers = {'Authorization': 'token ' + token}
    if data is not None:
        data = urllib.parse.urlencode(data).encode()
    request = urllib.request.Request('https://gitee.com/api/v5/' + path, data=data, headers=headers)
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 404 and data is None:
                return None
            if attempt < 4 and (error.code == 429 or (data is None and error.code in (500, 502, 503, 504))):
                time.sleep(min(30, 10 * (attempt + 1)))
                continue
            raise RuntimeError('Artifact API HTTP ' + str(error.code)) from None


def split_object(source, root, expected_oid, expected_size, chunk_size=CHUNK_SIZE):
    directory = root / 'objects' / expected_oid / ('chunks-%d' % chunk_size)
    directory.mkdir(parents=True, exist_ok=True)
    digest, size, parts = hashlib.sha256(), 0, []
    with pathlib.Path(source).open('rb') as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
            size += len(chunk)
            path = directory / ('part-%04d' % len(parts))
            path.write_bytes(chunk)
            parts.append({'size': len(chunk), 'sha256': hashlib.sha256(chunk).hexdigest()})
    if size != expected_size or digest.hexdigest() != expected_oid:
        raise ValueError('Source LFS object checksum mismatch')
    return {'sha256': expected_oid, 'size': size, 'chunk_size': chunk_size, 'parts': parts}


def backup(directory, repository, owner, target):
    # Private data may only leave for an independently confirmed private target.
    source_identity = owner + '/' + repository
    target_name = target + '-private-artifacts'
    if os.environ.get('GITHUB_ACTIONS'):
        print('::add-mask::' + target_name)
    metadata = api('repos/' + owner + '/' + target_name)
    if metadata is None:
        metadata = api('user/repos', {'name': target_name, 'private': 'true',
                                    'description': 'Private binary backups with SHA-256 restore verification'})
    if metadata.get('private') is not True or metadata.get('owner', {}).get('login', '').casefold() != owner.casefold():
        raise RuntimeError('Artifact target must be private and owned by the source owner')
    print('Private artifact target validated', flush=True)
    target_path = metadata['path']
    listing = json.loads(git(directory, 'lfs', 'ls-files', '--all', '--json'))['files']
    listing = [item for item in listing if item['name'].startswith('private-release/')]
    if not listing:
        raise RuntimeError('No configured private LFS artifacts found')
    desired = sorted({(item['oid'], item['size']) for item in listing})
    if any(len(oid) != 64 or any(c not in '0123456789abcdef' for c in oid) or size < 0
           for oid, size in desired):
        raise ValueError('Invalid LFS identity')
    aliases = sorted({(item['name'], item['oid']) for item in listing})
    # Scope authentication to GitHub, never to the Gitee target or download URLs.
    env = os.environ.copy()
    env['GIT_TERMINAL_PROMPT'] = '0'
    env['GIT_LFS_SKIP_SMUDGE'] = '1'
    env['GIT_CONFIG_COUNT'] = '1'
    env['GIT_CONFIG_KEY_0'] = 'http.https://github.com/.extraheader'
    env['GIT_CONFIG_VALUE_0'] = 'Authorization: Basic ' + base64.b64encode(
        ('x-access-token:' + os.environ['GH_MIRROR_TOKEN']).encode()).decode()
    print('Downloading real GitHub LFS bytes', flush=True)
    git(directory, 'lfs', 'fetch', '--all', 'origin', env=env)
    print('GitHub LFS download completed', flush=True)
    common = pathlib.Path(git(directory, 'rev-parse', '--git-common-dir'))
    if not common.is_absolute():
        common = pathlib.Path(directory) / common
    with tempfile.TemporaryDirectory() as temporary:
        root = pathlib.Path(temporary) / 'archive'
        root.mkdir()
        url = 'https://oauth2:' + os.environ['GITEE_TOKEN'] + '@gitee.com/' + owner + '/' + target_path + '.git'
        git(root, 'init', '-b', 'main')
        git(root, 'remote', 'add', 'gitee', url)
        refs = git(root, 'ls-remote', 'gitee', 'refs/heads/main')
        if refs:
            git(root, 'fetch', '--quiet', 'gitee', 'refs/heads/main')
            git(root, 'checkout', '-B', 'main', 'FETCH_HEAD')
            marker = json.loads((root / 'BACKUP-OWNERSHIP.json').read_text(encoding='utf-8'))
            if marker != {'kind': MARKER, 'source': source_identity}:
                raise RuntimeError('Artifact target ownership marker does not match')
        elif git(root, 'ls-remote', '--refs', 'gitee'):
            raise RuntimeError('Nonempty artifact target has no owned main branch')
        objects = []
        for oid, size in desired:
            objects.append(split_object(common / 'lfs' / 'objects' / oid[:2] / oid[2:4] / oid,
                                        root, oid, size))
        print('Source objects hash-verified and split:', len(objects), flush=True)
        manifest = {'format': MARKER, 'source': source_identity, 'objects': objects,
                    'files': [{'name': name, 'sha256': oid} for name, oid in aliases]}
        (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
        (root / 'BACKUP-OWNERSHIP.json').write_text(json.dumps({'kind': MARKER, 'source': source_identity}) + '\n', encoding='utf-8')
        shutil.copyfile(pathlib.Path(__file__).with_name('restore_private_artifacts.py'), root / 'restore.py')
        (root / 'README.md').write_text('# 私有交接包备份\n\n完整字节以 512 KiB 分卷保存，不使用 Git LFS。\n'
            '克隆本私有仓库后运行：`python restore.py --output E:/software/EAAPI-Restored`\n'
            '输出 `<SHA256>.zip`；原文件名对应关系见 manifest.json 的 files。\n'
            '还原时逐卷和完整文件均校验 SHA-256；包含凭据的私包请保持私有。\n', encoding='utf-8')

        def publish(paths, message):
            git(root, 'add', '--', *paths)
            if not git(root, 'diff', '--cached', '--name-only'):
                return
            current = api('repos/' + owner + '/' + target_path)
            if not current or current.get('id') != metadata['id'] or current.get('private') is not True or current.get('owner', {}).get('login', '').casefold() != owner.casefold():
                raise RuntimeError('Artifact privacy or ownership changed before push')
            git(root, '-c', 'user.name=Private artifact backup', '-c', 'user.email=backup@users.noreply.github.com',
                'commit', '--quiet', '-m', message)
            git(root, 'push', '--quiet', 'gitee', 'main')

        # Small resumable pushes avoid a single large HTTP pack. Publish the
        # manifest last, so it never advertises objects whose parts are missing.
        publish(['BACKUP-OWNERSHIP.json'], 'Initialize owned private artifact archive')
        tree = api('repos/' + owner + '/' + target_path + '/git/trees/main?recursive=1')
        stored = {entry['path']: entry['sha'] for entry in tree.get('tree', []) if entry['type'] == 'blob'}
        for item in objects:
            for index in range(len(item['parts'])):
                print('Uploading private artifact part', index + 1, 'of', len(item['parts']), flush=True)
                part = 'objects/' + item['sha256'] + '/chunks-%d/part-%04d' % (item['chunk_size'], index)
                content = (root / part).read_bytes()
                blob_sha = hashlib.sha1(('blob %d\0' % len(content)).encode() + content).hexdigest()
                if stored.get(part) == blob_sha:
                    continue
                if part in stored:
                    raise RuntimeError('Existing artifact part does not match expected bytes')
                current = api('repos/' + owner + '/' + target_path)
                if not current or current.get('id') != metadata['id'] or current.get('private') is not True or current.get('owner', {}).get('login', '').casefold() != owner.casefold():
                    raise RuntimeError('Artifact target privacy or identity changed')
                result = api('repos/' + owner + '/' + target_path + '/contents/' + part,
                             {'content': base64.b64encode(content).decode(),
                              'message': 'Store private artifact part', 'branch': 'main'})
                if result.get('content', {}).get('sha') != blob_sha:
                    raise RuntimeError('Uploaded artifact part identity mismatch')
        # Incorporate API commits without touching the generated workspace files.
        git(root, 'fetch', '--quiet', 'gitee', 'refs/heads/main')
        git(root, 'update-ref', 'refs/heads/main', 'FETCH_HEAD')
        git(root, 'read-tree', 'HEAD')
        publish(['manifest.json', 'restore.py', 'README.md'], 'Publish complete private artifact manifest')
        print('Private chunks and complete manifest pushed to Gitee', flush=True)
        expected = git(root, 'rev-parse', 'HEAD')
        if git(root, 'ls-remote', 'gitee', 'refs/heads/main').split()[0] != expected:
            raise RuntimeError('Artifact remote reference mismatch')
        # Read bytes back from Gitee into a new repository, then restore all ZIPs.
        verify = pathlib.Path(temporary) / 'readback'
        verify.mkdir()
        print('Cloning Gitee backup for restore verification', flush=True)
        git(verify, 'clone', '--quiet', '--single-branch', '--branch', 'main', url, '.')
        if git(verify, 'rev-parse', 'HEAD') != expected or json.loads((verify / 'manifest.json').read_text(encoding='utf-8')) != manifest:
            raise RuntimeError('Artifact readback does not match source manifest')
        from restore_private_artifacts import restore
        count = restore(verify, pathlib.Path(temporary) / 'restored')
        if count != len(desired):
            raise RuntimeError('Artifact restored object count mismatch')
        print('Private artifact objects restored from Gitee and SHA-256 verified:', count)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', required=True)
    parser.add_argument('--repository', required=True)
    parser.add_argument('--target', required=True)
    args = parser.parse_args()
    backup(args.directory, args.repository, os.environ['OWNER'], args.target)
