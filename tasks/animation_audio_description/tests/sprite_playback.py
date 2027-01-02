"""Exercise the delivered player in an offline Chromium context on the evaluation host."""
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import time
from urllib.parse import unquote, urlsplit

ORIGIN = 'https://sprite-player.invalid'
TRACKS = {'video': 'accessible.mp4', 'description': 'ad_track.wav',
          'ducked': 'ducked_base_track.wav', 'base': 'base_track.wav', 'mix': 'mix.wav'}



def serve(route, submission):
    req = route.request
    url = urlsplit(req.url)
    if req.method not in ('GET', 'HEAD') or f'{url.scheme}://{url.netloc}' != ORIGIN:
        route.abort()
        return
    path = (submission/unquote(url.path).lstrip('/')).resolve()
    if not path.is_relative_to(submission) or not path.is_file():
        route.fulfill(status=404, body='Missing local file')
        return
    size = path.stat().st_size
    headers = {'accept-ranges': 'bytes', 'content-length': str(size),
               'content-type': mimetypes.guess_type(path.name)[0] or 'application/octet-stream'}
    interval = re.fullmatch(r'bytes=(\d+)-(\d*)', req.headers.get('range', ''))
    if interval:
        first = int(interval.group(1))
        last = min(size-1, int(interval.group(2) or size-1))
        if first > last:
            route.fulfill(status=416, headers={'content-range': f'bytes */{size}'})
            return
        headers.update({'content-range': f'bytes {first}-{last}/{size}',
                        'content-length': str(last-first+1)})
        if req.method == 'HEAD':
            route.fulfill(status=206, headers=headers)
        else:
            with path.open('rb') as stream:
                stream.seek(first)
                route.fulfill(status=206, headers=headers, body=stream.read(last-first+1))
    elif req.method == 'HEAD':
        route.fulfill(status=200, headers=headers)
    else:
        route.fulfill(status=200, headers=headers, path=str(path))


def running(state, expected):
    video = next((r for r in state if r['video'] and r['track'] == 'video'), None)
    if not video or video['paused'] or video['ready'] < 2 or video['error'] or abs(video['rate']-1) > .01:
        return False
    audible = [r for r in state if not r.get('routed') and not r['paused']
               and not r['muted'] and r['volume'] > .01]
    return ({r['track'] for r in audible} == expected and len(audible) == len(expected)
            and all(r['ready'] >= 2 and not r['error'] and r['volume'] >= .98
                    and abs(r['time']-video['time']) <= .25 and abs(r['rate']-1) <= .01
                    for r in audible))


HERE = Path(__file__).resolve().parent
CONTROLS = ('button, [role=button], [role=switch], [role=checkbox], [role=radio], '
            'input[type=button], input[type=checkbox], input[type=radio], select')
LABEL = r'''el => [el.innerText, el.getAttribute('aria-label'), el.title, el.id, el.name,
  el.type === 'button' ? el.value : '', ...Array.from(el.labels || [], l => l.innerText),
  ...String(el.getAttribute('aria-labelledby') || '').split(/\s+/).map(id =>
    document.getElementById(id)?.innerText)].filter(Boolean).join(" ")'''
NARRATION = re.compile(r'描述|旁白|口述|解说|解說|原声|原聲|無障礙|无障碍|narrat|descri|original|'
                       r'\bad\b|音轨|音軌|audio.?track|voice.?over|配音|toggleAD|adToggle', re.I)
CAPTION = re.compile(r'字幕|captions?|subtitles?|\bcc\b|音量|volume|mute|静音', re.I)
PLAY = re.compile(r'播放|开始|開始|启动|初始化|\bplay\b|playBtn|start|resume|▶', re.I)


def controls(page):
    """Rank controls by accessible text, associated labels and intent."""
    choices = []
    for element in page.locator(CONTROLS).all():
        label = element.evaluate(LABEL)
        if not element.is_visible():
            # Custom switches often hide a native checkbox behind its label.
            if not element.evaluate("el => ['checkbox','radio'].includes(el.type)"):
                continue
            target = element.evaluate_handle("el => Array.from(el.labels || []).find(l => l.getClientRects().length)")
            element = target.as_element()
            if element is None:
                continue
        if CAPTION.search(label):
            continue
        if NARRATION.search(label):
            choices.append((0, label, element))
        elif re.search(r'toggle|声音|聲音|朗读|audio|🔊|🎧', label, re.I):
            choices.append((1, label, element))
        elif not label.strip() or element.get_attribute('role') == 'switch':
            choices.append((2, label, element))
    return sorted(choices, key=lambda x: x[0])


