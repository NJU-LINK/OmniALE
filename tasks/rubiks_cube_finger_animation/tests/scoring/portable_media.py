"""Portable media paths and printf image sequences for the native timeline."""
from pathlib import Path
import re


class InvalidProject(ValueError):
    pass


IMAGES = {'.png', '.jpg', '.jpeg', '.tif', '.tiff', '.exr'}
MEDIA_SUFFIXES = {'.mp4', '.mov', '.mkv', '.avi', '.webm', '.wav', '.aif', '.aiff', '.flac', '.ogg'} | IMAGES
TEMPLATE = re.compile(r'([^%]*)%(?:0([1-9][0-9]?))?d([^%]+)')


def split_resource(text):
    """Separate MLT's numeric sequence offset from the on-disk path. Never parse a URL."""
    if not isinstance(text, str) or not text.strip():
        raise InvalidProject('Invalid local resource')
    path, mark, parameter = text.partition('?')
    if not mark:
        return path, None
    if (not re.fullmatch(r'begin=[0-9]{1,10}', parameter)
            or int(parameter[6:]) > 2**31 - 1 or Path(path).suffix.lower() not in IMAGES
            or not TEMPLATE.fullmatch(Path(path).name)):
        raise InvalidProject('Invalid image sequence parameter')
    return path, int(parameter[6:])


def confined_target(text, base, root, extra=None):
    if any(c in text for c in (':', '\\', '\x00')) or text.startswith('/'):
        raise InvalidProject('A media or font resource is not relative')
    target = (base / text).resolve()
    if not (target.is_relative_to(root) or target == extra):
        raise InvalidProject('Resource escapes the allowed portable media directory')
    return target


def directory_images(directory, root):
    """A directory is shorthand only when its media form one numbered image family."""
    paths, family, digits = [], set(), set()
    for path in directory.iterdir():
        if path.suffix.lower() not in MEDIA_SUFFIXES:
            continue
        frame = re.fullmatch(r'(.*?)([0-9]+)', path.stem)
        if (path.suffix.lower() not in IMAGES or not frame or not path.is_file()
                or path.is_symlink() or not path.resolve().is_relative_to(root)):
            raise InvalidProject('Ambiguous camera sequence directory')
        family.add((frame[1], path.suffix))
        digits.add(frame[2])
        paths.append(path)
    width = min(map(len, digits), default=0)
    if len(family) != 1 or any(d != str(int(d)).zfill(width) for d in digits):
        raise InvalidProject('Camera directory must identify a single image sequence')
    return paths


def dependency_present(delivery, path):
    """A confirmed printf sequence in the media directory is a real dependency."""
    if (delivery / path).exists():
        return True
    if '%' not in Path(path).name:
        return False
    try:
        path_value(path, delivery, delivery.resolve() / 'post/media', IMAGES)
    except InvalidProject:
        return False
    return True


def mapped_cameras(metadata, delivery, warnings=None):
    """Resolve declared clips once per stage and require unambiguous, confined bindings."""
    warnings = [] if warnings is None else warnings
    post = metadata['postproduction']
    records = post['cameras']
    if isinstance(records, dict) and 'name' in records and 'media' in records:
        warnings.append('postproduction.cameras: single camera record')
        records = [records]
    if not isinstance(records, list) or not records:
        raise InvalidProject('postproduction.cameras must be a nonempty list')
    cameras = {}
    root = delivery.resolve() / 'post/media'
    for i, item in enumerate(records):
        field = f'postproduction.cameras[{i}]'
        name = item['name']
        if not isinstance(name, str) or not name.strip() or len(name) > 255:
            raise InvalidProject(f'{field}.name is not a usable Blender camera name')
        listed = item['media']
        if isinstance(listed, str):
            warnings.append(f'{field}.media: single clip path')
            listed = [listed]
        if listed == []:
            warnings.append(f'{field}.media: empty camera bin')
            continue
        if not isinstance(listed, list) or not listed:
            raise InvalidProject(f'{field}.media must list the camera clips')
        for j, path in enumerate(listed):
            try:
                filename, begin = split_resource(path)
                target = confined_target(filename, delivery, root)
                if target.is_dir() and begin is None:
                    targets = directory_images(target, root)
                else:
                    target = path_value(path, delivery, root, MEDIA_SUFFIXES, allow_missing=True)
                    if '%' in target.name:
                        # Expand templates as well, to detect conflicts with per-frame lists.
                        targets = [target, *sequence_frames(target, root)]
                    elif target.is_file():
                        targets = [target]
                    else:
                        warnings.append(f'{field}.media[{j}]: missing listed clip')
                        continue
            except InvalidProject as exc:
                raise InvalidProject(f'{field}.media[{j}]: {exc}') from exc
            for source in targets:
                if cameras.setdefault(source, name) != name:
                    raise InvalidProject(f'{field}.media[{j}] is assigned to multiple cameras')
    if not cameras:
        raise InvalidProject('No camera binding has a local media source')
    return cameras, post.get('layout') if post.get('layout') in ('cuts', 'pip') else None


