"""BPGN-WR syntax and local recovery; no chess-state inference."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

FORMAT = "BPGN-WR"
RESULTS = {"1-0", "0-1", "1/2-1/2", "*"}
MARKER = re.compile(r"([1-9]\d*)([AaBb])\.")
CAUSE = re.compile(r"[AB]:[1-9]\d*\Z")
POSITION = re.compile(r"([AB]):(0|[1-9][0-9]*)\.([1-9][0-9]*)\Z")
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]+\Z")
PIECE = re.compile(r"[wb][PNBRQK]\Z")
SQUARE = re.compile(r"[a-h][1-8]\Z")
SAN = re.compile(
    r"(?:O-O(?:-O)?|[PNBRQK]@[a-h][1-8]|"
    r"[a-h](?:x[a-h])?[1-8](?:=[NBRQ])?|"
    r"[KQRBN](?:[a-h][1-8]|[a-h]|[1-8])?x?[a-h][1-8])[+#]?\Z"
)
HEADER = re.compile(r'\[([A-Za-z][A-Za-z0-9_]*)\s+"((?:\\["\\]|[^"\\\n])*)"\s*\]\Z')
REQUIRED_HEADERS = (
    "Event", "Site", "Date", "Round", "WhiteA", "BlackA", "WhiteB", "BlackB",
    "Variant", "WRFormat", "Result",
)
FIELDS = {
    "give": {"id", "cause", "piece", "to"},
    "take": {"id", "cause", "square", "piece"},
}
# Evidence classifications belong to the private reference, not the submission.
REFERENCE_FIELDS = {
    "give": FIELDS["give"] | {"reason"},
    "take": FIELDS["take"],
}


def role(kind: str, fields: dict) -> str | None:
    if kind == "take":
        return "promotion-take"
    if kind == "give":
        return {"capture": "capture-delivery", "promotion-pawn": "promotion-pawn-delivery"}.get(fields.get("reason"))
    return None


@dataclass
class Issue:
    code: str
    line: int
    column: int
    message: str


@dataclass
class Move:
    index: int
    board: str
    ply: int
    san: str | None
    line: int
    column: int
    valid: bool
    errors: list[str] = field(default_factory=list)


@dataclass
class Operation:
    index: int
    kind: str
    fields: dict[str, str]
    board: str | None
    gap: int | None
    line: int
    column: int
    valid: bool
    errors: list[str] = field(default_factory=list)

@dataclass
class Game:
    headers: dict[str, str] = field(default_factory=dict)
    header_counts: dict[str, int] = field(default_factory=dict)
    moves: list[Move] = field(default_factory=list)
    operations: list[Operation] = field(default_factory=list)
    results: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    trailing_content: bool = False
    input_status: str = "read"
    board_sections: set[str] = field(default_factory=set)
    malformed_body_lines: set[int] = field(default_factory=set)

    @property
    def status(self) -> str:
        if self.input_status != "read":
            return self.input_status
        return "recovered" if self.issues else "ok"

    def report(self) -> dict:
        return {
            "status": self.status, "issues": [asdict(i) for i in self.issues],
            "moves": len(self.moves), "operations": len(self.operations),
            "board_sections": sorted(self.board_sections),
        }


LINE_ERRORS = {'invalid_record_line', 'duplicate_move_slot', 'split_move_line'}


def effective_records(game: Game) -> tuple[Game, set[int]]:
    """Keep written lines for diagnostics and identify usable single records."""
    records_per_line = Counter(record.line for record in (*game.moves, *game.operations))
    moves_per_slot = Counter((move.board, move.ply) for move in game.moves if 'wrong_board' not in move.errors)

    def check(record, duplicate=False):
        errors = list(record.errors)
        if records_per_line[record.line] > 1 or record.line in game.malformed_body_lines:
            errors.append('invalid_record_line')
        if duplicate:
            errors.append('duplicate_move_slot')
        return replace(record, valid=record.valid and not errors, errors=list(dict.fromkeys(errors)))

    return replace(game,
                   moves=[check(move, moves_per_slot[move.board, move.ply] > 1) for move in game.moves],
                   operations=[check(op) for op in game.operations]), set(records_per_line) | game.malformed_body_lines


def _tokens(text: str):
    """Yield tokens with offsets. A broken structured comment ends at its line."""
    i = 0
    while i < len(text):
        if text[i].isspace():
            i += 1
            continue
        start, c = i, text[i]
        if c == "{":
            end = text.find("}", i + 1)
            line_end = text.find("\n", i + 1)
            nested = text.find("{", i + 1)
            structured = text[i + 1:].lstrip().startswith("[%wr")
            limits = []
            if structured and line_end >= 0 and (end < 0 or line_end < end):
                limits.append(line_end)
            if nested >= 0 and (end < 0 or nested < end):
                limits.append(nested)
            if end < 0 or limits:
                limit = min(limits) if limits else len(text)
                anchor = re.search(r"(?<!\S)[1-9]\d*[AaBb]\.|\{\s*\[%wr", text[i + 1:limit])
                stop = i + 1 + anchor.start() if anchor else limit
                yield "broken_comment", text[i:stop], start, stop
                i = stop
            else:
                yield "comment", text[i + 1:end], start, end + 1
                i = end + 1
        elif c == "[":
            line_end = text.find("\n", i)
            stop = len(text) if line_end < 0 else line_end
            # Closing brackets inside quoted header values are ordinary text.
            quoted = escaped = False
            end = i
            while end < stop:
                ch = text[end]
                if escaped:
                    escaped = False
                elif ch == "\\" and quoted:
                    escaped = True
                elif ch == '"':
                    quoted = not quoted
                elif ch == "]" and not quoted:
                    break
                end += 1
            i = end + 1 if end < stop else stop
            yield "header", text[start:i], start, i
        elif c in "()}":
            yield c, c, i, i + 1
            i += 1
        elif c == ";":
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
            yield "semicolon", text[start:i], start, i
        elif (m := MARKER.match(text, i)) is not None:
            i = m.end()
            yield "marker", m.group(), start, i
        else:
            while i < len(text) and not text[i].isspace() and text[i] not in "{}[]();":
                i += 1
            # A bare ']' is a recoverable bad token as well.
            if i == start:
                i += 1
            yield "word", text[start:i], start, i


def parse(text: str) -> Game:
    text = text.removeprefix("\ufeff")
    game = Game()
    board = None
    gaps = {"A": 0, "B": 0}
    gap_operations = {}
    seen_boards = game.board_sections
    pending: Move | None = None
    variation = 0
    body_started = False
    newline_offsets = [-1] + [m.start() for m in re.finditer("\n", text)]

    def location(offset):
        from bisect import bisect_left
        line = bisect_left(newline_offsets, offset)
        return line, offset - newline_offsets[line - 1]

    def issue(code, offset, message):
        line, col = location(offset)
        game.issues.append(Issue(code, line, col, message))

    def finish_pending():
        nonlocal pending
        if pending is not None:
            pending.valid = False
            pending.errors.append("missing_san")
            game.issues.append(Issue("missing_san", pending.line, pending.column, "Missing SAN after explicit move number"))
            pending = None

    for kind, value, start, end in _tokens(text):
        if board is not None and (variation or kind == "("):
            game.malformed_body_lines.add(location(start)[0])
        if kind == "(":
            finish_pending()
            if not variation:
                issue("variation", start, "Variations are outside this format. Parenthesized records are ignored for scoring")
            variation += 1
            continue
        if kind == ")":
            if variation:
                variation -= 1
            else:
                issue("unmatched_parenthesis", start, "No matching opening parenthesis")
            continue
        if variation:
            continue
        if kind == "comment" and not value.strip().startswith("[%wr"):
            continue
        broken_operation = kind == "broken_comment" and re.match(
            r"\{\s*\[%wr\s+(?:give|take)(?=\s|\]|$)", value,
        ) is not None
        if kind in {"broken_comment", "semicolon", "}"} and not broken_operation:
            finish_pending()
            issue("bad_comment", start, "Invalid or unsupported comment")
            if board is not None:
                game.malformed_body_lines.add(location(start)[0])
            continue
        if kind == "header":
            finish_pending()
            m = HEADER.fullmatch(value)
            if not m:
                issue("bad_header", start, "Invalid header syntax")
                continue
            key, raw = m.groups()
            decoded = re.sub(r'\\(["\\])', r"\1", raw)
            if key not in REQUIRED_HEADERS:
                issue("unknown_header", start, f"Header {key} is outside the fixed template")
            game.header_counts[key] = game.header_counts.get(key, 0) + 1
            if key in game.headers:
                issue("duplicate_header", start, f"Duplicate header {key}")
            else:
                game.headers[key] = decoded
            if body_started:
                issue("late_header", start, "Header appears in the archive body")
            continue
        if kind == "comment" or broken_operation:
            finish_pending()
            body_started = True
            if game.results:
                game.trailing_content = True
            # Keep identifiable broken give/take records in the shared gap
            # sequence, but never count them as valid operations.
            raw = (value[1:] if broken_operation else value).strip()
            if not raw.endswith("]"):
                issue("bad_structure", start, "Structured comment is missing its closing bracket")
                raw = raw.rstrip("]")
            else:
                raw = raw[:-1]
            words = raw.split()
            if len(words) < 2 or words[0] != "[%wr":
                issue("bad_structure", start, "Invalid structured comment syntax")
                if board is not None:
                    game.malformed_body_lines.add(location(start)[0])
                continue
            name = words[1]
            if name == "board":
                if len(words) != 3 or words[2] not in gaps:
                    issue("bad_board", start, "Board must be A or B")
                    board = None
                else:
                    board = words[2]
                    if board in seen_boards:
                        issue("repeated_board", start, f"Duplicate board {board} section")
                    seen_boards.add(board)
                continue
            if name not in FIELDS:
                issue("unknown_operation", start, f"Unknown structured comment {name}")
                if board is not None:
                    game.malformed_body_lines.add(location(start)[0])
                continue
            fields, errors = {}, ["bad_comment"] if broken_operation else []
            for word in words[2:]:
                if "=" not in word:
                    errors.append("bad_field")
                    continue
                key, val = word.split("=", 1)
                if key in fields:
                    errors.append("duplicate_field")
                fields[key] = val
            if FIELDS[name] - fields.keys():
                errors.append("missing_field")
            allowed_fields = FIELDS[name] | {"at"}
            if fields.keys() - allowed_fields:
                errors.append("unknown_field")
            if board is None:
                errors.append("missing_board")
            before = text[text.rfind("\n", 0, start) + 1:start]
            line_end = text.find("\n", end)
            after = text[end:len(text) if line_end < 0 else line_end]
            if before.strip() or after.strip():
                errors.append("not_standalone")
            if not value.strip().endswith("]"):
                errors.append("bad_structure")
            if name in {"give", "take"}:
                gap_key = board, gaps.get(board)
                ordinal = gap_operations.get(gap_key, 0) + 1
                # Every written operation occupies its gap slot, including
                # invalid ones; a bad at must not renumber later operations.
                gap_operations[gap_key] = ordinal
                position = POSITION.fullmatch(fields.get("at", ""))
                if not position or position.groups() != (board, str(gaps.get(board)), str(ordinal)):
                    errors.append("position")
                if not IDENTIFIER.fullmatch(fields.get("id", "")):
                    errors.append("invalid_id")
                if not CAUSE.fullmatch(fields.get("cause", "")):
                    errors.append("invalid_cause")
                if not PIECE.fullmatch(fields.get("piece", "")):
                    errors.append("invalid_piece")
                if name == "give":
                    if fields.get("to") not in {"Aw", "Ab", "Bw", "Bb"}:
                        errors.append("invalid_to")
                    elif board != fields["to"][0]:
                        errors.append("wrong_board")
                elif not SQUARE.fullmatch(fields.get("square", "")):
                    errors.append("invalid_square")
            for error in dict.fromkeys(errors):
                message = f"{name}: {error}"
                if error == "position":
                    expected = f"{board}:{gaps.get(board)}.{ordinal}"
                    message += f"; expected at={expected}, got {fields.get('at')!r}"
                issue(error, start, message)
            line, col = location(start)
            gap = gaps.get(board)
            game.operations.append(Operation(len(game.operations), name, fields, board, gap, line, col, not errors, errors))
            continue
        if kind == "marker":
            finish_pending()
            body_started = True
            if game.results:
                game.trailing_content = True
            number, label = MARKER.fullmatch(value).groups()
            move_board = label.upper()
            try:
                ply = 2 * int(number) - int(label.isupper())
                # Doubling the move number may exceed the decimal limit in the receipt.
                str(ply)
            except ValueError:
                issue("invalid_move_number", start, "Move number is too long to represent a ply")
                game.malformed_body_lines.add(location(start)[0])
                gaps[move_board] = None
                continue
            errors = []
            if move_board != board:
                errors.append("wrong_board")
                issue("wrong_board", start, "The explicit move board does not match the current board section")
            if gaps[move_board] is not None and ply <= gaps[move_board]:
                issue("move_order", start, "Repeated or decreasing board move number. Scoring retains submission order")
            # Missing plies are kept as missing, never renumbered or synthesized.
            gaps[move_board] = ply
            line, col = location(start)
            pending = Move(len(game.moves), move_board, ply, None, line, col, not errors, errors)
            game.moves.append(pending)
            continue
        if kind == "word" and value in RESULTS:
            finish_pending()
            body_started = True
            game.results.append(value)
            if len(game.results) > 1:
                issue("duplicate_result", start, "Duplicate result in the archive body")
            continue
        if kind == "word" and pending is not None:
            pending.san = value
            if location(start)[0] != pending.line:
                pending.valid = False
                pending.errors.append("split_move_line")
                issue("split_move_line", start, "The move number and SAN must be on the same line")
                game.malformed_body_lines.add(location(start)[0])
            if value != "?" and not SAN.fullmatch(value):
                pending.valid = False
                pending.errors.append("invalid_san")
                issue("invalid_san", start, f"Incomplete or invalid SAN: {value}")
            pending = None
        else:
            issue("unexpected_token", start, f"Content with no corresponding explicit move number: {value}")
            if board is not None:
                game.malformed_body_lines.add(location(start)[0])
            if game.results:
                game.trailing_content = True
    finish_pending()
    if variation:
        issue("unclosed_variation", len(text), "Unclosed variation. No mainline was selected from it")
    for key in REQUIRED_HEADERS:
        if key not in game.headers:
            issue("missing_header", 0, f"Missing header {key}")
    for key, expected in (("WRFormat", FORMAT), ("Variant", "Bughouse"),
                          ("Event", "Task game"), ("Site", "Provided video"),
                          ("Date", "????.??.??"), ("Round", "-"),
                          ("WhiteA", "Rosenstein"), ("BlackA", "Praggnanandhaa"),
                          ("WhiteB", "So"), ("BlackB", "Aronian")):
        if key in game.headers and game.headers[key] != expected:
            issue("header_value", 0, f"{key} must be {expected}")
    if game.headers.get("Result") not in RESULTS:
        issue("invalid_result", 0, "Invalid Result header value")
    if len(game.results) != 1:
        issue("missing_or_multiple_result", len(text), "The archive body must contain exactly one terminating result")
    elif game.results[0] != game.headers.get("Result"):
        issue("result_mismatch", len(text), "The header result and body result do not agree")
    if game.trailing_content:
        issue("after_result", len(text), "Records follow the terminating result")
    for missing in {"A", "B"} - seen_boards:
        issue("missing_board", 0, f"Missing board {missing} section")

    by_id: dict[str, list[Operation]] = {}
    for op in game.operations:
        if "id" in op.fields:
            by_id.setdefault(op.fields["id"], []).append(op)
    for ident, ops in by_id.items():
        if len(ops) > 1:
            for op in ops[1:]:
                game.issues.append(Issue("duplicate_id", op.line, op.column, f"Duplicate operation ID {ident}"))
    moves = {f"{m.board}:{m.ply}" for m in game.moves}
    for op in game.operations:
        cause = op.fields.get("cause", "")
        if CAUSE.fullmatch(cause) and cause not in moves:
            game.issues.append(Issue("unresolved_cause", op.line, op.column, f"Cannot find the cause move {cause}"))
    return game


def parse_file(path: str | Path) -> Game:
    try:
        return parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError) as exc:
        status = "missing" if isinstance(exc, FileNotFoundError) else "unreadable"
        return Game(input_status=status, issues=[Issue(status, 1, 1, str(exc))])
