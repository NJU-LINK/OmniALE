"""Sealed browser fixtures for the shared Card/Sprite probe. No real submissions."""
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import wave

from playback_receipt import automatic, binding, measure_toggle, verify
from sprite_playback import measure_playback

TASK = Path(__file__).resolve().parents[1]
CUES = [{'start': .6, 'end': 5.9}]
WEB = """<!doctype html><meta charset="utf-8">
<video muted src="accessible.mp4"></video>
<button id="play">Play</button><button id="toggle">旁白字幕</button>
<label><input type="checkbox" id="switcher" checked>旁白</label>
<script>
const v = document.querySelector('video'), button = document.querySelector('#switcher');
const context = new AudioContext({sampleRate:48000});
const master = context.createGain();
master.gain.value = .65;
master.connect(context.destination);
const levels = [0,1].map(() => context.createGain());
levels.forEach(g => g.connect(master));
function update() {
  levels[0].gain.value = button.checked ? 0 : 1;
  levels[1].gain.value = button.checked ? 1 : 0;
}
button.onchange = update;
update();
let playing = [];
document.querySelector('#play').onclick = async () => {
  await context.resume();
  const buffers = await Promise.all(['base_track.wav','mix.wav'].map(async path =>
    context.decodeAudioData(await (await fetch(path)).arrayBuffer())));
  function sync() {
    playing.forEach(s => s.stop());
    playing = buffers.map((buffer, i) => {
      const s = context.createBufferSource();
      s.buffer = buffer;
      s.connect(levels[i]);
      s.start(0, v.currentTime);
      return s;
    });
  }
  v.onseeked = sync;
  await v.play();
  sync();
};
</script>"""

HYBRID = """<!doctype html><meta charset="utf-8">
<video muted src="accessible.mp4"></video>
<button onclick="launch()">Play</button><button id="toggle">原声/旁白</button>
<script>
const v = document.querySelector('video');
const ctx = new AudioContext();
const tracks = ['base_track','ducked_base_track','ad_track'].map(s => new Audio(s+'.wav'));
const voice = ctx.createMediaElementSource(tracks[2]);
const gain = ctx.createGain();
voice.connect(gain).connect(ctx.destination);
let on = false;
function update(){
  tracks[0].muted = on;
  tracks[1].muted = !on;
  gain.gain.value = on ? 1 : 0;
}
document.querySelector('#toggle').onclick = () => {on = !on; update()};
function launch(){
  ctx.resume();
  update();
  tracks.forEach(t => t.play());
  v.play();
}
v.onseeking = () => tracks.forEach(t => t.currentTime = v.currentTime);
</script>"""


@unittest.skipUnless(os.getenv('OMNIALE_SPRITE_TEST_BROWSER') == '1', 'organizer Chrome runtime')
class PlayerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.sub = Path(folder.name)
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=s=96x64:r=24:d=7',
                        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(cls.sub/'accessible.mp4')], check=True)
        (cls.sub/'ad_plan.json').write_text(json.dumps({'cues': CUES}))
        files = ['base_track', 'ducked_base_track', 'ad_track', 'mix']
        data = [bytearray() for name in files]
        for i in range(7 * 48000):
            t = i / 48000
            base = int(6000 * math.sin(2 * math.pi * (320 + 16*t) * t))
            ad = int(4900 * math.sin(2 * math.pi * (672 + 27*t) * t))
            for buf, value in zip(data, [base, base//2, ad, base//2+ad]):
                buf.extend(struct.pack('<hh', value, value))
        for name, buf in zip(files, data):
            with wave.open(str(cls.sub/(name+'.wav')), 'wb') as fp:
                fp.setparams((2, 2, 48000, 0, 'NONE', ''))
                fp.writeframes(buf)

    def exercise(self, html, expected):
        (self.sub/'player.html').write_text(html, encoding='utf-8')
        value, evidence = measure_playback(self.sub, CUES)
        self.assertIs(value, expected, evidence)
        return evidence

    def test_web_audio_and_caption_control(self):
        evidence = self.exercise(WEB, True)
        self.assertIn('"pcm"', evidence)

    def test_fake_switch(self):
        self.exercise(WEB.replace('button.onchange = update;', ''), False)

    def test_detached_media_with_web_audio_voice(self):
        self.exercise(HYBRID, True)

    def test_caption_only_is_unmeasured(self):
        self.exercise(WEB.replace('>旁白</label>', '>字幕</label>'), None)

    def test_ducked_bed_is_not_restored_original(self):
        self.exercise(WEB.replace("'base_track.wav'", "'ducked_base_track.wav'"), False)

    def test_standalone_media_route(self):
        html = HYBRID.replace('const voice =', '''
            for (const t of tracks.slice(0, 2)) ctx.createMediaElementSource(t).connect(ctx.destination);
            const voice =''')
        self.exercise(html, True)

    def test_other_narration_candidate_and_default_sample_rate(self):
        html = (WEB.replace('旁白字幕', '旁白说明').replace('{sampleRate:48000}', '')
                .replace('type="checkbox"', 'hidden type="checkbox"'))
        self.assertIn('control=1', self.exercise(html, True))

    def test_select_control(self):
        html = WEB.replace('<label><input type="checkbox" id="switcher" checked>旁白</label>',
                           '<select id="switcher"><option>原声</option><option selected>旁白</option></select>')
        self.exercise(html.replace('button.checked', 'button.selectedIndex'), True)

    def test_short_narration_and_44100_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            import shutil
            folder = Path(tmp)/'delivery'
            shutil.copytree(self.sub, folder)
            (folder/'player.html').write_text(WEB.replace('48000', '44100'), encoding='utf-8')
            with wave.open(str(folder/'base_track.wav')) as source:
                base = source.readframes(source.getnframes())
            for name in ['ad_track', 'ducked_base_track', 'mix']:
                path = str(folder/(name+'.wav'))
                with wave.open(path) as source:
                    params, buf = source.getparams(), source.readframes(source.getnframes())
                a, b = int(2.90*48000)*4, int(3.12*48000)*4
                outside = bytes(len(base)) if name == 'ad_track' else base
                with wave.open(path, 'wb') as out:
                    out.setparams(params)
                    out.writeframes(outside[:a]+buf[a:b]+outside[b:])
            result, evidence = measure_playback(folder, CUES)
            self.assertIs(result, True, evidence)
            self.assertIn('resampled', evidence)

    def test_sprite_signed_worker(self):
        (self.sub/'player.html').write_text(WEB, encoding='utf-8')
        with automatic(self.sub) as (receipt, key):
            row = verify(self.sub, receipt, key, binding(self.sub))
            self.assertEqual(row['binding']['criterion'], '20-Q-toggle')
            self.assertIs(row['value'], True, row['evidence'])

    def test_timer_jump(self):
        self.exercise(WEB.replace('button.onchange = update;', 'button.onchange = () => {v.currentTime=0;update()};'), False)

    def test_card_host_worker(self):
        (self.sub/'player.html').write_text(WEB, encoding='utf-8')
        row = measure_toggle(TASK.parent/'card_trick_audio_description', self.sub)
        self.assertEqual(row['binding']['criterion'], '10-Q-toggle')
        self.assertIs(row['value'], True, row['evidence'])
