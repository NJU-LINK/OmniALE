"""Read-only browser evidence collector, executed in the no-network verifier container."""
import argparse
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from threading import Thread
import wave

from playwright.sync_api import Error, sync_playwright


SUBMISSION = Path('/submission')
OUTPUT = Path('/evidence')


class Handler(SimpleHTTPRequestHandler):
    def list_directory(self, path):
        self.send_error(404)
        return None

    def log_message(self, *args):
        pass


def pcm_checks(submission_evidence):
    """Bind declared 08 excerpts to the original task-local recording."""
    results = {}
    for row in submission_evidence.get('items', []):
        records = []
        for clip in row.get('audio', []):
            try:
                work = row['work_id']
                assert work in ('A', 'B', 'C')
                root = SUBMISSION.resolve()
                actual = (root / clip['path']).resolve()
                assert actual.is_relative_to(root)
                start, stop = clip['start_sample'], clip['end_sample']
                with wave.open(str(actual), 'rb') as exporter, wave.open(f'/materials/input/{work}/performance.wav', 'rb') as original:
                    rate = original.getframerate()
                    matches = (type(start) is int and type(stop) is int and 0 <= start < stop <= original.getnframes()
                               and rate <= stop - start <= 90 * rate and exporter.getnframes() == stop - start
                               and (exporter.getframerate(), exporter.getnchannels(), exporter.getsampwidth())
                               == (rate, original.getnchannels(), original.getsampwidth()))
                    if matches:
                        original.setpos(start)
                        matches = exporter.readframes(stop-start) == original.readframes(stop-start)
                records.append({'path': clip['path'], 'matched_original_pcm': matches})
            except (OSError, EOFError, AssertionError, KeyError, ValueError, TypeError, wave.Error):
                records.append({'path': clip.get('path'), 'matched_original_pcm': False})
        results[row['question_id']] = records
    return results


def control_checks(page, medium, has_native_controls):
    """Exercise visible controls and read the state of this particular player."""
    checks = {'play_pause': False, 'repeat': False, 'speed': False}
    if has_native_controls:
        try:
            medium.scroll_into_view_if_needed(timeout=1800)
            button = medium.bounding_box(timeout=1800)
            if button and button['width'] > 45:
                point = (button['x'] + 20, button['y'] + button['height'] / 2)
                page.mouse.click(*point)
                started = medium.evaluate('a => !a.paused')
                page.mouse.click(*point)
                checks['play_pause'] = bool(started and medium.evaluate('a => a.paused'))
        except Error:
            pass
    # Listeners on an adjacent button need to operate on the actual player. Compare the
    # before/after audio state to reject unwired controls and controls for the wrong question.
    for hops in (1, 2, 3):
        container = medium.locator('xpath=' + '/'.join(['..'] * hops))
        if container.locator('audio,video').count() != 1:
            break
        candidates = container.get_by_role('button')
        for i in range(min(candidates.count(), 14)):
            button = candidates.nth(i)
            label = (button.get_attribute('aria-label', timeout=500) or button.inner_text(timeout=500)).strip()
            try:
                if re.search(r'(?i)重听|重播|重复|循环|replay|loop|restart', label) and not checks['repeat']:
                    if medium.evaluate('a => Number.isFinite(a.duration) && a.duration > .8'):
                        before = medium.evaluate('a => {a.currentTime=Math.min(2,a.duration*.75);return [a.currentTime,a.loop]}')
                        button.click(timeout=1000)
                        after = medium.evaluate('a => [a.currentTime,a.loop,a.paused]')
                        checks['repeat'] = (after[1] and not before[1]) or (after[0] < before[0] - .25 and not after[2])
                elif re.search(r'(?i)0[.]75|倍速|speed', label) and not checks['speed']:
                    medium.evaluate('a => a.playbackRate=1')
                    button.click(timeout=1000)
                    slow = medium.evaluate('a => a.playbackRate')
                    reset = container.get_by_role('button', name=re.compile(r'(?i)^\s*(?:1(?:\.0+)?\s*[x×倍]|原速)\s*$')).first
                    if reset.count():
                        reset.click(timeout=1000)
                    else:
                        button.click(timeout=1000)
                    checks['speed'] = abs(slow-.75)<.02 and abs(medium.evaluate('a => a.playbackRate')-1)<.02
            except Error:
                continue
        if all(checks.values()):
            break
    medium.evaluate('a => {a.pause(); a.playbackRate=1;}')
    return checks



