"""Check that a live agent can read an MCP desktop screenshot and click it."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import struct
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler, Request


class Desktop:
    def __enter__(self):
        self.process = subprocess.Popen([sys.executable, str(Path(__file__).with_name('desktop_mcp.py'))],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.counter = 0
        self.request('initialize', protocolVersion='2025-03-26')
        return self

    def __exit__(self, *exc):
        self.process.stdin.close()
        self.process.wait(timeout=5)

    def request(self, method, **params):
        self.counter += 1
        packet = {'jsonrpc': '2.0', 'id': self.counter, 'method': method, 'params': params}
        self.process.stdin.write(json.dumps(packet) + '\n')
        self.process.stdin.flush()
        response = json.loads(self.process.stdout.readline())
        if 'error' in response or response.get('id') != self.counter:
            raise RuntimeError(str(response.get('error', 'Unexpected MCP response')))
        return response['result']

    def call(self, name, **arguments):
        return self.request('tools/call', name=name, arguments=arguments)


def call_model(endpoint, key, model, effort, image):
    instructions = ('You are operating a Linux desktop. The screenshot shows one small window containing a '
                    'six-digit code and an Approve button. Read the entire code. Locate the center of the '
                    'Approve button. Return only a JSON object with keys code (six-digit string) and coordinate '
                    '(two integers). x and y are normalized onto the 0 through 999 grid by dividing by screenshot '
                    'width and height respectively and multiplying by 1000. The origin is the top left.')
    payload = {'model': model, 'reasoning': {'effort': effort}, 'store': False,
               'input': [{'role': 'user', 'content': [{'type': 'input_text', 'text': instructions},
                          {'type': 'input_image', 'image_url': 'data:image/png;base64,' + image, 'detail': 'high'}]}]}
    request = Request(endpoint.rstrip('/') + '/responses', method='POST', data=json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
    with build_opener(ProxyHandler({})).open(request, timeout=90) as response:
        result = json.load(response)
    text = ''.join(part.get('text', '') for item in result['output'] if item.get('type') == 'message'
                   for part in item.get('content', []) if part.get('type') == 'output_text').strip()
    if text.startswith('```') and text.endswith('```'):
        text = text.split('\n', 1)[1].rsplit('\n', 1)[0]
    return json.loads(text), result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint', default=os.environ.get('OPENAI_BASE_URL', 'https://api.openai.com/v1'))
    parser.add_argument('--model', required=True)
    parser.add_argument('--effort', required=True)
    args = parser.parse_args()
    key = os.environ.get('OPENAI_API_KEY') or sys.stdin.readline().strip()
    if not key:
        parser.error('Supply the probe API key via environment or standard input')
    if os.environ.get('OMNIALE_DESKTOP_ACTIVE') != '1':
        parser.error('Start the probe through desktop.sh')
    code = str(100000 + secrets.randbelow(900000))
    left, top = 150 + secrets.randbelow(1000), 140 + secrets.randbelow(540)
    dialog = subprocess.Popen(['xmessage', '-title', 'OmniALE visual probe', '-geometry', f'420x220+{left}+{top}',
                               '-xrm', '*font: -*-dejavu sans-medium-r-normal-*-24-*-*-*-*-*-*-*',
                               '-buttons', 'Approve:42,Cancel:43', 'Read this code: ' + code],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    started = time.monotonic()
    try:
        subprocess.run(['xdotool', 'search', '--sync', '--onlyvisible', '--name', '^OmniALE visual probe$'],
                       check=True, timeout=10, stdout=subprocess.DEVNULL)
        with Desktop() as desktop:
            shot = next(item for item in desktop.call('screenshot')['content'] if item['type'] == 'image')
            assert (shot['type'], shot['mimeType']) == ('image', 'image/png')
            image = base64.b64decode(shot['data'], validate=True)
            size = desktop.call('get_screen_size')['structuredContent']
            assert struct.unpack('>II', image[16:24]) == (size['width'], size['height'])
            answer, response = call_model(args.endpoint, key, args.model, args.effort, shot['data'])
            matched = answer.get('code') == code
            coordinate = answer['coordinate']
            if (not isinstance(coordinate, list) or len(coordinate) != 2 or
                    any(type(axis) is not int or not 0 <= axis < 1000 for axis in coordinate)):
                raise ValueError('The model did not return a coordinate on the 0..999 grid')
            desktop.call('click', coordinate=coordinate)
            try:
                clicked = dialog.wait(timeout=3) == 42
            except subprocess.TimeoutExpired:
                clicked = False
            print(json.dumps({'passed': matched and clicked, 'model_requested': args.model,
                              'model_reported': response.get('model'), 'effort_requested': args.effort,
                              'request_id': response.get('id'), 'display': size,
                              'png_sha256': hashlib.sha256(image).hexdigest(), 'read_code_correctly': matched,
                              'model_coordinate': coordinate, 'clicked_approve': clicked,
                              'elapsed_seconds': round(time.monotonic() - started, 3)}), flush=True)
            return 0 if matched and clicked else 1
    finally:
        if dialog.poll() is None:
            dialog.terminate()
            dialog.wait(timeout=5)


if __name__ == '__main__':
    raise SystemExit(main())
