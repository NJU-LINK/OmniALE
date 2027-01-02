"""Exercise Chromium media playback and the desktop interaction adapter in the runtime image."""
import base64
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile

from playwright.sync_api import sync_playwright
from desktop_mcp import tool_call


with tempfile.TemporaryDirectory() as scratch:
    directory = Path(scratch)
    media_browser = os.environ.get('OMNIALE_CHROME_PATH')
    if media_browser:
        media_browser = str(Path(media_browser).resolve(strict=True))
    filename = 'sample.mp4' if media_browser else 'sample.webm'
    video_codec = 'libx264' if media_browser else 'libvpx-vp9'
    audio_codec = 'aac' if media_browser else 'libopus'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=24',
                    '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000', '-t', '2', '-c:v', video_codec,
                    '-c:a', audio_codec, str(directory / filename)], check=True, timeout=20)
    (directory / 'index.html').write_text('''<!DOCTYPE html><meta charset="utf-8"><title>OmniALE GUI smoke</title>
      <style>body{font:24px sans-serif; min-height:2200px}</style><input aria-label="input" autoplay>
      <button onclick="document.body.dataset.clicked='true'">Click</button>
      <video src="{media}" controls width="320"></video>'''.replace('{media}', filename), encoding='utf-8')
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=media_browser, headless=False)
        page = browser.new_page(viewport={'width': 960, 'height': 720})
        page.goto((directory / 'index.html').as_uri())
        page.get_by_role('button', name='Click').click()
        assert page.locator('body').get_attribute('data-clicked') == 'true'
        textbox = page.get_by_role('textbox')
        page.bring_to_front()
        textbox.click()
        tool_call('type', {'text': '音画测试'})
        textbox.evaluate("el => new Promise((resolve,reject) => { const deadline=Date.now()+3000; const tick=()=>el.value==='音画测试'?resolve():Date.now()>deadline?reject(Error('paste did not reach textbox')):setTimeout(tick,25); tick(); })")
        tool_call('key', {'keys': ['end']})
        page.keyboard.press('Backspace')
        assert textbox.input_value() == '音画测'
        subprocess.run(['bash', str(Path(__file__).with_name('desktop.sh')), 'xdpyinfo'],
                       check=True, timeout=10, stdout=subprocess.DEVNULL)
        assert os.environ['OMNIALE_DESKTOP_ACTIVE'] == '1'
        page.locator('video').evaluate('video => { video.loop = true; return video.play(); }')
        page.wait_for_function('document.querySelector("video").currentTime > 0.2')
        monitor = subprocess.check_output(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'pulse',
                                           '-i', 'omniale_sink.monitor', '-t', '0.75', '-ar', '8000',
                                           '-ac', '1', '-f', 's16le', 'pipe:1'], timeout=12)
        assert max((abs(n) for (n,) in struct.iter_unpack('<h', monitor)), default=0) > 50
        page.locator('video').evaluate('video => video.pause()')
        result = tool_call('screenshot', {})
        png = base64.b64decode(next(item['data'] for item in result['content'] if item['type'] == 'image'), validate=True)
        assert png.startswith(b'\x89PNG\r\n\x1a\n') and struct.unpack('>II', png[16:24]) == (1920, 1080)
        desktops = subprocess.check_output(['xdotool', 'getactivewindow', 'getwindowgeometry', '--shell'], text=True)
        window_geometry = dict(line.split('=', 1) for line in desktops.splitlines() if '=' in line)
        assert window_geometry.get('WIDTH') and window_geometry.get('HEIGHT')
        page.evaluate("document.addEventListener('mousedown', () => document.body.dataset.desktopClick = 'yes')")
        x = int(window_geometry['X']) + int(window_geometry['WIDTH']) // 2
        y = int(window_geometry['Y']) + int(window_geometry['HEIGHT']) // 2
        tool_call('click', {'coordinate': [round(x * 1000 / 1920), round(y * 1000 / 1080)]})
        page.wait_for_function("document.body.dataset.desktopClick === 'yes'")
        tool_call('scroll', {'direction': 'down', 'amount': 3})
        page.wait_for_function('window.scrollY > 0')
        assert tool_call('get_screen_size', {})['structuredContent'] == {'width': 1920, 'height': 1080}
        for point, pixels in (([0, 0], (0, 0)), ([500, 500], (960, 540)),
                              ([999, 999], (1918, 1078)), ([1000, 1000], (1919, 1079))):
            tool_call('mouse_move', {'coordinate': point})
            pointer = subprocess.check_output(['xdotool', 'getmouselocation', '--shell'], text=True)
            fields = dict(line.split('=', 1) for line in pointer.splitlines())
            assert (int(fields['X']), int(fields['Y'])) == pixels, fields
        page.evaluate('''() => { document.addEventListener('mouseup', () => {
            document.body.dataset.desktopRelease = 'yes'; }); }''')
        tool_call('drag', {'start_coordinate': [round(x * 1000 / 1920), round(y * 1000 / 1080)],
                           'coordinate': [round((x + 40) * 1000 / 1920), round(y * 1000 / 1080)]})
        page.wait_for_function("document.body.dataset.desktopRelease === 'yes'")
        browser.close()
    print(json.dumps({'runtime_smoke': 'passed', 'container': filename.rsplit('.', 1)[1],
                      'video_codec': video_codec, 'audio_codec': audio_codec, 'pulseaudio_monitor': 'signal present',
                      'coordinate_grid': 'ALE 0..1000', 'grid_edge_and_center_checks': 4}, ensure_ascii=False))