PLAY_ENTRY = re.compile(r'播放|回放|试听|聆听|听音|重听|\b(?:play|listen|replay)\b|^\s*[▶▷⏵⏯]\ufe0f?\s*$', re.I)
RANGE_LABEL = re.compile(r'(\d+:\d+(?:[.]\d+)?)\s*[–—~～至-]\s*(\d+:\d+(?:[.]\d+)?)')


def probe_shared_player(page):
    """Use site controls to select clips on a source-less transport."""
    page.evaluate("""() => {
        window.__omnialePlayback = null;
        // A player made with new Audio() need not be attached to the document.
        // Listen to the actual media element, not a button label or a play() promise.
        const play = HTMLMediaElement.prototype.play;
        HTMLMediaElement.prototype.play = function(...args) {
          const trial = window.__omnialeTrial;
          this.addEventListener('playing', event => {
            if (event.isTrusted && trial === window.__omnialeTrial) {
              window.__omnialePlayback = {player:this, start:this.currentTime, src:this.currentSrc};
            }
          }, {once:true});
          return play.apply(this, args);
        };
        document.addEventListener('playing', event => {
          const el = event.target;
          if (event.isTrusted && el instanceof HTMLMediaElement) {
            window.__omnialePlayback = {player:el, start:el.currentTime, src:el.currentSrc};
          }
        }, true);
    }""")
    entries = page.get_by_role('button', name=PLAY_ENTRY)
    # Snapshot the targets before clicking; a live accessible-name locator can
    # change when a button switches from a play label to a pause label.
    buttons = entries.element_handles()
    records = []
    for button in buttons:
        if not button.is_visible() or not button.is_enabled():
            continue
        label = button.get_attribute('aria-label') or button.inner_text().strip() or button.get_attribute('title') or ''
        match = RANGE_LABEL.search(label)
        bounds = [60 * float(t.split(':')[0]) + float(t.split(':')[1]) for t in match.groups()] if match else None
        record = {'entry': label, 'started': False, 'paused': False}
        try:
            page.evaluate('''() => {
              window.__omnialePlayback?.player.pause();
              document.querySelectorAll('audio, video').forEach(media => media.pause());
              window.__omnialePlayback = null;
              window.__omnialeTrial = Symbol();
            }''')
            button.click(timeout=1800)
            played = page.wait_for_function("""() => {
              const e = window.__omnialePlayback;
              return e && !e.player.seeking && e.player.currentTime > e.start + .02;
            }""", timeout=6500)
            played.dispose()
            record.update(page.evaluate("""async bounds => {
              const {player, start, src} = window.__omnialePlayback;
              const started = player.currentTime > start + .02;
              let bounded = null;
              if (bounds) {
                const [lo, hi] = bounds;
                if (!player.paused && hi - start > .3) player.currentTime = hi - .2;
                const until = performance.now() + 1100;
                while (!player.paused && player.currentTime < hi + .3 && performance.now() < until) {
                  await new Promise(resolve => setTimeout(resolve, 35));
                }
                bounded = Math.abs(start - lo) <= .22 && player.paused && Math.abs(player.currentTime - hi) <= .22;
              }
              player.pause();
              return {started, paused: player.paused, src, start, bounded};
            }""", bounds))
        except Error as error:
            record['error'] = str(error)[:200]
        records.append(record)
    return records


def text_styles(card):
    return card.evaluate("""container => {
      return [...container.querySelectorAll('h2, h3, h4, p, li, dd, blockquote, .explanation, .rationale')]
        .filter(el => el.getClientRects().length && el.innerText.trim().length > 12)
        .slice(0, 12).map(el => {
          const css = getComputedStyle(el), size = parseFloat(css.fontSize);
          return {tag: el.tagName, role: el.className, text: el.innerText.trim().slice(0, 110), font_px: size, line_height: css.lineHeight,
            line_height_ratio: css.lineHeight.endsWith('px') ? +(parseFloat(css.lineHeight) / size).toFixed(3) : null};
        });
    }""")



def verify_image_link(figure, page):
    link = figure.evaluate("""el => {
      const img = el.querySelector('img');
      const anchor = [...el.querySelectorAll('a[href]')].find(a => a.href === img.src && a.getClientRects().length);
      return anchor ? {url: anchor.href, label: anchor.innerText} : null;
    }""")
    if link is None:
        return None
    original = page.context.new_page()
    try:
        response = original.goto(link['url'], wait_until='load', timeout=3500)
        link['opened_as_image'] = bool(response and response.ok and
            response.headers.get('content-type', '').startswith('image/') and
            original.locator('img').first.evaluate('img => img.naturalWidth > 0', timeout=1500))
    except Error:
        link['opened_as_image'] = False
    finally:
        original.close()
    return link

