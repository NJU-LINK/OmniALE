"""Check the ALE tool list against real X11 events received through MCP stdio."""
import base64
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time

from smoke_agent_gui import Desktop


EXPECTED = set('screenshot click type key key_down key_up hold_key mouse_move mouse_down mouse_up drag scroll wait cursor_position'.split())


def run_with_window(root):
    capture_file = root / 'events.log'
    with capture_file.open('wb') as log:
        events = subprocess.Popen(['stdbuf', '-oL', 'xev', '-name', 'OmniALE tool verification',
                                   '-geometry', '1050x720+300+155'], stdout=log, stderr=subprocess.DEVNULL)
        try:
            window = subprocess.check_output(['xdotool', 'search', '--sync', '--onlyvisible',
                                              '--name', '^OmniALE tool verification$'], timeout=10).splitlines()[-1]
            subprocess.run(['xdotool', 'windowactivate', '--sync', window], check=True, timeout=5)
            with Desktop() as desktop:
                actual = {entry['name'] for entry in desktop.request('tools/list')['tools']}
                assert actual == EXPECTED, sorted(actual)
                screenshot = root / 'desktop.png'
                shot = desktop.call('screenshot', save_path=str(screenshot))
                image = next(item for item in shot['content'] if item['type'] == 'image')
                assert base64.b64decode(image['data'], validate=True) == screenshot.read_bytes()
                assert screenshot.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
                desktop.call('mouse_move', coordinate=[500, 500])
                assert desktop.call('cursor_position')['content'][0]['text'] == 'Cursor at [500, 500]'
                desktop.call('click', coordinate=[510, 510], button='right')
                desktop.call('mouse_down', button='left')
                desktop.call('mouse_move', coordinate=[540, 540])
                desktop.call('mouse_up', button='left')
                desktop.call('drag', start_coordinate=[550, 550], coordinate=[590, 570])
                desktop.call('scroll', direction='down', amount=2, coordinate=[580, 540])
                desktop.call('key', keys=['b'])
                desktop.call('key_down', keys=['ctrl'])
                desktop.call('key', keys=['s'])
                desktop.call('key_up', keys=['ctrl'])
                desktop.call('hold_key', keys=['shift'], duration=0.25)
                desktop.call('type', text='OmniALE clipboard probe')
                clipboard = subprocess.check_output(['xclip', '-o', '-selection', 'clipboard'], timeout=5)
                assert clipboard == b'OmniALE clipboard probe'
                started = time.monotonic()
                desktop.call('wait', duration=0.15)
                assert time.monotonic() - started >= 0.14
                desktop.call('key_down', keys=['ctrl'])
                desktop.call('mouse_down', button='left')
            time.sleep(0.15)
        finally:
            events.terminate()
            events.wait(timeout=5)
    text = capture_file.read_text(encoding='utf-8')
    keys = re.findall(r'(KeyPress|KeyRelease) event.*?time (\d+),.*?state (0x[0-9a-f]+),.*?\(keysym [^,]+, ([^)]+)\)', text, re.S)
    assert any(kind == 'KeyPress' and name == 'b' for kind, _, _, name in keys), keys
    assert any(kind == 'KeyPress' and name == 's' and int(state, 16) & 4 for kind, _, state, name in keys), keys
    shift = [(kind, int(tick)) for kind, tick, _, name in keys if name == 'Shift_L']
    assert shift[0][0] == 'KeyPress' and shift[1][0] == 'KeyRelease' and shift[1][1] - shift[0][1] >= 225, shift
    ctrl = [kind for kind, _, _, name in keys if name == 'Control_L']
    assert ctrl == ['KeyPress', 'KeyRelease'] * 3, ctrl
    buttons = re.findall(r'(ButtonPress|ButtonRelease) event.*?button (\d+)', text, re.S)
    assert buttons.count(('ButtonPress', '1')) == buttons.count(('ButtonRelease', '1')) == 3, buttons
    assert ('ButtonPress', '3') in buttons and ('ButtonRelease', '3') in buttons, buttons
    assert buttons.count(('ButtonPress', '5')) == 2, buttons
    assert re.search(r'MotionNotify event[^\n]*\n[^\n]*\n[^\n]*state 0x100', text), text[-3000:]
    print(json.dumps({'passed': True, 'tools': sorted(actual), 'transport': 'MCP stdio',
                      'observed': ['PNG file and image block', 'cursor position', 'X11 key and mouse events',
                                   'held modifier with shortcut', 'timed key hold', 'drag motion', 'scroll',
                                   'clipboard', 'explicit wait', 'release on server exit']}, indent=2), flush=True)


if __name__ == '__main__':
    with TemporaryDirectory() as scratch:
        run_with_window(Path(scratch))
