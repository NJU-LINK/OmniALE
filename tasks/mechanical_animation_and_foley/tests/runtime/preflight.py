"""Check the offline toolchain before any submission code runs."""
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy
from PIL import Image


def check(*args):
    return subprocess.check_output(args, text=True, timeout=30).strip()


if __name__ == '__main__':
    if os.getuid() == 0 or Path('/var/run/docker.sock').exists():
        raise RuntimeError('Expected an unprivileged worker')
    modules = Path('/opt/remotion-runtime/node_modules')
    package = json.loads(Path('/manifest.json').read_text())
    for key in ('dependencies', 'devDependencies'):
        for name, version in package[key].items():
            if json.loads((modules/name/'package.json').read_text())['version'] != version:
                raise RuntimeError('Unexpected installed version: ' + name)
    check('node', '-e', "require('/opt/remotion-runtime/node_modules/@remotion/bundler'); if(!global.WebSocket) process.exit(1)")
    print(json.dumps(dict(node=check('node', '--version'), chrome=check(sys.argv[1], '--version'),
                          remotion=package['dependencies']['remotion'], numpy=numpy.__version__,
                          ffmpeg=check('ffmpeg', '-version').splitlines()[0], status='runtime_ready')))