def inspect_cards(page, width, answers):
    screenshots = []
    typography, navigation, scores = {}, {}, {}
    for row in answers:
        qid = row['question_id']
        if not re.fullmatch(r'Q[0-9]{2}', qid):
            continue
        card = page.locator(f'[id="{qid}" i]').first
        identified = card.count() == 1
        if not identified:
            heading = page.get_by_role('heading', name=re.compile(rf'\b{qid}\b', re.I)).first
            if not heading.count():
                continue
            card = heading.locator('xpath=ancestor::*[self::article or self::section][1]')
            if not card.count():
                card = heading
        try:
            # Prefer a direct question anchor. Checking the point at the card
            # heading catches fixed headers that obscure an otherwise valid target.
            links = page.locator(f'a[href$="#{qid}" i]')
            nav = {'found': False, 'clicked': False, 'visible_after_click': False}
            for link in links.element_handles():
                if not link.is_visible():
                    continue
                nav['found'] = True
                try:
                    link.click(timeout=1250)
                    page.wait_for_function("""el => {
                      const bounds = el.getBoundingClientRect();
                      const hit = document.elementFromPoint(bounds.left + 12, bounds.top + 12);
                      return hit && (el === hit || el.contains(hit));
                    }""", arg=card.element_handle(), timeout=1100).dispose()
                    nav['clicked'] = True
                    nav['visible_after_click'] = True
                    break
                except Error:
                    continue
            navigation[qid] = {'selector_matched_id': identified, **nav}
            if width >= 1000:
                typography[qid] = text_styles(card)
            card.evaluate("el => window.scrollBy({top:el.getBoundingClientRect().top - 110, behavior:'instant'})")
            name = f'{qid}-{width}.jpeg'
            page.screenshot(path=str(OUTPUT / name), type='jpeg', quality=61, timeout=5000)
            screenshots.append(name)
            figures = card.locator('figure:has(img)')
            scores[qid] = []
            for index in range(min(figures.count(), 6)):
                figure = figures.nth(index)
                image = figure.locator('img').first
                figure.scroll_into_view_if_needed(timeout=1000)
                link_details = figure.evaluate("""el => {
                  const img = el.querySelector('img');
                  return {caption:el.innerText.slice(0,450), alt:img.alt, loaded:img.naturalWidth > 0,
                    link:[...el.querySelectorAll('a[href]')].some(a => a.href === img.src && a.getClientRects().length)};
                }""")
                scores[qid].append(link_details)
                if width >= 1000:
                    file = f'score-{qid}-{index+1}.jpeg'
                    image.screenshot(path=str(OUTPUT / file), type='jpeg', quality=82, timeout=4000)
                else:
                    file = f'phone-score-{qid}-{index+1}.jpeg'
                    figure.screenshot(path=str(OUTPUT / file), type='jpeg', quality=74, timeout=4000)
                    link_details['original_image'] = verify_image_link(figure, page)
                link_details['screenshot'] = file
        except Error:
            continue
    return screenshots, typography, navigation, scores

