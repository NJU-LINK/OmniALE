"""MCP stdio adapter for the local task desktop."""
import base64
import json
from pathlib import Path
import re
import subprocess
import sys
import time


# ALE's public MCP grid accepts the edges 0 and 1000. A Gemini harness can
# restrict its output to 0..999 while using the same divisor of 1000.
GRID = 1000
COORDINATE = {'type': 'array', 'items': {'type': 'integer', 'minimum': 0, 'maximum': GRID},
              'minItems': 2, 'maxItems': 2, 'description': '[x,y] in ALE 0..1000 coordinates'}
BUTTON = {'enum': ['left', 'middle', 'right'], 'default': 'left'}
BUTTON_INDEX = {'left': '1', 'middle': '2', 'right': '3'}
BUTTONS = {}
HELD_KEYS = {}
DURATION = {'type': 'number', 'minimum': 0, 'maximum': 60}
KEYS = {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': 8}
KEY_ALIASES = {
    'ctrl': 'Control_L', 'control': 'Control_L', 'alt': 'Alt_L', 'shift': 'Shift_L',
    'meta': 'Super_L', 'super': 'Super_L', 'win': 'Super_L', 'cmd': 'Super_L',
    'enter': 'Return', 'return': 'Return', 'esc': 'Escape', 'escape': 'Escape',
    'backspace': 'BackSpace', 'delete': 'Delete', 'del': 'Delete', 'tab': 'Tab',
    'space': 'space', 'left': 'Left', 'right': 'Right', 'up': 'Up', 'down': 'Down',
    'home': 'Home', 'end': 'End', 'pageup': 'Page_Up', 'pagedown': 'Page_Down',
    'pgup': 'Page_Up', 'pgdn': 'Page_Down', 'insert': 'Insert',
}
TOOLS = {
    'screenshot': ('Capture a PNG of the desktop and optionally save it.', {
        'save_path': {'type': 'string', 'minLength': 1},
    }, []),
    'key': ('Press and release a key or chord. Example: ["ctrl", "s"].', {'keys': KEYS}, ['keys']),
    'key_down': ('Press keys and leave them held until key_up.', {'keys': KEYS}, ['keys']),
    'key_up': ('Release previously held keys.', {'keys': KEYS}, ['keys']),
    'hold_key': ('Press and hold a key or chord for duration seconds.', {
        'keys': KEYS, 'duration': DURATION,
    }, ['keys', 'duration']),
    'cursor_position': ('Return the cursor position in ALE 0..1000 coordinates.', {}, []),
    'mouse_move': ('Move the pointer to an ALE 0..1000 coordinate.', {'coordinate': COORDINATE}, ['coordinate']),
    'click': ('Click at an ALE 0..1000 coordinate or at the current pointer.', {
        'coordinate': COORDINATE, 'button': BUTTON,
        'clicks': {'type': 'integer', 'minimum': 1, 'maximum': 3, 'default': 1},
    }, []),
    'drag': ('Drag to an ALE 0..1000 coordinate.', {
        'coordinate': COORDINATE, 'start_coordinate': COORDINATE, 'button': BUTTON,
    }, ['coordinate']),
    'type': ('Paste UTF-8 text into the active application.', {'text': {'type': 'string', 'maxLength': 8192}}, ['text']),
    'mouse_down': ('Press a mouse button and leave it held until mouse_up.', {'button': BUTTON}, []),
    'mouse_up': ('Release a previously held mouse button.', {'button': BUTTON}, []),
    'wait': ('Wait duration seconds before the next action.', {'duration': DURATION}, ['duration']),
    'scroll': ('Scroll over an ALE 0..1000 coordinate or the current pointer.', {
        'direction': {'enum': ['up', 'down', 'left', 'right']},
        'amount': {'type': 'integer', 'minimum': 1, 'maximum': 20}, 'coordinate': COORDINATE,
    }, ['direction', 'amount']),
}

# Keep older local probes working without adding to the ALE tool list.
LOCAL_TOOLS = {
    'get_screen_size': ('Return the desktop size in pixels.', {}, []),
    'hotkey': ('Press and release an X11 chord.', {'keys': {'type': 'string', 'maxLength': 80}}, ['keys']),
}


def command(*args, data=None, capture=False):
    return subprocess.run(args, input=data, check=True, timeout=10,
                          stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).stdout


def tool_list():
    return [
        {'name': name, 'description': description,
         'inputSchema': {'type': 'object', 'properties': props, 'required': required, 'additionalProperties': False}}
        for name, (description, props, required) in TOOLS.items()
    ]


def integer(values, name, smallest, largest):
    value = values.get(name)
    if type(value) is not int or not smallest <= value <= largest:
        raise ValueError(f'{name} must be an integer between {smallest} and {largest}')
    return str(value)


def screen_size():
    return tuple(map(int, command('xdotool', 'getdisplaygeometry', capture=True).split()))


def coordinate_pixels(coordinate, dimensions):
    if not isinstance(coordinate, list) or len(coordinate) != 2:
        raise ValueError('Expected coordinate [x, y]')
    return [min(int(integer({'axis': axis}, 'axis', 0, GRID)) * bound // GRID, bound - 1)
            for axis, bound in zip(coordinate, dimensions)]


def position_args(coordinate, dimensions):
    return ('mousemove', *map(str, coordinate_pixels(coordinate, dimensions)))


def text_result(value, structured=None):
    result = {'content': [{'type': 'text', 'text': value}]}
    if structured is not None:
        result['structuredContent'] = structured
    return result


def duration(value):
    if type(value) not in (int, float) or not 0 <= value <= 60:
        raise ValueError('Expected duration between 0 and 60 seconds')
    return value


def keysyms(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 8:
        raise ValueError('Expected 1 to 8 keys')
    result = []
    for key in values:
        if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_]{1,40}', key):
            raise ValueError('Expected an X11 key or common alias such as ctrl or enter')
        key = KEY_ALIASES.get(key.lower(), key)
        if key not in result:
            result.append(key)
    return result


def press_keys(keys):
    for key in keys:
        if key not in HELD_KEYS:
            command('xdotool', 'keydown', key)
            HELD_KEYS[key] = None


def release_keys(keys):
    for key in reversed(list(keys)):
        command('xdotool', 'keyup', key)
        HELD_KEYS.pop(key, None)


def cursor_pixels():
    raw = command('xdotool', 'getmouselocation', '--shell', capture=True).decode()
    location = dict(line.split('=', 1) for line in raw.splitlines())
    return [int(location[axis]) for axis in ('X', 'Y')]


def button_value(values):
    name = values.get('button', 'left')
    if not isinstance(name, str) or name not in BUTTON_INDEX:
        raise ValueError('Expected left, middle or right mouse button')
    return name, BUTTON_INDEX[name]


def move_args(coordinate):
    return ('mousemove', *map(str, coordinate))


def drag(values, dimensions):
    name, button = button_value(values)
    target = coordinate_pixels(values['coordinate'], dimensions)
    if 'start_coordinate' in values:
        start = coordinate_pixels(values['start_coordinate'], dimensions)
        command('xdotool', *move_args(start))
    else:
        start = cursor_pixels()
    own_press = button not in BUTTONS
    if own_press:
        command('xdotool', 'mousedown', button)
        BUTTONS[button] = None
    try:
        motion = []
        for step in range(1, 7):
            point = [a + round((b - a) * step / 6) for a, b in zip(start, target)]
            motion.extend((*move_args(point), 'sleep', '0.04'))
        command('xdotool', *motion)
    finally:
        if own_press:
            command('xdotool', 'mouseup', button)
            BUTTONS.pop(button)
    return text_result(f'Dragged ({name}) to {values["coordinate"]}')


def tool_call(method, values):
    entry = TOOLS.get(method) or LOCAL_TOOLS.get(method)
    if entry is None or not isinstance(values, dict):
        raise ValueError('Unknown tool or invalid arguments')
    _, properties, required = entry
    if set(values) - properties.keys() or any(key not in values for key in required):
        raise ValueError('Missing or unexpected arguments')
    if method == 'screenshot':
        save_path = values.get('save_path')
        if 'save_path' in values and (not isinstance(save_path, str) or not save_path or '\x00' in save_path):
            raise ValueError('Expected a local save_path')
        image = command('import', '-window', 'root', 'png:-', capture=True)
        result = text_result('Captured desktop PNG' if save_path is None else f'Saved screenshot to {save_path}')
        if save_path is not None:
            Path(save_path).write_bytes(image)
        result['content'].append({'type': 'image', 'mimeType': 'image/png',
                                  'data': base64.b64encode(image).decode('ascii')})
        return result
    if method == 'get_screen_size':
        width, height = screen_size()
        size = {'width': width, 'height': height}
        return text_result(json.dumps(size), size)
    if method == 'cursor_position':
        coordinate = [min(GRID, max(0, round(axis * GRID / bound)))
                      for axis, bound in zip(cursor_pixels(), screen_size())]
        return text_result(f'Cursor at {coordinate}')
    if method == 'wait':
        seconds = duration(values['duration'])
        time.sleep(seconds)
        return text_result(f'Waited {seconds} s')
    if method in ('key', 'key_down', 'key_up', 'hold_key', 'hotkey'):
        if method == 'hotkey':
            chord = values['keys']
            if not isinstance(chord, str) or len(chord) > 80:
                raise ValueError('Expected a single X11 key or chord')
            return tool_call('key', {'keys': chord.split('+')})
        keys = keysyms(values['keys'])
        description = '+'.join(values['keys'])
        if method == 'key_down':
            press_keys(keys)
            return text_result(f'Key down: {description}')
        if method == 'key_up':
            release_keys(keys)
            return text_result(f'Key up: {description}')
        seconds = duration(values['duration']) if method == 'hold_key' else 0
        new_keys = [key for key in keys if key not in HELD_KEYS]
        try:
            press_keys(new_keys)
            if seconds:
                time.sleep(seconds)
        finally:
            release_keys(key for key in new_keys if key in HELD_KEYS)
        verb = 'Held' if method == 'hold_key' else 'Pressed'
        count = f' for {seconds} s' if method == 'hold_key' else ''
        return text_result(f'{verb}: {description}{count}')
    if method in ('mouse_down', 'mouse_up'):
        name, button = button_value(values)
        if method == 'mouse_down':
            if button not in BUTTONS:
                command('xdotool', 'mousedown', button)
                BUTTONS[button] = None
            return text_result(f'Mouse down: {name}')
        command('xdotool', 'mouseup', button)
        BUTTONS.pop(button, None)
        return text_result(f'Mouse up: {name}')
    if method in ('mouse_move', 'click', 'drag', 'scroll'):
        dimensions = screen_size()
        coordinate = values.get('coordinate')
        position = position_args(coordinate, dimensions) if 'coordinate' in values else ()
        if method == 'mouse_move':
            command('xdotool', *position)
            return text_result(f'Moved cursor to {coordinate}')
        if method == 'drag':
            return drag(values, dimensions)
        if method == 'click':
            name, button = button_value(values)
            if button in BUTTONS:
                raise ValueError('Release the held mouse button before clicking with it')
            count = integer({'clicks': values.get('clicks', 1)}, 'clicks', 1, 3)
            command('xdotool', *position, 'click', '--repeat', count, button)
            return text_result(f'Clicked ({name}, {count}x)')
        direction = values['direction']
        if not isinstance(direction, str) or direction not in ('up', 'down', 'left', 'right'):
            raise ValueError('Expected up, down, left or right')
        wheel = {'up': '4', 'down': '5', 'left': '6', 'right': '7'}[direction]
        amount = integer(values, 'amount', 1, 20)
        command('xdotool', *position, 'click', '--repeat', amount, wheel)
        return text_result(f'Scrolled {direction} {amount}')
    if method == 'type':
        text = values['text']
        if not isinstance(text, str) or len(text) > 8192 or '\x00' in text:
            raise ValueError('Expected UTF-8 text up to 8192 characters')
        command('xclip', '-selection', 'clipboard', '-in', data=text.encode('utf-8'))
        time.sleep(0.05)
        command('xdotool', 'key', '--clearmodifiers', 'ctrl+v')
        return text_result('Typed text')
    raise LookupError(method)


def dispatch(request):
    method = request.get('method')
    params = request.get('params', {})
    if method == 'initialize':
        supported = ('2024-11-05', '2025-03-26')
        requested = params.get('protocolVersion')
        return {'protocolVersion': requested if requested in supported else supported[-1],
                'capabilities': {'tools': {}}, 'serverInfo': {'name': 'omniale-desktop', 'version': '0.3.0'}}
    if method == 'ping':
        return {}
    if method == 'tools/list':
        return {'tools': tool_list()}
    if method == 'tools/call':
        return tool_call(params.get('name'), params.get('arguments', {}))
    raise LookupError(method)


def handle(line):
    try:
        request = json.loads(line)
    except json.JSONDecodeError:
        return {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Invalid JSON'}}
    if not isinstance(request, dict) or request.get('jsonrpc') != '2.0' or not isinstance(request.get('method'), str):
        return {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'Invalid request'}}
    if 'id' not in request:
        return None
    response = {'jsonrpc': '2.0', 'id': request['id']}
    try:
        response['result'] = dispatch(request)
    except LookupError:
        response['error'] = {'code': -32601, 'message': 'Unknown method'}
    except (ValueError, TypeError, AttributeError) as error:
        response['error'] = {'code': -32602, 'message': str(error)}
    except (OSError, subprocess.SubprocessError) as error:
        response['error'] = {'code': -32603, 'message': f'Desktop command failed: {error}'}
    return response


if __name__ == '__main__':
    try:
        for line in sys.stdin:
            response = handle(line)
            if response is not None:
                print(json.dumps(response, ensure_ascii=False), flush=True)
    finally:
        for button in list(BUTTONS):
            try:
                command('xdotool', 'mouseup', button)
            except (OSError, subprocess.SubprocessError):
                pass
        if HELD_KEYS:
            try:
                release_keys(HELD_KEYS)
            except (OSError, subprocess.SubprocessError):
                pass