def operate(page, index, previous, expected):
    choices = controls(page)
    if index >= len(choices):
        raise ValueError('No accessible narration control')
    _, _, element = choices[index]
    if element.evaluate("el => el.tagName === 'SELECT'"):
        if previous is None:
            previous = element.evaluate("el => el.selectedIndex")
            options = element.locator('option').all_text_contents()
            target = next((i for i, text in enumerate(options)
                           if i != previous and NARRATION.search(text) and not CAPTION.search(text)), None)
            if target is None:
                raise ValueError('No identifiable alternative audio option')
        else:
            target = previous
        element.select_option(index=target)
        return previous
    # A pair of radio buttons or separate original/description buttons.
    # Never redirect all retries to the first narration-looking control.
    if expected and len(choices) > 1:
        pair = {}
        for i, (_, name, _) in enumerate(choices):
            if re.search(r'原声|原聲|original|关闭|關閉|\boff\b', name, re.I):
                pair.setdefault('off', []).append(i)
            elif re.search(r'旁白|口述|narrat|descri|\bad\b', name, re.I):
                pair.setdefault('on', []).append(i)
        if (len(pair.get('on', [])) == len(pair.get('off', [])) == 1
                and index in pair['on'] + pair['off']):
            element = choices[pair[expected][0]][2]
    element.click(timeout=2300)
    return None


def observe(video, hashes):
    data = video.evaluate('v => window.__adSnapshot(v)')
    for row in data['rows']:
        url = row.pop('url')
        name = unquote(urlsplit(url).path).lstrip('/') if url.startswith(ORIGIN + '/') else ''
        track = next((key for key, file in TRACKS.items() if file == name), None)
        row['track'] = hashes.get(row.pop('digest', None), track)
    return data


def play(page, video):
    if not video.evaluate('v => v.paused'):
        return
    for control in page.locator('button:visible, [role=button]:visible').all():
        label = control.evaluate(LABEL)
        if PLAY.search(label) and not (CAPTION.search(label) or NARRATION.search(label)):
            control.click(timeout=2000)
            page.wait_for_timeout(180)
            if not video.evaluate('v => v.paused'):
                return
            break
    video.evaluate('''v => { v.play().catch(() => {}); }''')


def prepare(page, submission):
    from playwright.sync_api import TimeoutError
    page.bring_to_front()
    page.goto(ORIGIN+'/player.html', wait_until='domcontentloaded')
    folder = page.locator('input[type=file][webkitdirectory]')
    if folder.count() == 1:
        try:
            folder.set_input_files(str(submission), timeout=3500)
        except TimeoutError:
            # Some headless builds never dispatch the directory selection event.
            # Reconstruct an equivalent FileList using only sealed local files.
            names = [p.relative_to(submission).as_posix() for p in submission.rglob('*') if p.is_file()]
            folder.evaluate('''async (input, names) => {
                const files = new DataTransfer();
                for (const name of names) {
                    const response = await fetch('/' + name.split('/').map(encodeURIComponent).join('/'));
                    if (!response.ok) throw Error('Local file unavailable');
                    const blob = await response.blob();
                    const file = new File([blob], name.split('/').pop(), {type:blob.type});
                    Object.defineProperty(file, 'webkitRelativePath', {value:'delivery/'+name});
                    files.items.add(file);
                }
                input.files = files.files;
                for (const type of ['input', 'change']) input.dispatchEvent(new Event(type, {bubbles:true}));
            }''', names)
    video = page.locator('video').first
    if not video.count() or video.evaluate('v => v.readyState < 2'):
        for item in page.locator('button:visible, [role=button]:visible').all():
            label = item.evaluate(LABEL)
            if (re.search(r'加载|初始化|载入|load\b|initiali[sz]e|start\b', label, re.I)
                    or (PLAY.search(label) and not video.count())):
                item.click(timeout=2000)
                break
    video.wait_for(state='attached')
    if video.evaluate('v => v.preload === "none" || !(v.src || v.querySelector("source"))'):
        play(page, video)
    page.wait_for_function('document.querySelector("video")?.readyState >= 2', timeout=12000)
    play(page, video)
    page.wait_for_function('!document.querySelector("video").paused')
    video.evaluate('v => window.__adSnapshot(v)')
    page.wait_for_timeout(350)
    return video


def dom_mode(rows):
    if running(rows, {'description', 'ducked'}) or running(rows, {'mix'}):
        return 'on'
    if running(rows, {'base'}):
        return 'off'
    return None


