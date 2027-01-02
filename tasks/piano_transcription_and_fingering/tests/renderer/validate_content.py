"""Reject demonstrably malformed submissions without hiding evaluator failures."""
import gzip
import io
from pathlib import Path
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib
from content_error import ContentError


def xml(path, root=None):
    try:
        tree = ET.parse(path)
    except (ET.ParseError, LookupError, ValueError) as exc:
        raise ContentError('Malformed XML: '+Path(path).name) from exc
    if root and tree.getroot().tag != root:
        raise ContentError('Unexpected document root: '+Path(path).name)
    return tree.getroot()


def check_score(element):
    if element.tag != 'museScore':
        raise ContentError('Invalid MuseScore root')
    if element.get('version', '').startswith('4.'):
        raise ContentError('MuseScore 4 native format is not supported by bundled MuseScore 3')
    if element.find('Score/Staff/Measure') is None:
        raise ContentError('Missing native staff or measures')


def native_score(path):
    if path.suffix == '.mscx':
        check_score(xml(path, 'museScore'))
        return
    try:
        with zipfile.ZipFile(path) as archive:
            names = [n for n in archive.namelist() if n.endswith('.mscx')]
            if not names:
                raise ContentError('MSCZ contains no score')
            for name in names:
                if archive.getinfo(name).flag_bits & 1:
                    raise ContentError('Encrypted MuseScore project')
                check_score(ET.fromstring(archive.read(name)))
    except ContentError:
        raise
    except (zipfile.BadZipFile, ET.ParseError, EOFError, zlib.error, LookupError, ValueError, NotImplementedError) as exc:
        raise ContentError('Malformed MuseScore container') from exc


def blend(path):
    with path.open('rb') as stream:
        signature = stream.read(17)
    compressed=signature.startswith(b'\x1f\x8b')
    if compressed:
        try:
            with gzip.open(path, 'rb') as stream:
                signature = stream.read(17)
        except (gzip.BadGzipFile, EOFError, zlib.error) as exc:
            raise ContentError('Malformed compressed Blender header') from exc
    # Blender's Zstandard containers are opened by Blender itself. A valid
    # signature alone is never used to label a process crash as content failure.
    if signature.startswith(b'\x28\xb5\x2f\xfd'):
        return
    if len(signature) < 12 or signature[:7] != b'BLENDER':
        raise ContentError('Invalid Blender file header')
    if (
        len(signature) >= 17
        and signature[7:12] == b'17-01'
        and signature[12:13] in (b'v', b'V')
        and signature[13:17].isdigit()
    ):
        header_size = 17
        width = 32
        endian = '<' if signature[12:13] == b'v' else '>'
        length_offset, length_format = 16, 'q'  # LargeBHead8
    elif (
        signature[7:8] in (b'_', b'-')
        and signature[8:9] in (b'v', b'V')
        and signature[9:12].isdigit()
    ):
        header_size = 12
        width = 24 if signature[7:8] == b'-' else 20
        endian = '<' if signature[8:9] == b'v' else '>'
        length_offset, length_format = 4, 'I'
    else:
        raise ContentError('Malformed Blender file header')

    opener = gzip.open if compressed else open
    block_length = struct.Struct(endian + length_format)
    try:
        with opener(path, 'rb') as stream:
            stream.read(header_size)
            while True:
                header = stream.read(width)
                if len(header) != width:
                    raise ContentError('Truncated Blender block header')
                length, = block_length.unpack_from(header, length_offset)
                if length < 0:
                    raise ContentError('Negative Blender block length')
                if header[:4] == b'ENDB':
                    break
                remaining = length
                while remaining:
                    chunk = stream.read(min(remaining,1048576))
                    if not chunk:raise ContentError('Truncated Blender data block')
                    remaining -= len(chunk)
    except (gzip.BadGzipFile,EOFError,zlib.error) as exc:
        raise ContentError('Truncated compressed Blender data') from exc


def midi(path):
    import mido
    try:
        sequence = mido.MidiFile(file=io.BytesIO(Path(path).read_bytes()))
        if sequence.type == 2 or sequence.ticks_per_beat <= 0:
            raise ContentError('MIDI must have a shared positive beat timebase')
        for message in sequence:
            if message.type == 'set_tempo' and message.tempo <= 0:
                raise ContentError('Invalid MIDI tempo')
    except ContentError:
        raise
    except (EOFError, OSError, ValueError, LookupError, struct.error, OverflowError) as exc:
        raise ContentError('Malformed MIDI: '+Path(path).name) from exc


def pdf(path):
    with path.open('rb') as stream:
        if b'%PDF-' not in stream.read(1024):
            raise ContentError('Invalid PDF header')
