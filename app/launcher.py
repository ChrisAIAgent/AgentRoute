"""Entry point for the embedded Windows runtime."""
import argparse
from pathlib import Path
import sqlite3
import threading
import time
import webbrowser

import uvicorn

from app.config import DATABASE_URL
from app.services.maintenance import Maintenance


def main():
    parser = argparse.ArgumentParser(description='ChrisDispatch local launcher')
    parser.add_argument('--port', type=int, default=18000)
    parser.add_argument('--no-browser', action='store_true')
    maintenance = parser.add_mutually_exclusive_group()
    maintenance.add_argument('--list-backups', action='store_true')
    maintenance.add_argument('--restore', metavar='SNAPSHOT_NAME')
    args = parser.parse_args()
    if args.restore or args.list_backups:
        database = DATABASE_URL.removeprefix('sqlite:///')
        if database == DATABASE_URL or database == ':memory:':
            parser.error('File-backed SQLite is required.')
        storage = Maintenance(Path(database).resolve())
        if args.list_backups:
            for path in storage.snapshots():
                print(path.name)
        else:
            try:
                rescue = storage.restore(args.restore)
            except (RuntimeError, ValueError, OSError, sqlite3.Error) as exc:
                parser.exit(1, f'{exc}\n')
            print('数据库已恢复。' + (f' 恢复前副本：{rescue.name}' if rescue else ''))
        return

    server = uvicorn.Server(uvicorn.Config('app.main:app', host='127.0.0.1', port=args.port))
    if not args.no_browser:
        def open_when_ready():
            while not server.started and not server.should_exit:
                time.sleep(0.1)
            if server.started:
                webbrowser.open(f'http://127.0.0.1:{args.port}/')
        threading.Thread(target=open_when_ready, daemon=True).start()
    server.run()


if __name__ == '__main__':
    main()