def sample(video, referee, hashes, delay):
    data = observe(video, hashes)
    streams = data.pop('streams')
    rows = data.pop('rows')
    direct = [r for r in rows if not r['routed']]
    audible = [r for r in direct if not r['paused'] and not r['muted'] and r['volume'] > .01]
    data['direct'] = [r['track'] for r in audible]
    data['mode'] = None
    movie = next((r for r in rows if r['video']), None)
    if (data['incomplete'] or not movie or movie['track'] != 'video'
            or movie['paused'] or movie['ready'] < 2 or abs(movie['rate']-1) > .01
            or any(r['error'] for r in rows if not r['paused'])):
        return data
    if streams:
        if referee is None:
            return data
        component = None
        if (len(audible) == 1 and audible[0]['track'] in ('ducked', 'description')
                and running(rows, {audible[0]['track']})):
            component = audible[0]['track']
        result = referee.evaluate('args => window.compareAudio(args)',
                                  dict(streams=streams, time=data['time'], delay=delay, direct=component))
        data['pcm'] = result
        if result['level'] > 1e-6:
            if not audible or component:
                data['mode'] = result['mode']
            return data
    if audible:
        data['mode'] = dom_mode(rows)
        if running(rows, {'video'}) and not movie['routed'] and movie.get('hasAudio'):
            data['mode'] = 'on'
    return data


def switch_result(modes, intervals, seeks, evidence):
    if seeks:
        return False, 'Playback interrupted. '+evidence
    if None in modes:
        return None, 'Unresolved audio state. '+evidence
    if not all(delta > 0 and abs(delta-elapsed) <= .30 for delta, elapsed in intervals):
        return False, 'Playback interrupted. '+evidence
    if modes[0] == modes[2] != modes[1]:
        return True, evidence
    return False, 'Narration did not switch both ways. '+evidence


def trial(page, video, referee, hashes, center, index):
    duration = video.evaluate('v => v.duration')

    def position(target):
        video.evaluate('(v, t) => { v.currentTime = t; }', max(0, target))
        page.wait_for_function('!document.querySelector("video").seeking')
        play(page, video)
        page.wait_for_timeout(350)

    position(min(duration - 1.6, center - .70))
    states, intervals = [], []
    seeks = 0
    delay = previous = None
    for step in range(3):
        if step:
            mode = states[0]['mode']
            desired = mode if step == 2 else {'on': 'off', 'off': 'on'}.get(mode)
            previous = operate(page, index, previous, desired)
            page.wait_for_timeout(370)
        state = sample(video, referee, hashes, delay)
        if state['mode'] is None and (None in state['direct'] or state['web']):
            page.wait_for_timeout(160)
            state = sample(video, referee, hashes, delay)
        if step:
            last = states[-1]
            intervals.append((state['time']-last['time'], state['wall']-last['wall']))
            seeks += state['seeks'] - last['seeks']
        # A short utterance may end between clicks. Keep the measured click
        # interval, then sample the same mode again at the speech peak.
        if state['mode'] is None and state['web'] and not seeks:
            position(min(duration - .65, center - .25))
            state = sample(video, referee, hashes, delay)
            state['resampled'] = True
        states.append(state)
        if state['mode'] and 'pcm' in state and not state['direct'] and delay is None:
            delay = state['pcm'][state['mode']]['lag']
    modes = [row['mode'] for row in states]
    evidence = (f'video seeks={seeks}; control={index}; modes={modes}; intervals={intervals}; '
                +json.dumps(states, allow_nan=False))
    # A ducked original alone can correlate perfectly with the base.
    gains = [s['pcm'][s['mode']]['gain'] for s in states if s['mode'] and 'pcm' in s and not s['direct']]
    if len(gains) == 3 and min(gains) < .75 * max(gains):
        return False, 'Inconsistent output gain. '+evidence
    return switch_result(modes, intervals, seeks, evidence)


def probe(context, page, submission, cues, hashes, errors):
    # Reference decoding stays outside the candidate page.
    referee = context.new_page()
    referee.route(ORIGIN+'/__reference', lambda route: route.fulfill(
        content_type='text/html', body='<!doctype html><title>PCM</title>'))
    referee.goto(ORIGIN+'/__reference')
    script = (HERE/'playback_audio.js').read_text(encoding='utf-8')
    try:
        centers = referee.evaluate(script, {'cues': cues})
    except errors:
        # A browser may lack a WAV decoder for a legal delivery encoding.
        # Preserve the HTML media probe; never infer an unobserved Web Audio mix.
        referee, centers = None, []
    if not centers:
        centers = [(cue['start'] + cue['end'])/2 for cue in
                   sorted(cues, key=lambda c: c['end']-c['start'], reverse=True)[:2]]
    if not centers:
        return None, 'No distinguishable narration window'
    deadline = time.monotonic() + 62
    attempts = []
    for center in centers[:2] if len(centers) > 1 else centers * 2:
        if time.monotonic() >= deadline:
            break
        try:
            video = prepare(page, submission)
            choices = controls(page)
            if not choices:
                page.wait_for_timeout(800)
                choices = controls(page)
            if not choices:
                raise ValueError('No identifiable narration control')
        except errors as exc:
            attempts.append((None, str(exc).splitlines()[0][:240]))
            continue
        for index in range(min(4, len(choices))):
            if time.monotonic() >= deadline:
                break
            try:
                if index:
                    video = prepare(page, submission)
                answer, evidence = trial(page, video, referee, hashes, center, index)
                attempts.append((answer, evidence))
                if answer is True:
                    return answer, evidence
            except errors as exc:
                attempts.append((None, str(exc).splitlines()[0][:240]))
    if not attempts:
        return None, 'No measurable playback attempt'
    if all(answer is False for answer, _ in attempts):
        return False, attempts[-1][1]
    return None, next(reason for answer, reason in reversed(attempts) if answer is None)


