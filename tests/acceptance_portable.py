"""Extract a release into a fresh folder and run the local Chrome acceptance.

Run with a host Python and an isolated headless Chrome exposing its CDP port.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from urllib.request import ProxyHandler, build_opener
from zipfile import ZipFile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('artifact', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--chrome-port', type=int, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, str(root/'scripts/make_demo.py'), str(out/'load'), '--stops', '300',
                    '--drivers', '10'], check=True)
    extracted = Path(tempfile.mkdtemp(prefix='ChrisDispatch QA '))
    with ZipFile(args.artifact) as archive:
        assert not any(n.startswith(('ChrisDispatch/data/','ChrisDispatch/Daily Data/')) for n in archive.namelist())
        assert any(n.endswith('/quickstart-images/timeline.png') for n in archive.namelist())
        archive.extractall(extracted)
    bundle = extracted/'ChrisDispatch'
    env = {**os.environ, 'HTTP_PROXY': 'http://127.0.0.1:9', 'HTTPS_PROXY': 'http://127.0.0.1:9',
           'NO_PROXY': '127.0.0.1', 'PYTHONPATH': ''}
    env.pop('CHRISDISPATCH_DATABASE_URL', None)
    system = Path(os.environ['SystemRoot'])
    env['PATH'] = os.pathsep.join([str(system/'System32'),str(system)])
    base = f'http://127.0.0.1:{args.port}'
    opener = build_opener(ProxyHandler({}))
    node = shutil.which('node')
    with (out/'server.log').open('wb') as log:
        start = time.perf_counter()
        server = subprocess.Popen([str(bundle/'启动.cmd'),'--no-browser','--port',str(args.port)],
                                  cwd=bundle, env=env, stdout=log, stderr=log,
                                  creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        try:
            for _ in range(170):
                if server.poll() is not None:
                    raise RuntimeError(f'Launcher exited with {server.returncode}')
                try:
                    with opener.open(base+'/api/health',timeout=.5) as response:
                        health = json.load(response)
                    break
                except OSError:
                    time.sleep(.05)
            else:
                raise RuntimeError('Launcher health timed out')
            cold = round((time.perf_counter()-start)*1000)
            assert health['solver_version'] == '9.15.6755'
            print(f'Cold startup: {cold} ms',flush=True)
            result = {'cold_ms':cold,'artifact_bytes':args.artifact.stat().st_size,
                      'sha256':sha256(args.artifact.read_bytes()).hexdigest(),'health':health}
            (out/'release.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
            subprocess.run([node,str(root/'tests/acceptance_gate5.mjs'),base,str(args.chrome_port),
                            str(bundle/'demo'),str(out/'load'),str(out/'chrome')],check=True,timeout=130)
            with opener.open(base+'/api/maintenance/diagnostics') as response:
                (out/'diagnostic.zip').write_bytes(response.read())
            assert len(list((bundle/'data/backup').glob('snapshot-*.db'))) == 2
        finally:
            if server.poll() is None:
                try:
                    server.send_signal(signal.CTRL_BREAK_EVENT)
                    server.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],capture_output=True,check=False)


if __name__ == '__main__':
    main()
