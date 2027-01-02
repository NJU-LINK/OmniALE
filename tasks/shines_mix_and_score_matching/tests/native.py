"""Snapshot a REAPER delivery, open a separate copy, and render its mix and stems."""

from argparse import ArgumentParser
from configparser import ConfigParser
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time

from score_submission import TRACKS

SCRIPTS = Path(__file__).resolve().parent
EXPORTS = {Path('mix.wav'), Path('score_map.json'), *(Path('stems') / f'{track}.wav' for track in TRACKS)}
PLUGIN_PATHS = {
    'lv2path_linux': ('lv2',),
    'vstpath': ('vst', 'vst3'),
    'clap_path_linux-x86_64': ('clap',),
}
SYSTEM_LIBS = (Path('/usr/local/lib'), Path('/usr/lib'), Path('/usr/lib/x86_64-linux-gnu'))
EXIT_CODES = {'rendered': 0, 'delivery_error': 2, 'evaluation_error': 3}
FILE_RECORD = re.compile(rb"""^FILE\s+(?:"([^"]+)"|'([^']+)'|`([^`]+)`|([^\s]+))""")


class DeliveryError(Exception):
    pass


class NativeParser(ArgumentParser):
    def error(self, message):
        self.exit(EXIT_CODES['evaluation_error'], f'{self.prog}: {message}\n')


def snapshot(source, destination):
    """Copy the entire collected tree, materializing internal relative symlinks."""
    def copy(entry, target, parents=()):
        mode = entry.lstat().st_mode
        if stat.S_ISLNK(mode):
            link = entry.readlink()
            try:
                resolved = entry.resolve(strict=True)
            except (FileNotFoundError, NotADirectoryError, RuntimeError) as exc:
                raise DeliveryError(f'Broken or circular delivery link: {entry.relative_to(source)}') from exc
            if link.is_absolute() or not resolved.is_relative_to(source):
                raise DeliveryError(f'Delivery link must stay inside the directory: {entry.relative_to(source)}')
            if target.relative_to(destination) not in EXPORTS and resolved.relative_to(source) in EXPORTS:
                raise DeliveryError(f'Project dependency links to an export: {entry.relative_to(source)}')
            entry = resolved
            mode = entry.stat().st_mode
        if stat.S_ISDIR(mode):
            if entry in parents:
                raise DeliveryError(f'Circular delivery link: {target.relative_to(destination)}')
            target.mkdir()
            for child in entry.iterdir():
                if child.relative_to(source) in EXPORTS and (target / child.name).relative_to(destination) not in EXPORTS:
                    raise DeliveryError(f'Project dependency links to an export: {child.relative_to(source)}')
                copy(child, target / child.name, (*parents, entry))
        elif stat.S_ISREG(mode):
            shutil.copy2(entry, target)
        else:
            raise DeliveryError(f'Unsupported delivery entry: {target.relative_to(destination)}')

    copy(source, destination)


def check_project(project):
    if not project.is_file():
        raise DeliveryError(f'Missing editable REAPER project: {project.name}')
    with project.open('rb') as stream:
        header = stream.readline(4096).removeprefix(b'\xef\xbb\xbf').split()
        if not header or header[0] != b'<REAPER_PROJECT':
            raise DeliveryError(f'Invalid REAPER project document: {project.name}')
        stream.seek(max(0, project.stat().st_size - 4096))
        ending = stream.read().rstrip()
        if ending.splitlines()[-1:] != [b'>']:
            raise DeliveryError(f'Invalid REAPER project document: {project.name}')
        stream.seek(0)
        for line in stream:
            match = FILE_RECORD.match(line.lstrip())
            if not match:
                continue
            text = os.fsdecode(next(value for value in match.groups() if value is not None))
            path = Path(text.replace('\\', '/'))
            resolved = (project.parent / path).resolve()
            if (path.is_absolute() or re.match(r'^[A-Za-z]:', text)
                    or not resolved.is_relative_to(project.parent)):
                raise DeliveryError(f'Project source path must stay inside the delivery: {text}')
            if not resolved.is_file() or resolved.relative_to(project.parent) in EXPORTS:
                raise DeliveryError(f'Missing project source dependency: {text}')


def stage_project(delivery, work, project):
    isolated = work / 'isolated'
    def ignore_exports(path, names):
        folder = Path(path).relative_to(delivery)
        return [name for name in names if folder / name in EXPORTS]

    shutil.copytree(delivery, isolated, ignore=ignore_exports)
    copied = isolated / 'restored.rpp'
    if project.name != copied.name:
        if copied.exists():
            raise DeliveryError('Delivery contains two competing REAPER projects')
        (isolated / project.name).rename(copied)
    return copied


