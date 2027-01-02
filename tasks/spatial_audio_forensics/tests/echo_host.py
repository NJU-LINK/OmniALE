"""Host-owned measurements for the two OmniEcho 06 investigations.

This module never calls a model, edits a submission, or treats an unavailable
browser as a candidate zero.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname


MODEL = "gemini-helium"
POLICY = "gemini-helium-single-v1"
BROWSER_IDS = (
    "06-browser-offline_open",
    "06-browser-all_record_navigation",
    "06-browser-video_playback",
    "06-browser-visible_json_consistency",
)
PROCESS_ID = "06-process-reproducible"
REQUIRED_IDS = set(BROWSER_IDS + (PROCESS_ID,))


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def bindings(task: Path, submission: Path, checklist: Path) -> dict:
    files = {}
    for path in sorted(submission.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("Submission contains a non-regular entry")
        if path.is_file():
            files[path.relative_to(submission).as_posix()] = digest(path)
    return {
        "task_id": task.name,
        "files": files,
        "checklist_sha256": digest(checklist),
    }


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load host verifier " + str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _observation(value: bool, evidence: str) -> dict:
    return {"value": bool(value), "evidence": evidence.strip()}


def _external_urls(report: Path) -> list[str]:
    from html.parser import HTMLParser

    class Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.urls = []

        def handle_starttag(self, tag, attrs):
            for key, value in attrs:
                if key in ("href", "src") and isinstance(value, str):
                    self.urls.append(value)

    parser = Links()
    parser.feed(report.read_text(encoding="utf-8"))
    return [
        url for url in parser.urls
        if urlsplit(url).scheme in ("http", "https", "ws", "wss")
        or url.startswith("//")
        or url.startswith("javascript:")
    ]


def _static_delivery(task: Path, submission: Path):
    tests = task / "tests"
    materials = task / "environment" / "materials"
    source = materials / "incident.mp4"
    coverage = read_json(materials / "coverage_manifest.json")
    schema = read_json(materials / "findings.schema.json")
    report = submission / "report.html"
    if not source.is_file():
        raise RuntimeError("Organizer source incident media is unavailable")
    if digest(source) != coverage.get("source_sha256"):
        raise RuntimeError("Organizer source digest does not match coverage")
    for name in ("findings.json", "evidence_manifest.json", "report.html"):
        path = submission / name
        if not path.is_file() or path.is_symlink():
            raise ValueError("Missing regular delivery file " + name)
    score = _load_module(tests / "legacy" / "score.py", "omniale_echo_host_score")
    media = _load_module(tests / "echo_media.py", "omniale_echo_host_media")

    def verify(folder, row):
        return media.evidence_result(source, folder, row)[0]

    validation, document = score.validate(
        submission,
        None,
        coverage,
        schema,
        verify_media=verify,
    )
    if not validation.get("valid"):
        raise ValueError("Candidate evidence contract failed: " +
                         "; ".join(validation.get("errors", [])[:8]))
    if not isinstance(document, dict) or len(document.get("findings", [])) != 17:
        raise ValueError("Expected 17 validated findings")
    return coverage, document, validation, report


def _ensure_text_rendering(page):
    """Check the empty host page before loading any submitted content."""
    check = """async () => {
        await document.fonts.ready;
        return ['system-ui', 'monospace', 'sans-serif'].every(font => {
            const a = document.createElement('a');
            a.style.font = '16px ' + font;
            a.textContent = 'C01';
            document.body.appendChild(a);
            const ok = a.offsetWidth > 0 && a.offsetHeight > 0 && a.innerText === 'C01';
            a.remove();
            return ok;
        });
    }"""
    if page.evaluate(check):
        return
    # Some headless Linux images have broken generic font aliases. Set browser
    # defaults only; never edit the report's CSS or substitute hidden DOM text.
    cdp = page.context.new_cdp_session(page)
    cdp.send('Page.setFontFamilies', {'fontFamilies': {
        'standard': 'DejaVu Sans', 'sansSerif': 'DejaVu Sans',
        'serif': 'DejaVu Serif', 'fixed': 'DejaVu Sans Mono'}})
    if not page.evaluate(check):
        raise RuntimeError('Organizer Chromium cannot render text; check host fonts')


def _browser_measurement(submission: Path, work_dir: Path, coverage: dict,
                         document: dict, report: Path) -> dict:
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Playwright is unavailable for isolated browser checks") from exc

    executable = os.environ.get("OMNIALE_CHROME_PATH")
    if executable and not Path(executable).is_file():
        raise RuntimeError("OMNIALE_CHROME_PATH does not point to a browser")
    browser_args = ["--disable-background-networking", "--disable-sync",
                    "--autoplay-policy=no-user-gesture-required"]
    errors = []
    navigation_ok = True
    playback_ok = True
    visible_ok = True
    opened_ok = False
    report_url = report.resolve().as_uri()
    expected_ids = [row["record_id"] for row in coverage["records"]]

    def abort_external(route):
        scheme = urlsplit(route.request.url).scheme
        if (scheme not in ("file", "data", "blob") or (scheme == "file" and not
                Path(url2pathname(urlsplit(route.request.url).path)).resolve().is_relative_to(submission))):
            route.abort()
        else:
            route.continue_()

    try:
        with sync_playwright() as playwright:
            clean_env = {k: os.environ[k] for k in ("PATH", "LD_LIBRARY_PATH", "HOME", "LANG", "LC_ALL", "SystemRoot", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA")
                         if k in os.environ}
            launch = {"headless": True, "args": browser_args, "chromium_sandbox": True, "env": clean_env}
            if executable:
                launch["executable_path"] = executable
            browser = playwright.chromium.launch(**launch)
            context = browser.new_context(
                java_script_enabled=True, offline=True,
                service_workers="block",
                accept_downloads=False,
            )
            context.route("**/*", abort_external)
            context.route_web_socket("**/*", lambda ws: ws.close())
            page = context.new_page()
            page.set_default_timeout(6500)
            if not page.evaluate("""() => document.createElement('video').canPlayType(
                    'video/mp4; codecs="avc1.42E01E"')"""):
                raise RuntimeError("Organizer Chromium lacks H.264 playback support")
            _ensure_text_rendering(page)
            page.goto(report_url, wait_until="domcontentloaded", timeout=30000)
            page.evaluate("() => document.fonts.ready.then(() => true)")
            opened_ok = page.evaluate("location.protocol === 'file:'") and bool(
                page.locator("body").inner_text().strip()
            )
            embedded = page.locator("script#structured-findings").text_content()
            if embedded is None or json.loads(embedded) != document:
                visible_ok = False
                errors.append("embedded findings differ from findings.json")

            by_id = {row['record_id']:row for row in document['findings']}
            for record_id in expected_ids:
                row = by_id[record_id]
                anchor = json.dumps(row['report_anchor'], ensure_ascii=False)
                nav = page.locator('a[href='+json.dumps('#'+row['report_anchor'], ensure_ascii=False)+']').first
                section = page.locator('[id='+anchor+']').first
                links = page.locator(f'a[data-record="{record_id}"][data-evidence]')
                if not section.count() or not links.count():
                    navigation_ok = playback_ok = visible_ok = False
                    errors.append(record_id+" has no section or evidence links")
                    continue
                try:
                    if nav.count():
                        nav.click(timeout=5000)
                        target = page.evaluate("decodeURIComponent(location.hash.slice(1))")
                        if target != row['report_anchor']:
                            navigation_ok = False
                            errors.append(record_id+" navigation does not point to its anchor")
                    else:
                        section.scroll_into_view_if_needed()
                    if not section.is_visible():
                        navigation_ok = False
                        errors.append(record_id+" anchor did not reveal its section")
                except PlaywrightError:
                    if page.is_closed() or not browser.is_connected():
                        raise
                    navigation_ok = False
                    errors.append(record_id+" navigation control failed")
                text = section.inner_text()
                try:
                    displayed = json.loads(section.locator('pre').first.inner_text()) if section.locator('pre').count() else None
                except ValueError:
                    displayed = None
                consistent = (displayed == row if isinstance(displayed, dict) else all(
                    ' '.join(str(row[field]).split()) in ' '.join(text.split())
                    for field in ('observation', 'source_association', 'limitations')))
                if not section.is_visible() or not consistent:
                    visible_ok = False
                    errors.append(record_id+" visible conclusion differs from JSON")
                for focus in row['evidence_focus']:
                    options = [link for link in links.all() if link.is_visible()
                               and link.get_attribute('data-evidence') == focus['evidence_id']
                               and '#t=' in (link.get_attribute('href') or '')]
                    if not options:
                        navigation_ok = playback_ok = False
                        errors.append(record_id+" has no visible local evidence fragment")
                        continue
                    # The contract permits direct links as well as inline <video>. Test the
                    # actual linked fragment, not an unrelated first video or time zero.
                    href = options[0].evaluate('link => link.href')
                    url = urlsplit(href)
                    if (url.scheme != 'file' or not Path(url2pathname(url.path)).resolve().is_relative_to(submission)):
                        navigation_ok = playback_ok = False
                        errors.append(record_id+" evidence link leaves the delivery")
                        continue
                    try:
                        advanced = page.evaluate("""async href => {
                            const v = document.createElement('video'); v.muted = true; v.src = href;
                            const [start, end] = href.split('#t=')[1].split(',').map(Number);
                            try {
                                return await Promise.race([
                                  (async () => { await v.play(); const a=v.currentTime;
                                    await new Promise(r => setTimeout(r, 500));
                                    return v.readyState>=2 && !v.error && v.duration>0 &&
                                      a>=start-.12 && a<end && v.currentTime>a+.01; })(),
                                  new Promise(r => setTimeout(() => r(false), 8000))
                                ]);
                            } catch (_) {return false;}
                            finally {v.pause(); v.removeAttribute('src'); v.load();}
                        }""", href)
                    except PlaywrightError:
                        if page.is_closed() or not browser.is_connected():
                            raise
                        advanced = False
                    if not advanced:
                        playback_ok = False
                        errors.append(record_id+" linked video did not advance at the requested fragment")

            context.close()
            browser.close()
    except PlaywrightError as exc:
        raise RuntimeError("Isolated browser run failed: " + type(exc).__name__) from exc

    if _external_urls(report):
        opened_ok = False
        errors.append("report contains an external runtime URL")
    detail = "; ".join(errors[:8]) if errors else "all 17 records checked in an offline browser"
    return {
        BROWSER_IDS[0]: _observation(
            opened_ok,
            "file:// report opened with network requests blocked"
            + ("" if opened_ok else ". " + detail),
        ),
        BROWSER_IDS[1]: _observation(
            navigation_ok,
            "Checked report navigation and local evidence fragments for all 17 records"
            + ("" if navigation_ok else ". " + detail),
        ),
        BROWSER_IDS[2]: _observation(
            playback_ok,
            "Loaded and advanced the linked evidence video for all 17 records"
            + ("" if playback_ok else ". " + detail),
        ),
        BROWSER_IDS[3]: _observation(
            visible_ok,
            "Compared the visible per-record conclusion and embedded JSON in the browser"
            + ("" if visible_ok else ". " + detail),
        ),
    }


def measure(task, submission, work_dir):
    """Return a host_record accepted by the two OmniEcho score adapters.

    The task path is resolved after private organizer files have been overlaid.
    The submission is sealed and work_dir is an external writable directory.
    """
    task = Path(task).resolve()
    submission = Path(submission).resolve()
    work_dir = Path(work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    checklist = task / "tests" / "judge_prompts" / "checklist.json"
    if not checklist.is_file():
        raise RuntimeError("Active private checklist is unavailable")
    expected = bindings(task, submission, checklist)
    coverage, document, validation, report = _static_delivery(task, submission)
    browser = _browser_measurement(submission, work_dir, coverage, document, report)
    if bindings(task, submission, checklist) != expected:
        raise RuntimeError("Submission changed during browser measurements")
    process = _observation(
        validation["valid"],
        "Host revalidated the source SHA-256, all 17 source-bound records, "
        "four-channel evidence samples, report JSON binding and local previews "
        "from the same organizer incident file",
    )
    record = {
        "bindings": expected,
        "observations": {**browser, PROCESS_ID: process},
        "status": "completed",
        "validation_only": True,
        "formal_eligible": False,
        "judge_policy": POLICY,
        "model": MODEL,
        "thinkingLevel": "HIGH",
    }
    if set(record["observations"]) != REQUIRED_IDS:
        raise AssertionError("Host measurement key set changed")
    (work_dir / "echo_host_record.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return record


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("task", type=Path)
    parser.add_argument("submission", type=Path)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        output = measure(args.task, args.submission, args.work_dir)
    except (OSError, RuntimeError, ValueError) as exc:
        print(json.dumps({
            "status": "infrastructure_error",
            "score": None,
            "error": str(exc)[:500],
        }, ensure_ascii=False))
        raise SystemExit(2)
    print(json.dumps(output, ensure_ascii=False))
