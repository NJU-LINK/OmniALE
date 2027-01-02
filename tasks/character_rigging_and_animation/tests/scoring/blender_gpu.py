"""Configure Cycles for independent Blender renders."""
import json
import os
from pathlib import Path
import sys

import bpy
import _cycles
from bpy.app.handlers import persistent

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cycles_device import select_device


def configure_gpu():
    """Prefer a live GPU while preserving the explicit CPU and CUDA overrides."""
    mode = {'1': 'cpu', '0': 'cuda'}.get(os.environ.get('OMNIALE_ALLOW_CPU_RENDER'), 'auto')
    try:
        backend, active = select_device(bpy, mode, _cycles.set_device_override)
    except RuntimeError as exc:
        if mode == 'cuda':
            raise RuntimeError(f'CPU fallback is disabled. CUDA initialization failed: {exc}') from exc
        raise
    target = 'GPU' if active else 'CPU'
    for scene in bpy.data.scenes:
        scene.cycles.device = target
    devices = [{'name': d.name, 'type': d.type, 'id': d.id} for d in active]
    return {'device': target, 'backend': backend, 'devices': devices, 'cpu_fallback': not active}


@persistent
def enforce_gpu(*_args):
    configure_gpu()


def install():
    metadata = configure_gpu()
    for handlers in (bpy.app.handlers.load_post, bpy.app.handlers.render_pre):
        if enforce_gpu not in handlers:
            handlers.append(enforce_gpu)
    print('BERRY_GPU ' + json.dumps(metadata), flush=True)
    return metadata


if __name__ == '__main__':
    install()
