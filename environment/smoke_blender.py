"""Check that the task desktop can play, save, and reopen a Blender scene."""
import argparse
import base64
from hashlib import file_digest
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

from desktop_mcp import tool_call


MONITOR = '''
import bpy
import json
from pathlib import Path

report = Path(__file__).with_name('blender-state.json')

def poll_scene():
    manager = bpy.context.window_manager
    if manager.windows:
        window = manager.windows[0]
        scene = window.scene
        temporary = report.with_suffix('.tmp')
        temporary.write_text(json.dumps({
            'playing': window.screen.is_animation_playing,
            'frame': scene.frame_current,
            'objects': len(scene.objects),
            'project': bpy.data.filepath,
        }))
        temporary.replace(report)
    return 0.1

bpy.app.timers.register(poll_scene, first_interval=0.1)
'''


def sha256(path):
    with path.open('rb') as source:
        return file_digest(source, 'sha256').hexdigest()


def await_state(process, description, observe, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f'Blender exited during {description} with code {process.returncode}')
        value = observe()
        if value:
            return value
        time.sleep(0.1)
    raise TimeoutError(f'Timed out waiting for {description}. See blender-gui.log.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if os.environ.get('OMNIALE_DESKTOP_ACTIVE') != '1':
        parser.error('Start the command via desktop.sh')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    project = output / 'probe.blend'
    shutil.copyfile(args.project, project)
    monitor = output / 'blender-monitor.py'
    monitor.write_text(MONITOR, encoding='utf-8')
    state_path = output / 'blender-state.json'
    old_stamp = project.stat().st_mtime_ns
    source_hash = sha256(project)

    def state():
        if state_path.exists():
            return json.loads(state_path.read_text(encoding='utf-8'))
        return {}

    with (output / 'blender-gui.log').open('wb') as log:
        blender = subprocess.Popen(['blender', '--disable-autoexec', '-t', '2', '-M',
                                    str(project), '--python', str(monitor)], stdout=log, stderr=subprocess.STDOUT)
        try:
            opened = await_state(blender, 'project opening', lambda: state().get('project') == str(project) and state(), 30)
            if not opened['objects']:
                raise ValueError('Expected a nonempty project')
            windows = subprocess.check_output(['xdotool', 'search', '--sync', '--onlyvisible', '--class', 'blender'],
                                              text=True, timeout=10).splitlines()
            subprocess.run(['xdotool', 'windowactivate', '--sync', windows[-1]], check=True, timeout=5)
            subprocess.run(['xdotool', 'mousemove', '960', '440'], check=True, timeout=4)
            tool_call('key', {'keys': ['space']})
            def advancing_state():
                current = state()
                if current.get('playing') and current['frame'] != opened['frame']:
                    return current
            playing = await_state(blender, 'timeline playback and frame advance', advancing_state)
            tool_call('key', {'keys': ['space']})
            stopped = await_state(blender, 'timeline pause', lambda: not state()['playing'] and state())
            shot = tool_call('screenshot', {})
            png = base64.b64decode(next(item['data'] for item in shot['content'] if item['type'] == 'image'), validate=True)
            if not png.startswith(b'\x89PNG\r\n\x1a\n'):
                raise RuntimeError('Desktop tool did not return PNG')
            (output / 'blender-desktop.png').write_bytes(png)
            tool_call('key', {'keys': ['ctrl', 's']})
            await_state(blender, 'Ctrl+S write', lambda: project.stat().st_mtime_ns != old_stamp)
        finally:
            blender.terminate()
            try:
                blender.wait(timeout=6)
            except subprocess.TimeoutExpired:
                blender.kill()
                blender.wait(timeout=6)
    reopened = subprocess.check_output(['blender', '-b', '--disable-autoexec', '-t', '2', str(project),
        '--python-exit-code', '4', '--python-expr', 'import bpy,json; s=bpy.context.scene; print("OMNIALE_REOPEN",json.dumps({"frame":s.frame_current,"objects":len(s.objects)}))'],
        text=True, timeout=30)
    record = json.loads(next(line.split(' ', 1)[1] for line in reopened.splitlines() if line.startswith('OMNIALE_REOPEN ')))
    if record['objects'] != opened['objects'] or record['frame'] != stopped['frame']:
        raise RuntimeError(f'Reopened project differs from the saved state: {record}')
    result = {'passed': True, 'opened': opened, 'playing': playing, 'saved': stopped,
              'reopened': record, 'original_sha256': source_hash, 'saved_sha256': sha256(project)}
    (output / 'blender-gui-result.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
