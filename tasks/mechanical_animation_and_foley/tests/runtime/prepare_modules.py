"""Install the locked Linux Node dependency tree before going offline."""
import argparse
from pathlib import Path
import os
import shutil
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    dest = args.destination.absolute()
    if dest.exists() or dest.is_symlink():
        parser.error('Use an unused destination or point OMNIALE_REMOTION_MODULES at the existing installation')
    starter = Path(__file__).resolve().parents[2] / 'environment/materials/starter'
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        for name in ('package.json', 'package-lock.json'):
            shutil.copyfile(starter / name, Path(tmp) / name)
        subprocess.run(['docker', 'run', '--rm', '--user', f'{os.getuid()}:{os.getgid()}',
                        '--cap-drop=ALL', '--security-opt=no-new-privileges', '--env', 'HOME=/tmp',
                        '--volume', f'{tmp}:/install', '--workdir', '/install', '--entrypoint', 'npm',
                        'omniale:v1.0', 'ci', '--include=dev', '--include=optional', '--no-audit', '--no-fund'], check=True)
        (Path(tmp) / 'node_modules').rename(dest)


if __name__ == '__main__':
    main()
