"""Align the Gitee landing branch after its code refs have been mirrored."""
import argparse
import json
import os
import urllib.parse
import urllib.request

from mirror_refs import Mirror


def api(path, values=None):
    request = urllib.request.Request('https://gitee.com/api/v5/' + path,
        headers={'Authorization': 'token ' + os.environ['GITEE_TOKEN']},
        data=None if values is None else urllib.parse.urlencode(values).encode(),
        method='GET' if values is None else 'PATCH')
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def align(directory, owner, target, private):
    git = Mirror(directory).git
    prefix = 'refs/remotes/origin/'
    source = git('symbolic-ref', prefix + 'HEAD').decode().strip()
    if not source.startswith(prefix) or source == prefix + 'HEAD':
        raise RuntimeError('Unable to resolve source default branch')
    branch = source[len(prefix):]
    if not git('ls-remote', '--refs', 'gitee', 'refs/heads/' + branch).strip():
        raise RuntimeError('Source default branch is not yet mirrored')
    path = 'repos/' + owner + '/' + target
    metadata = api(path)
    visibility = metadata.get('private')
    if type(visibility) is not bool or (private and visibility is not True) or metadata.get('owner', {}).get('login', '').casefold() != owner.casefold():
        raise RuntimeError('Target visibility or owner mismatch')
    if metadata.get('default_branch') != branch:
        # Gitee requires the current display name even for a branch-only PATCH.
        api(path, {'name': metadata['name'], 'default_branch': branch})
    verified = api(path)
    if verified.get('default_branch') != branch or verified.get('id') != metadata['id'] or verified.get('private') is not visibility or verified.get('owner', {}).get('login', '').casefold() != owner.casefold():
        raise RuntimeError('Default branch API readback failed')
    head = git('ls-remote', '--symref', 'gitee', 'HEAD').decode().splitlines()
    if 'ref: refs/heads/' + branch + '\tHEAD' not in head:
        raise RuntimeError('Default branch Git HEAD readback failed')
    print('Source and target default branches verified')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', required=True)
    parser.add_argument('--target', required=True)
    parser.add_argument('--private', action='store_true')
    args = parser.parse_args()
    align(args.directory, os.environ['OWNER'], args.target, args.private)
