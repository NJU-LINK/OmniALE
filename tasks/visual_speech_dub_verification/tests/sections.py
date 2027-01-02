import re


def sections_by_id(text, ids):
    text = text.lstrip('\ufeff')
    known = set(ids)
    headings = []
    fence_char = None
    fence_len = 0
    pos = 0
    for line in text.splitlines(keepends=True):
        line_start = pos
        pos += len(line)
        stripped = line.lstrip(' \t')
        if fence_char is not None:
            close_m = re.match(r'^(`{3,}|~{3,})[ \t]*\r?\n?$', stripped)
            if close_m and close_m.group(1)[0] == fence_char and len(close_m.group(1)) >= fence_len:
                fence_char = None
                fence_len = 0
            continue
        open_m = re.match(r'^(`{3,}|~{3,})', stripped)
        if open_m:
            fence_char = open_m.group(1)[0]
            fence_len = len(open_m.group(1))
            continue
        head_m = re.match(r'^[ \t]*#{1,6}[ \t]+([A-Za-z][A-Za-z0-9_-]*)(?![A-Za-z0-9_-])[^\n]*', line)
        if head_m and head_m.group(1) in known:
            headings.append((head_m.group(1), line_start, pos))
    if len(headings) != len(known) or {h[0] for h in headings} != known:
        raise ValueError('Expected one heading per passage.')
    return {
        qid: text[end:headings[i + 1][1] if i + 1 < len(headings) else len(text)]
        for i, (qid, _, end) in enumerate(headings)
    }