def measure_playback(submission, cues):
    from playwright.sync_api import Error, TimeoutError, sync_playwright

    submission = Path(submission).resolve()
    hashes = {}
    for key, name in TRACKS.items():
        with (submission/name).open('rb') as stream:
            digest = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
            hashes[digest.hexdigest()] = key
    with sync_playwright() as pw:
        executable = os.getenv('OMNIALE_SPRITE_CHROMIUM') or os.getenv('OMNIALE_CHROME_PATH')
        if not executable and Path('/opt/omniale/media-browser/chrome').is_file():
            executable = '/opt/omniale/media-browser/chrome'
        try:
            browser = pw.chromium.launch(executable_path=executable, headless=True,
                chromium_sandbox=True, args=['--autoplay-policy=no-user-gesture-required'])
        except Error as exc:
            reason = str(exc).splitlines()[0]
            if any(s in str(exc).lower() for s in ('no usable sandbox', 'running as root',
                                                    'failed to move to new namespace')):
                reason = 'sandbox unavailable; use a non-root host with sandbox support'
            return None, f'Browser environment: could not launch organizer Chromium: {reason}'
        try:
            context = browser.new_context(service_workers='block', accept_downloads=False,
                                          offline=True)
            context.route('**/*', lambda route: serve(route, submission))
            context.route_web_socket('**/*', lambda ws: ws.close())
            page = context.new_page()
            page.set_default_timeout(6500)
            # Probe a clean page before any submitted script runs.
            if not page.evaluate('''() => document.createElement('video').canPlayType(
                    'video/mp4; codecs="avc1.42E01E"')'''):
                return None, 'Browser environment: Chromium lacks H.264 support; configure OMNIALE_CHROME_PATH'
            page.add_init_script(path=HERE/'audio_observer.js')
            return probe(context, page, submission, cues, hashes, (Error, TimeoutError, ValueError))
        finally:
            browser.close()



def assess_states(states, first_elapsed, second_elapsed, video_seeks):
    evidence = f'Actual browser state before, after and restored; elapsed={first_elapsed:.3f},{second_elapsed:.3f}; video seeks={video_seeks}: '+json.dumps(states)
    # Legacy HTML-only snapshots contain no Web Audio evidence.
    has_tracks = any(r['track'] in ('base', 'description', 'ducked', 'mix')
                     for state in states for r in state)
    if not has_tracks:
        return None, 'No independently identifiable audio track could be observed. '+evidence
    if any(r['error'] for state in states for r in state):
        return None, 'Media error during playback. '+evidence
    if any(r['track'] is None and not r['paused'] and not r['muted'] and r['volume'] > .01
           for state in states for r in state):
        return None, 'Could not identify active audio. '+evidence
    times = [next((r['time'] for r in state if r['track'] == 'video' and r['video']), None)
             for state in states]
    if type(video_seeks) is not int or any(t is None for t in times):
        return None, 'Unobservable video timeline. '+evidence
    intervals = [(b-a, elapsed) for a, b, elapsed in
                 zip(times, times[1:], (first_elapsed, second_elapsed))]
    return switch_result([dom_mode(state) for state in states], intervals, video_seeks, evidence)



if __name__ == '__main__':
    import sys
    try:
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            raise RuntimeError('Non-root sandbox host required')
        sub = Path(sys.argv[1])
        plan = json.loads((sub/'ad_plan.json').read_text(encoding='utf-8-sig'))
        value, evidence = measure_playback(sub, plan['cues'])
    except Exception as exc:
        value = None
        evidence = ('Browser environment: use a non-root host with sandbox support'
                    if hasattr(os, 'geteuid') and os.geteuid() == 0 else
                    'Browser environment: measurement unavailable (' + type(exc).__name__ + ')')
    print(json.dumps(dict(value=value, evidence=evidence), allow_nan=False))
