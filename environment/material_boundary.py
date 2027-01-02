"""Enforce the boundary between host provenance and agent input."""
import re
import struct
from pathlib import Path, PurePosixPath

PRIVATE_NAMES = {'licenses', 'sources.md', 'sources.json', 'source.json', 'source_credit.md',
                 'source-manifest.json', 'provenance.json', 'recipes.json', 'material-stage-plan.json'}
TEXT_SUFFIXES = {'.md', '.txt', '.json', '.toml', '.yaml', '.yml', '.html', '.css', '.js', '.py', '.xml', '.svg', '.srt', '.vtt'}
# These hosts and page IDs identify the frozen original media or the source collections.
SOURCE_REFERENCE = re.compile(rb'archive\.org/(?:details|download)/|bilibili\.com/|video\.zhongguoyuyan\.cn|fig-aerobic\.com|m-a-p\.ai/AutoMV|tryai\.dev/blog|KSC-20240809-MH-GEB01|av114281244789133|MF2-movie-facts-and-fibs', re.I)


def private_path(path):
    return any(part.casefold() in PRIVATE_NAMES for part in PurePosixPath(path).parts)


def reject_reference(data, label):
    if SOURCE_REFERENCE.search(data):
        raise ValueError(f'Original source reference in agent input: {label}')


def boxes(stream, start, end):
    position = start
    while position < end:
        stream.seek(position)
        header = stream.read(8)
        if len(header) != 8:
            raise ValueError('Truncated MP4 box')
        length, kind = struct.unpack('>I4s', header)
        header_size = 8
        if length == 1:
            length, = struct.unpack('>Q', stream.read(8))
            header_size = 16
        elif length == 0:
            length = end - position
        if length < header_size or position + length > end:
            raise ValueError('Invalid MP4 box length')
        yield position, length, kind, header_size
        position += length


def metadata_boxes(stream, length):
    for start, size, kind, header in boxes(stream, 0, length):
        if kind == b'moov':
            for child in boxes(stream, start + header, start + size):
                if child[2] in {b'udta', b'meta'}:
                    yield child
        elif kind in {b'udta', b'meta'}:
            yield start, size, kind, header


def strip_mp4_metadata(path):
    """Replace user metadata with free boxes of the same size, preserving media offsets."""
    with path.open('r+b') as stream:
        for start, size, _, header in list(metadata_boxes(stream, path.stat().st_size)):
            stream.seek(start + 4)
            stream.write(b'free')
            stream.seek(start + header)
            remaining = size - header
            while remaining:
                chunk = min(remaining, 65536)
                stream.write(bytes(chunk))
                remaining -= chunk


def check_agent_file(path, label):
    if private_path(label):
        raise ValueError(f'Host-only file in agent input: {label}')
    if path.suffix.lower() in TEXT_SUFFIXES:
        reject_reference(path.read_bytes(), label)
    elif path.suffix.lower() in {'.mp4', '.m4a', '.mov'}:
        with path.open('rb') as stream:
            for start, size, _, _ in list(metadata_boxes(stream, path.stat().st_size)):
                stream.seek(start)
                reject_reference(stream.read(size), label)


def check_agent_tree(base):
    for path in base.rglob('*'):
        label = path.relative_to(base).as_posix()
        if path.is_symlink() or private_path(label):
            raise ValueError(f'Unexpected host-only path in agent input: {label}')
        if path.is_file():
            check_agent_file(path, label)
