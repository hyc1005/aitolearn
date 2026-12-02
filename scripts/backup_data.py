"""Offline backup and restore for a stopped workbench.

Usage: python -m scripts.backup_data create DATA_DIR ARCHIVE
       python -m scripts.backup_data restore ARCHIVE NEW_DATA_DIR
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import zipfile


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def referenced_files(conn):
    """Find the persisted source and preview paths used by imports and materials."""
    def collect(value, key=''):
        if isinstance(value, dict):
            for child_key, child in value.items():
                if child_key == 'previews' and isinstance(child, dict):
                    for preview in child.values():
                        if isinstance(preview, str):
                            yield preview
                else:
                    yield from collect(child, child_key)
        elif isinstance(value, list):
            for child in value:
                yield from collect(child, key)
        elif key == 'path' and isinstance(value, str) and value:
            yield value
    for row in conn.execute("SELECT data FROM records WHERE kind IN ('material', 'import')"):
        yield from collect(json.loads(row[0]))


def check_references(conn, root):
    for name in referenced_files(conn):
        path = Path(name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f'找不到数据目录中的关联文件: {name}')
        if path.relative_to(root).parts[0] not in ('files', 'previews'):
            raise ValueError(f'关联文件不在备份范围内: {name}')


def create(source, archive):
    source, archive = source.resolve(strict=True), archive.resolve()
    database = source / 'aitolearn.sqlite3'
    if not database.is_file():
        raise ValueError('数据目录中没有数据库')
    if archive.exists() or archive.is_relative_to(source):
        raise ValueError('备份文件必须是数据目录外尚不存在的路径')
    with tempfile.TemporaryDirectory() as temporary:
        snapshot = Path(temporary) / 'aitolearn.sqlite3'
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as src, closing(sqlite3.connect(snapshot)) as dst:
            src.backup(dst)
            if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('数据库完整性检查失败')
            check_references(dst, source)
        files = {'aitolearn.sqlite3': snapshot}
        for directory in ('files', 'previews'):
            root = source / directory
            if root.exists():
                for path in root.rglob('*'):
                    if path.is_symlink():
                        raise ValueError('业务文件中存在符号链接，请先检查数据目录')
                    if path.is_file():
                        files[path.relative_to(source).as_posix()] = path
        manifest = {'version': 1, 'source_root': str(source), 'files': {name: digest(path) for name, path in files.items()}}
        with archive.open('xb') as raw:
            with zipfile.ZipFile(raw, 'w', compression=zipfile.ZIP_DEFLATED) as output:
                output.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False))
                for name, path in files.items():
                    output.write(path, name)
    return archive


def relocate(value, old, new):
    if isinstance(value, dict):
        return {key: relocate(item, old, new) for key, item in value.items()}
    if isinstance(value, list):
        return [relocate(item, old, new) for item in value]
    if isinstance(value, str):
        try:
            path = Path(value)
            if path.is_absolute() and path.is_relative_to(old):
                return str(new / path.relative_to(old))
        except (ValueError, OSError):
            pass
    return value


def restore(archive, target):
    archive, target = archive.resolve(strict=True), target.resolve()
    if target.exists():
        raise ValueError('恢复目标必须是不存在的新目录')
    with zipfile.ZipFile(archive) as source:
        manifest = json.loads(source.read('manifest.json'))
        if manifest.get('version') != 1 or 'aitolearn.sqlite3' not in manifest.get('files', {}):
            raise ValueError('备份格式无效')
        names = list(manifest['files'])
        if len(source.namelist()) != len(names) + 1 or set(source.namelist()) != set(names) | {'manifest.json'}:
            raise ValueError('备份文件清单无效')
        for name in names:
            path = Path(name)
            if path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name:
                raise ValueError('备份包含无效路径')
        target.mkdir(parents=True)
        for name in names:
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.open(name) as src, path.open('xb') as dst:
                while chunk := src.read(1024 * 1024):
                    dst.write(chunk)
            if digest(path) != manifest['files'][name]:
                raise ValueError(f'备份校验失败: {name}')
    old = Path(manifest['source_root'])
    with closing(sqlite3.connect(target / 'aitolearn.sqlite3')) as conn, conn:
        if conn.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('恢复后的数据库完整性检查失败')
        rows = conn.execute('SELECT kind,id,data FROM records').fetchall()
        for kind, key, data in rows:
            parsed = json.loads(data)
            updated = relocate(parsed, old, target)
            if updated != parsed:
                conn.execute('UPDATE records SET data=? WHERE kind=? AND id=?',
                             (json.dumps(updated, ensure_ascii=False), kind, key))
        check_references(conn, target)
    return target


def main():
    parser = argparse.ArgumentParser(description='停止工作台后备份，或恢复到新的独立目录')
    parser.add_argument('action', choices=('create', 'restore'))
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    print(create(args.source, args.destination) if args.action == 'create' else restore(args.source, args.destination))


if __name__ == '__main__':
    main()
