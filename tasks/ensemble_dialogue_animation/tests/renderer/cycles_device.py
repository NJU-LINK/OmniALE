"""Select a live Cycles device for this task's isolated Blender process."""

BACKENDS = ('CUDA', 'OPTIX', 'HIP', 'METAL', 'ONEAPI')
DISCOVERY_ERRORS = (AttributeError, ImportError, KeyError, OSError, RuntimeError, TypeError, ValueError)


def select_device(bpy, mode='auto', override=None):
    """Keep explicit CPU and strict CUDA modes. Auto may use any supported GPU."""
    mode = mode.lower()
    if mode not in ('auto', 'cpu', 'cuda'):
        raise ValueError(f'Unknown Cycles device mode: {mode}')
    if mode != 'cpu':
        try:
            prefs = bpy.context.preferences.addons['cycles'].preferences
            # Blender 5.2 stores old devices in preferences even after disconnection.
            # Ask for currently attached devices, once per backend, before enabling one.
            live = getattr(type(prefs), 'get_devices_for_type', None)
            if live is None:
                prefs.refresh_devices()
        except DISCOVERY_ERRORS as exc:
            if mode == 'cuda':
                raise RuntimeError('CUDA initialization failed') from exc
        else:
            for backend in (('CUDA',) if mode == 'cuda' else BACKENDS):
                try:
                    devices = prefs.get_devices_for_type(backend) if live else prefs.devices
                    selected = [d for d in devices if d.type == backend]
                    if not selected:
                        continue
                    prefs.compute_device_type = backend
                    for device in devices:
                        device.use = device.type == backend
                    if override is not None and not override(backend):
                        continue
                    return backend, selected
                except DISCOVERY_ERRORS as exc:
                    if mode == 'cuda':
                        raise RuntimeError('CUDA initialization failed') from exc
    if mode == 'cuda':
        raise RuntimeError('No CUDA devices found')
    if override is not None and not override('CPU'):
        raise RuntimeError('Cycles rejected the CPU device override')
    return 'CPU', []


def configure_cycles(bpy, scene, mode='auto'):
    backend, _ = select_device(bpy, mode)
    scene.cycles.device = 'CPU' if backend == 'CPU' else 'GPU'
    if backend != 'CPU':
        # Evidence renders alternate normal and hidden objects.
        scene.render.use_persistent_data = False
    return backend
