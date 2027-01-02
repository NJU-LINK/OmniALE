from pathlib import Path
import re
import unicodedata
from .paths import PUBLIC
import json

def load_spec(root=PUBLIC):
    return json.loads((Path(root) / 'subtitle_spec.json').read_text(encoding='utf-8'))


_WORD = r"[A-Z0-9]+(?:'[A-Z0-9]+)*"


def _canonical_text(text):
    text = unicodedata.normalize('NFKC', text).replace('\u2019', "'").replace('\u2018', "'")
    if '<' in text or '>' in text or '{' in text or '}' in text:
        raise ValueError('Markup is not permitted in captions')
    # Dotted initialisms have one spelling; ordinary words are never paraphrased.
    text = re.sub(r'\b(?:[A-Za-z]\.){2,}[A-Za-z]?\.?', lambda m: m[0].replace('.', ''), text)
    return text.upper()


def normalize(text):
    """Match transcript words independently of display punctuation."""
    return ' '.join(re.findall(_WORD, _canonical_text(text)))


def wrap(text, spec):
    """Wrap display tokens, counting each separated punctuation mark toward line width."""
    text = _canonical_text(text)
    if not re.search(_WORD, text):
        raise ValueError('A caption must contain words')
    lines = []
    for match in re.finditer(rf"({_WORD})|\S", text):
        token = match[0]
        if not match[1] and not unicodedata.category(token).startswith('P'):
            continue
        if len(token) > spec['max_characters_per_line']:
            raise ValueError('Word exceeds the line limit')
        if lines and len(lines[-1]) + 1 + len(token) <= spec['max_characters_per_line']:
            lines[-1] += ' ' + token
        else:
            lines.append(token)
    if len(lines) > spec['max_lines']:
        raise ValueError('Caption exceeds the line limit; do not split the assigned slot')
    return '\n'.join(lines)


def stamp_ms(text):
    m = re.fullmatch(r'(\d{2}):(\d{2}):(\d{2}),(\d{3})', text)
    if not m:
        raise ValueError('Expected HH:MM:SS,mmm')
    h, minute, sec, ms = map(int, m.groups())
    if minute >= 60 or sec >= 60:
        raise ValueError('Invalid time fields')
    return ((h * 60 + minute) * 60 + sec) * 1000 + ms


def ms_frame(ms, fps):
    return (2 * ms * fps + 1000) // 2000


def frame_stamp(frame, fps):
    ms = frame * 1000 // fps
    sec, ms = divmod(ms, 1000)
    minute, sec = divmod(sec, 60)
    h, minute = divmod(minute, 60)
    return f'{h:02}:{minute:02}:{sec:02},{ms:03}'
