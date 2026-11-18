"""Build a clean Windows x64 ZIP from a checked runtime and an offline wheelhouse."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PYTHON_SHA256 = '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3'
LAUNCHER = r"""@echo off
setlocal
pushd "%~dp0"
if errorlevel 1 exit /b 1
"%~dp0runtime\python.exe" -X utf8 -m app.launcher %*
set "DISPATCH_EXIT=%ERRORLEVEL%"
popd
if not "%DISPATCH_EXIT%"=="0" pause
exit /b %DISPATCH_EXIT%
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--runtime', type=Path, required=True, help='Python 3.12.10 Windows x64 embeddable ZIP')
    parser.add_argument('--wheels', type=Path, required=True, help='CPython 3.12 Windows x64 runtime wheels')
    parser.add_argument('--out', type=Path, required=True, help='new directory for the release')
    args = parser.parse_args()
    if sha256(args.runtime.read_bytes()).hexdigest() != PYTHON_SHA256:
        parser.error('Python runtime SHA256 mismatch')
    if not (ROOT / 'web/dist/index.html').is_file():
        parser.error('Run npm run build --prefix web first.')
    wheel_paths = sorted(args.wheels.glob('*.whl'))
    if not wheel_paths:
        parser.error('No wheels found')
    if args.out.exists():
        parser.error('Use a new --out directory.')
    args.out.mkdir(parents=True)
    bundle = args.out / 'ChrisDispatch'
    runtime = bundle / 'runtime'
    with ZipFile(args.runtime) as archive:
        archive.extractall(runtime)
    (runtime / 'python312._pth').write_text('python312.zip\n.\nsite-packages\n..\nimport site\n', encoding='ascii')
    # pip runs on the build machine; the ZIP never calls pip or downloads wheels.
    subprocess.run([sys.executable, '-m', 'pip', 'install', '--no-index', '--find-links', str(args.wheels.resolve()),
                    '--platform', 'win_amd64', '--python-version', '3.12', '--only-binary=:all:', '--no-compile',
                    '--target', str(runtime / 'site-packages'), '-r', str(ROOT / 'scripts/portable-requirements.txt')],
                   check=True)
    for directory in ('app', 'migrations', 'web/dist'):
        shutil.copytree(ROOT / directory, bundle / directory, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for name in ('alembic.ini', 'dispatch.py'):
        shutil.copy2(ROOT / name, bundle / name)
    shutil.copy2(ROOT / 'docs/快速上手.md', bundle / '快速上手.md')
    if (ROOT / 'docs/quickstart-images').exists():
        shutil.copytree(ROOT / 'docs/quickstart-images', bundle / 'quickstart-images')
    (bundle / '启动.cmd').write_text(LAUNCHER, encoding='ascii', newline='\r\n')
    (bundle / 'dispatch.cmd').write_text('@echo off\n"%~dp0runtime\\python.exe" -X utf8 "%~dp0dispatch.py" %*\n',
                                         encoding='ascii', newline='\r\n')
    (bundle / 'build-manifest.json').write_text(json.dumps({
        'python': '3.12.10', 'python_sha256': PYTHON_SHA256,
        'wheels': {path.name: sha256(path.read_bytes()).hexdigest() for path in wheel_paths},
    }, indent=2), encoding='utf-8')
    subprocess.run([str((runtime / 'python.exe').resolve()), '-X', 'utf8', '-c',
                    'from ortools.constraint_solver import pywrapcp; from app.main import app; print(app.title)'],
                   cwd=bundle, check=True)
    subprocess.run([str((runtime / 'python.exe').resolve()), '-X', 'utf8', str(ROOT / 'scripts/make_demo.py'),
                    str((bundle / 'demo').resolve())], check=True)
    archive = shutil.make_archive(str(args.out / 'ChrisDispatch-win-x64'), 'zip', args.out, bundle.name)
    print(f'{archive}: {Path(archive).stat().st_size:,} bytes')


if __name__ == '__main__':
    main()
