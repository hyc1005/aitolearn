import json
from contextlib import closing
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from unittest import TestCase

from scripts import backup_data


class BackupTests(TestCase):
    def test_restore_rewrites_paths_and_preserves_original(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'source'
            (source / 'files').mkdir(parents=True)
            file = source / 'files' / 'sample.pdf'
            file.write_bytes(b'original')
            with closing(sqlite3.connect(source / 'aitolearn.sqlite3')) as conn, conn:
                conn.execute('CREATE TABLE records (kind TEXT, id TEXT, data TEXT, PRIMARY KEY(kind,id))')
                conn.execute('INSERT INTO records VALUES (?,?,?)', ('material', 'm1', json.dumps({'path': str(file), 'previews': {'原图': str(file)}})))
            archive = root / 'backup.zip'
            backup_data.create(source, archive)
            restored = root / 'restored'
            backup_data.restore(archive, restored)
            with closing(sqlite3.connect(restored / 'aitolearn.sqlite3')) as conn:
                item = json.loads(conn.execute('SELECT data FROM records').fetchone()[0])
            self.assertEqual(Path(item['path']), restored / 'files' / 'sample.pdf')
            self.assertEqual(Path(item['path']).read_bytes(), b'original')
            self.assertEqual(file.read_bytes(), b'original')
            with self.assertRaises(ValueError):
                backup_data.restore(archive, restored)

    def test_missing_source_fails_before_backup(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with closing(sqlite3.connect(root / 'aitolearn.sqlite3')) as conn, conn:
                conn.execute('CREATE TABLE records (kind TEXT, id TEXT, data TEXT)')
                conn.execute('INSERT INTO records VALUES (?,?,?)', ('material', 'm1', json.dumps({'path': str(root / 'files' / 'missing.pdf')})))
            with self.assertRaises(ValueError):
                backup_data.create(root, root.parent / ('missing-' + root.name + '.zip'))

    def test_corrupted_archive_is_rejected_without_modifying_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'source'
            source.mkdir()
            with closing(sqlite3.connect(source / 'aitolearn.sqlite3')) as conn, conn:
                conn.execute('CREATE TABLE records (kind TEXT, id TEXT, data TEXT)')
                conn.execute('INSERT INTO records VALUES (?,?,?)', ('test', '1', '{}'))
            archive = root / 'backup.zip'
            backup_data.create(source, archive)
            bad = root / 'bad.zip'
            with zipfile.ZipFile(archive) as original, zipfile.ZipFile(bad, 'w') as modified:
                for name in original.namelist():
                    data = original.read(name)
                    modified.writestr(name, b'corrupted' if name == 'aitolearn.sqlite3' else data)
            with self.assertRaises(ValueError):
                backup_data.restore(bad, root / 'restored')
            with closing(sqlite3.connect(source / 'aitolearn.sqlite3')) as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM records').fetchone()[0], 1)
