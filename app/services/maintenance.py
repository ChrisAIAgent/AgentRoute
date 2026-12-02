"""Local database snapshots and shareable diagnostics."""
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib.metadata import version
from io import BytesIO
import json
import logging
from logging.handlers import TimedRotatingFileHandler
import os
from pathlib import Path
import sqlite3
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from app.errors import AppError

log = logging.getLogger('chrisdispatch')


def database_path(engine):
    name = engine.url.database
    return Path(name).resolve() if engine.url.get_backend_name() == 'sqlite' and name and name != ':memory:' else None


@contextmanager
def database_lease(path):
    """Exclude offline restores while any cooperating process owns this database."""
    guard = path.with_name(path.name + '.lock')
    with guard.open('a+b') as lock:
        lock.seek(0)
        if os.name == 'nt':
            import msvcrt
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError('数据库正在使用；请关闭运行窗口后再试。') from exc
        else:
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError('数据库正在使用；请关闭运行窗口后再试。') from exc
        yield


def copy_database(source, destination):
    """SQLite's online backup includes committed changes that are still in WAL."""
    from contextlib import closing
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True, timeout=5)) as src:
        with closing(sqlite3.connect(destination, timeout=5)) as dst:
            src.backup(dst)


class Maintenance:
    def __init__(self, database):
        self.database = database
        root = database.parent
        self.backups = root / 'backup'
        logs = root / 'logs'
        if database.name != 'app.db':
            self.backups /= database.name
            logs /= database.name
        self.log_file = logs / 'app.log'

    @contextmanager
    def logging(self):
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        handler = TimedRotatingFileHandler(self.log_file, when='midnight', backupCount=7, encoding='utf-8')
        handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        try:
            yield
        finally:
            log.removeHandler(handler)
            handler.close()

    def clean_shots(self, sessions):
        from app.services.shots import cleanup
        folder = self.database.parent / 'shots'
        if folder.is_dir():
            try:
                with sessions() as db:
                    cleanup(db, folder)
            except Exception:
                log.warning('Audit shot cleanup failed', exc_info=True)

    def snapshots(self):
        return sorted(self.backups.glob('snapshot-*.db'), reverse=True)

    def snapshot(self, prefix='snapshot'):
        self.backups.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        path = self.backups / f'{prefix}-{stamp}-{uuid4().hex[:8]}.db'
        pending = path.with_suffix('.tmp')
        try:
            copy_database(self.database, pending)
            pending.replace(path)
        except (sqlite3.Error, OSError) as exc:
            log.error('sqlite backup failed (%s)', type(exc).__name__)
            raise AppError(503, 'E_BACKUP_FAILED', '创建求解前备份失败，请检查数据目录空间和写入权限') from exc
        finally:
            pending.unlink(missing_ok=True)
        if prefix == 'snapshot':
            for old in self.snapshots()[10:]:
                try:
                    old.unlink()
                except OSError as exc:
                    log.warning('old backup retention could not complete (%s)', type(exc).__name__)
        return path

    def restore(self, name):
        from contextlib import closing
        with database_lease(self.database):
            matches = [path for path in self.snapshots() if path.name == name]
            if len(matches) != 1:
                raise ValueError('未找到指定的自动快照。')
            source = matches[0]
            with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as db:
                if db.execute('PRAGMA quick_check').fetchone() != ('ok',):
                    raise ValueError('快照完整性校验未通过。')
                if not db.execute("SELECT 1 FROM sqlite_master WHERE name='alembic_version'").fetchone():
                    raise ValueError('文件不是 ChrisDispatch 数据库。')
            rescue = self.snapshot(prefix='before-restore') if self.database.exists() else None
            copy_database(source, self.database)
            return rescue

    def diagnostic(self, app_version):
        tail = deque(maxlen=200)
        rotated = sorted(self.log_file.parent.glob('app.log.*'))
        for path in [*rotated, self.log_file]:
            try:
                with path.open(encoding='utf-8', errors='replace') as stream:
                    tail.extend(stream)
            except FileNotFoundError:
                continue
        payload = BytesIO()
        with ZipFile(payload, 'w', compression=ZIP_DEFLATED) as archive:
            archive.writestr('versions.json', json.dumps({'app': app_version, 'ortools': version('ortools')}, indent=2))
            archive.writestr('app.log', ''.join(tail))
        return payload.getvalue()
