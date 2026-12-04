"""Restore and verify archived objects. No GitHub access or LFS is required."""
import argparse
import hashlib
import json
import pathlib


def restore(root, destination):
    root, destination = pathlib.Path(root), pathlib.Path(destination)
    manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    destination.mkdir(parents=True, exist_ok=True)
    for item in manifest['objects']:
        oid = item['sha256']
        if len(oid) != 64 or any(c not in '0123456789abcdef' for c in oid):
            raise ValueError('Invalid object identity')
        final = destination / (oid + '.zip')
        temporary = destination / (oid + '.zip.partial')
        if final.exists():
            raise FileExistsError('Output exists; choose a new output directory')
        digest, size = hashlib.sha256(), 0
        created = False
        try:
            with temporary.open('xb') as output:
                created = True
                for index, part in enumerate(item['parts']):
                    directory = root / 'objects' / oid
                    if 'chunk_size' in item:
                        chunk_size = item['chunk_size']
                        if type(chunk_size) is not int or chunk_size <= 0:
                            raise ValueError('Invalid chunk size')
                        directory = directory / ('chunks-%d' % chunk_size)
                    path = directory / ('part-%04d' % index)
                    chunk_hash, chunk_size = hashlib.sha256(), 0
                    with path.open('rb') as source:
                        while chunk := source.read(1024 * 1024):
                            output.write(chunk)
                            digest.update(chunk)
                            chunk_hash.update(chunk)
                            size += len(chunk)
                            chunk_size += len(chunk)
                    if chunk_size != part['size'] or chunk_hash.hexdigest() != part['sha256']:
                        raise ValueError('Part checksum mismatch')
            if size != item['size'] or digest.hexdigest() != oid:
                raise ValueError('Restored object checksum mismatch')
            temporary.rename(final)
        except Exception:
            if created:
                temporary.unlink(missing_ok=True)
            raise
    return len(manifest['objects'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    print('Restored and SHA-256 verified:', restore(pathlib.Path(__file__).parent, args.output))