def setup_profile(cfg, work, isolated):
    """Keep evaluator preferences and scan the staged and image plug-in paths."""
    ini = ConfigParser(interpolation=None, strict=False, delimiters=('=',))
    ini.optionxform = str.lower
    with cfg.open(encoding='utf-8-sig') as stream:
        ini.read_file(stream)
    if 'REAPER' not in ini:
        ini.add_section('REAPER')
    settings = ini['REAPER']
    profile = work / 'profile'
    profile.mkdir()
    names = {'Effects', 'Data', 'lv2', 'vst', 'vst3', 'clap'}
    roots = {name: [] for name in names}
    for path, directories, _ in os.walk(isolated):
        for directory in sorted(names.intersection(directories)):
            directories.remove(directory)
            roots[directory].append(Path(path) / directory)
        directories.sort()
    for name in ('Effects', 'Data'):
        for source in roots[name]:
            for path in sorted(source.rglob('*')):
                if path.is_file():
                    target = profile / name / path.relative_to(source)
                    if target.exists():
                        raise DeliveryError(f'Duplicate {name} resource: {path.relative_to(source)}')
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)

    # The isolated copy and the evaluation image supply the plug-ins.
    search_paths = {}
    for key, plugin_dirs in PLUGIN_PATHS.items():
        paths = [str(path) for name in plugin_dirs for path in roots[name]]
        paths.extend(str(root / name) for root in SYSTEM_LIBS for name in plugin_dirs)
        search_paths[key] = paths
        settings[key] = ';'.join(paths)
    settings['renderclosewhendone'] = '4'
    settings.setdefault('linux_audio_mode', '2')
    staged_cfg = profile / 'reaper.ini'
    with staged_cfg.open('w', encoding='utf-8') as stream:
        ini.write(stream, space_around_delimiters=False)

    env = dict(os.environ)
    for key in ('VST_PATH', 'VST3_PATH'):
        env.pop(key, None)
    env.update(
        LV2_PATH=os.pathsep.join(search_paths['lv2path_linux']),
        CLAP_PATH=os.pathsep.join(search_paths['clap_path_linux-x86_64']),
        XDG_CONFIG_HOME=str(profile / 'config'),
        XDG_CACHE_HOME=str(profile / 'cache'),
        XDG_DATA_HOME=str(profile / 'data'),
        XDG_STATE_HOME=str(profile / 'state'),
    )
    return staged_cfg, env


def command(reaper, cfg):
    return [str(reaper.resolve()), '-newinst', '-nosplash', '-ignoreerrors', '-cfgfile', str(cfg)]


def run_lua(reaper, cfg, work, project, env):
    status = work / 'script.status'
    launcher = work / 'script.lua'
    launcher.write_text('''reaper.defer(function()
  local ok, message = xpcall(function()
    local _, opened = reaper.EnumProjects(-1, '')
    assert(opened == os.getenv('SLK_PROJECT'), 'REAPER did not open the isolated project')
    local data = dofile(assert(os.getenv('SLK_BUILD_DIR'))..'/project_data.lua')
    assert(type(data.voices) == 'table' and #data.voices > 0, 'Invalid evaluation stem list')
    local taps = {}
    local count = 0
    for i = 0,reaper.CountTracks(0)-1 do
      local _, name = reaper.GetTrackName(reaper.GetTrack(0,i))
      local voice = tonumber(name:match('^Voice_(%d%d)$') or '')
      if voice and voice >= 1 and voice <= #data.voices then
        taps[name] = true
        count = count + 1
      end
    end
    for i = 1,#data.voices do
      local name = string.format('Voice_%02d', i)
      if not taps[name] then return 'delivery_error\\nMissing required stem tap: '..name end
    end
    if count ~= #data.voices then return 'delivery_error\\nUnexpected number of stem taps' end
    dofile(assert(os.getenv('SLK_BUILD_LUA')))
    return 'ok\\n'..count
  end, debug.traceback)
  local path = assert(os.getenv('SLK_BUILD_DIR'))..'/script.status'
  local file = assert(io.open(path..'.tmp','w'))
  file:write(ok and message or ('evaluation_error\\n'..message))
  file:close()
  assert(os.rename(path..'.tmp',path))
  os.exit(ok and 0 or 1)
end)
''', encoding='utf-8')
    script = SCRIPTS / 'prepare_renders.lua'
    environment = dict(env, SLK_BUILD_DIR=str(work), SLK_BUILD_LUA=str(script),
                       SLK_PROJECT=str(project))
    args = [*command(reaper, cfg), str(project), str(launcher)]
    with (work / f'{script.stem}.log').open('w') as log, subprocess.Popen(
            args, stdout=log, stderr=subprocess.STDOUT, env=environment, cwd=project.parent) as proc:
        deadline = time.monotonic() + 120
        while not status.exists() and proc.poll() is None and time.monotonic() < deadline:
            time.sleep(.15)
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            # Some plug-ins leave a worker open after the script has finished.
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    check_loader_log(work / f'{script.stem}.log', project.parent)
    if not status.exists():
        raise RuntimeError(f'REAPER exited without a preparation receipt (exit {proc.returncode})')
    result, _, message = status.read_text(encoding='utf-8').partition('\n')
    if result == 'delivery_error':
        raise DeliveryError(message)
    if result != 'ok':
        raise RuntimeError(f'{script.name}: {message}')
    return int(message)