def view(browser, origin, url, width, trial, answers):
    context = browser.new_context(viewport={'width': width, 'height': 850}, service_workers='block',
                                  is_mobile=False, has_touch=width < 500)
    unavailable, runtime, external = [], [], []
    page = context.new_page()

    def route_request(route):
        dest = route.request.url
        if dest.startswith((origin + '/', 'data:', 'blob:')):
            route.continue_()
        else:
            external.append(dest[:200])
            route.abort()

    context.route('**/*', route_request)
    page.on('pageerror', lambda error: runtime.append(str(error)[:300]))
    page.on('response', lambda response: unavailable.append(response.url) if response.status >= 400
            and not response.url.endswith('/favicon.ico') else None)
    try:
        page.goto(url, wait_until='load', timeout=25000)
        page.locator('body').wait_for(timeout=8000)
    except Error as error:
        context.close()
        return {'width': width, 'ok': False, 'errors': [str(error)[:300]], 'screenshots': [],
                'media': [], 'body': '', 'score_figures': {}, 'typography': {}, 'scroll_width': 0,
                'navigation': {}, 'external': external, 'missing_resources': unavailable}
    media = page.locator('audio, video')
    audio = []
    shared = not page.evaluate("[...document.querySelectorAll('audio, video')].some(m => m.currentSrc || m.src || m.querySelector('source[src]'))")
    for index in range(0 if shared else min(media.count(), 100)):
        element = media.nth(index)
        observation = {'started': False, 'paused': False}
        try:
            # Native controls are browser-owned. Their shadow roots cannot be clicked via locators.
            # Confirm real decoding and time progression separately from the page's visible controls.
            observation = element.evaluate('''async a => {
              let started=false, paused=false;
              try {
                a.currentTime=0;
                await Promise.race([a.play(), new Promise((_,reject)=>setTimeout(reject,2000))]);
                const limit=performance.now()+1200;
                while(a.currentTime<=0.02 && !a.paused && performance.now()<limit) {
                  await new Promise(resolve=>setTimeout(resolve,50));
                }
                started=a.currentTime>0.02;
                a.pause(); paused=a.paused;
              } catch (error) {
                return {started, paused, src:a.currentSrc, media_error:a.error?.code ?? error?.name ?? 'timeout'};
              }
              return {started, paused, src:a.currentSrc, controls:a.controls,
                      duration:Number.isFinite(a.duration)?a.duration:null, loop:a.loop};
            }''', timeout=4000)
        except Error:
            pass
        if trial and observation['started']:
            try:
                observation.update(control_checks(page, element, observation['controls']))
            except Error:
                pass
        audio.append(observation)
    if shared:
        audio = probe_shared_player(page)
    site = page.evaluate('''() => ({body:document.body.innerText.slice(0,30000),
      scroll_width:document.documentElement.scrollWidth,
      links:[...document.querySelectorAll('a')].slice(0,300).map(a=>[a.innerText,a.getAttribute('href')]),
      buttons:[...document.querySelectorAll('button,[role=button],select')].slice(0,300).map(x=>x.innerText),
      images:[...document.images].slice(0,120).map(img=>[img.getAttribute('src'),img.naturalWidth,img.alt])})''')
    screenshots, typography, navigation, scores = [], {}, {}, {}
    if trial:
        page.evaluate("window.scrollTo({top:0, behavior:'instant'})")
        page.screenshot(path=str(OUTPUT / f'overview-{width}.jpeg'), type='jpeg', quality=62, timeout=8000)
        screenshots, typography, navigation, scores = inspect_cards(page, width, answers)
        screenshots.insert(0, f'overview-{width}.jpeg')
    # On sites with custom media controls the separate per-criterion review checks visible controls.
    # Presence of controls and tracks is independent of whether the declared music answer is correct.
    passed = bool(site['body'].strip() and audio and all(x['started'] and x['paused'] and x.get('bounded') is not False for x in audio)
                  and not (unavailable or runtime or external))
    context.close()
    return {'width': width, 'ok': passed, 'media': audio, 'errors': runtime,
            'missing_resources': unavailable, 'external': external, 'screenshots': screenshots, 'typography': typography,
            'navigation': navigation, 'score_figures': scores, **site}


def delivery_status(views):
    # An isolated 404 or a broken mobile layout is not proof of an empty site.
    # Requests outside the offline origin are always blocked by route_request.
    playable = [v['width'] for v in views if v.get('body', '').strip() and any(
        a.get('started') and a.get('paused') and a.get('bounded') is not False
        for a in v.get('media', []))]
    return {'pass': bool(playable), 'playable_widths': playable,
            'partial': bool(playable) and not all(v['ok'] for v in views)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('task', choices=['piano_score_study_site', 'listening_and_score_study_guide'])
    args = parser.parse_args()
    trial = args.task == 'piano_score_study_site'
    entry = '/' if trial else '/site/'
    server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Handler, directory=SUBMISSION))
    Thread(target=server.serve_forever, daemon=True).start()
    origin = f'http://127.0.0.1:{server.server_port}'
    answers = json.loads((SUBMISSION / 'answers.json').read_text(encoding='utf-8-sig'))['answers']
    evidence = json.loads((SUBMISSION / 'evidence.json').read_text(encoding='utf-8-sig'))
    with sync_playwright() as playwright:
        override = Path('/opt/omniale/media-browser/chrome')
        browser = playwright.chromium.launch(executable_path=str(override) if override.is_file() else playwright.chromium.executable_path, headless=True,
            args=['--no-sandbox', '--autoplay-policy=no-user-gesture-required', '--disable-background-networking'])
        views = [view(browser, origin, origin + entry, width, trial, answers) for width in (1280, 390)]
        browser.close()
    server.shutdown()
    data = {**delivery_status(views), 'views': views, 'pcm': pcm_checks(evidence) if trial else {}}
    (OUTPUT / 'browser.json').write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