def sequence_index(target, root):
    match = TEMPLATE.fullmatch(target.name)
    if not match or target.suffix.lower() not in IMAGES or not target.parent.is_dir():
        return {}
    prefix, width, suffix = match.groups()
    pattern = re.compile(re.escape(prefix) + r'([0-9]+)' + re.escape(suffix))
    indexed = {}
    for path in target.parent.iterdir():
        frame = pattern.fullmatch(path.name)
        if not frame or frame[1] != str(int(frame[1])).zfill(int(width or 0)):
            continue
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
            raise InvalidProject('Unsafe image sequence frame')
        indexed[int(frame[1])] = path
    return indexed


def sequence_frames(target, root):
    indexed = sequence_index(target, root)
    return [indexed[number] for number in sorted(indexed)]


def clip_camera(values, cameras, root, first, count):
    """Resolve exactly the adopted interval, including the producer offset and the cut in-point."""
    filename, begin = split_resource(values['resource'])
    target = Path(filename)
    if '%' not in target.name or (target in cameras and begin is None and 'begin' not in values):
        if target not in cameras:
            raise InvalidProject('An active clip has no declared Blender camera')
        return cameras[target]
    if values.get('mlt_service') not in ('qimage', 'pixbuf'):
        raise InvalidProject('Cannot bind frames of this image sequence producer')
    indexed = sequence_index(target, root)
    if 'begin' in values:
        offset = values['begin']
        if (not re.fullmatch('[0-9]{1,10}', offset) or int(offset) > 2**31 - 1
                or (begin is not None and int(offset) != begin)):
            raise InvalidProject('Invalid or conflicting sequence start')
        begin = int(offset)
    if not indexed or not re.fullmatch(r'0*1(?:\.0+)?', values.get('ttl', '1')):
        raise InvalidProject('Cannot establish one image per timeline frame')
    start = (min(indexed) if begin is None else begin) + first
    names = set()
    for number in range(start, start + count):
        if number not in indexed:
            raise InvalidProject(f'Missing adopted image sequence frame {number}')
        if indexed[number] not in cameras:
            raise InvalidProject(f'No declared Blender camera for image sequence frame {number}')
        names.add(cameras[indexed[number]])
    if len(names) != 1:
        raise InvalidProject('Ambiguous camera binding for active image sequence')
    return names.pop()


def path_value(text, base, root, allowed, *, extra=None, allow_missing=False):
    filename, begin = split_resource(text)
    target = confined_target(filename, base, root, extra)
    if target.suffix.lower() not in allowed:
        raise InvalidProject('Resource escapes the allowed portable media directory')
    if '%' in target.name:
        indexed = sequence_index(target, root)
        if not indexed or (begin is not None and begin not in indexed):
            raise InvalidProject('Missing image-sequence resource')
    elif not target.is_file() and not allow_missing:
        raise InvalidProject('Missing portable resource')
    return target