def prepare(reaper, cfg, project, work, project_data, duration=None):
    """Prepare render projects from a fresh working directory."""
    work = work.resolve()
    source = project.parent.resolve()
    delivery = work / 'delivery'
    if not source.is_dir():
        raise DeliveryError('Missing collected delivery directory')
    pending_delivery = work / '.incoming'
    snapshot(source, pending_delivery)
    pending_delivery.rename(delivery)
    staged_project = delivery / project.name
    check_project(staged_project)
    copied = stage_project(delivery, work, staged_project)
    staged_cfg, env = setup_profile(cfg, work, copied.parent)
    (work / 'stems').mkdir()
    shutil.copyfile(project_data, work / 'project_data.lua')
    env['SLK_RENDER_DIR'] = str(work)
    if duration is not None:
        env['SLK_DURATION'] = str(duration)
    count = run_lua(reaper, staged_cfg, work, copied, env)
    for path in (work / 'readback.tsv', copied.with_name('render-stems.rpp'),
                 copied.with_name('render-mix.rpp')):
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f'REAPER did not produce {path.name}')
    return staged_cfg, env, count


def render(reaper, cfg, work, kind, env, timeout):
    project = work / 'isolated' / f'render-{kind}.rpp'
    log_path = work / f'render_{kind}.log'
    try:
        with log_path.open('w') as log:
            subprocess.run([*command(reaper, cfg), '-renderproject', str(project)],
                           stdout=log, stderr=subprocess.STDOUT, env=env, cwd=project.parent,
                           check=True, timeout=timeout)
    finally:
        check_loader_log(log_path, project.parent)


def check_loader_log(path, isolated):
    # REAPER can continue and produce WAVs even when a dependency cannot load.
    first_failure = None
    with path.open(encoding='utf-8', errors='replace') as log:
        for line in log:
            _, marker, detail = line.partition('dlopen() failed:')
            if not marker:
                continue
            message = f'{path.name}: {line.strip()}'
            # The loader names the failing object before the diagnostic detail.
            failed_object = Path(detail.strip().partition(': ')[0])
            if failed_object.is_absolute() and failed_object.resolve().is_relative_to(isolated):
                raise DeliveryError(message)
            if first_failure is None:
                first_failure = message
    if first_failure is not None:
        raise RuntimeError(first_failure)


def write_result(work, status, message, stage):
    path = work / 'native_result.json'
    temporary = path.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump({'status': status, 'message': message, 'stage': stage}, stream, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)
    directory = os.open(work, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def main():
    parser = NativeParser(description=__doc__)
    for name in ('reaper', 'cfg', 'project', 'work', 'project_data'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--duration', type=float)
    parser.add_argument('--render-timeout-sec', type=int, default=240,
                        help='Timeout for each REAPER render command (default: 240 seconds).')
    parser.add_argument('--prepare-only', action='store_true')
    args = parser.parse_args()
    work = args.work.resolve()
    delivery = args.project.parent.resolve()
    try:
        if work.is_relative_to(delivery) or delivery.is_relative_to(work):
            raise RuntimeError('Work and collected delivery directories must be disjoint')
        work.mkdir(parents=True, exist_ok=True)
        if any(work.iterdir()):
            raise RuntimeError('Choose an empty native work directory')
        # Exclusive creation prevents concurrent runs from claiming the directory.
        (work / '.native-run').touch(exist_ok=False)
        write_result(work, 'evaluation_error', 'Native evaluation stopped before completion', 'startup')
    except (OSError, RuntimeError) as exc:
        print(f'evaluation_error: {exc}', file=sys.stderr)
        return EXIT_CODES['evaluation_error']

    stage = 'prepare'
    try:
        if args.render_timeout_sec <= 0:
            raise ValueError('--render-timeout-sec must be positive')
        if args.duration is not None and (not math.isfinite(args.duration) or args.duration <= 0):
            raise ValueError('--duration must be finite and positive')
        cfg, env, count = prepare(args.reaper, args.cfg, args.project, work, args.project_data, args.duration)
        if args.prepare_only:
            write_result(work, 'evaluation_error', 'Preparation only. No independent audio was rendered.', stage)
            return 0
        for kind in ('stems', 'mix'):
            stage = f'render_{kind}'
            render(args.reaper, cfg, work, kind, env, args.render_timeout_sec)
            outputs = ([work / 'mix.wav'] if kind == 'mix' else
                       [work / 'stems' / f'Track_{index:02d}.wav' for index in range(1, count + 1)])
            for output in outputs:
                if not output.is_file() or output.stat().st_size == 0:
                    raise RuntimeError(f'REAPER did not produce {output.relative_to(work)}')
        status, message = 'rendered', 'Isolated project readback and renders completed'
    except DeliveryError as exc:
        status, message = 'delivery_error', str(exc)
    except Exception as exc:
        status, message = 'evaluation_error', f'{type(exc).__name__}: {exc}'
    try:
        write_result(work, status, message, stage)
    except OSError as exc:
        print(f'evaluation_error: could not write the native result: {exc}', file=sys.stderr)
        return EXIT_CODES['evaluation_error']
    if status != 'rendered':
        print(f'{status}: {message}', file=sys.stderr)
    return EXIT_CODES[status]


if __name__ == '__main__':
    raise SystemExit(main())
