"""Literal evidence extraction; rows and intervals are never rewritten."""
import re
EXPECTED_QUESTIONS = tuple(f"Q{number:02d}" for number in range(1, 11))

QUESTION_RE = re.compile(r"^##[ \t]+(Q\d{2})\b")
PIPE_RE = re.compile(r"(?<!\\)\|")
SEPARATOR_RE = re.compile(r":?-{3,}:?")
TIME_ATOM = r"\d{1,3}:[0-5]\d"
TIME_RE = re.compile(
    rf"(?<![\d:])(?P<start>{TIME_ATOM})"
    rf"(?:[ \t]*(?P<joiner>[–—−\-~～至到])[ \t]*(?P<end>{TIME_ATOM}))?"
    rf"(?![\d:])"
)


def seconds(token: str) -> int:
    minutes, second = token.split(":")
    return int(minutes) * 60 + int(second)


def table_cells(raw_text: str) -> list[dict]:
    """Return cells with spans relative to the untouched Markdown row."""
    delimiters = list(PIPE_RE.finditer(raw_text))
    return [
        {
            "columnIndex": index,
            "rawText": raw_text[left.end() : right.start()],
            "rowCharStart": left.end(),
            "rowCharEnd": right.start(),
        }
        for index, (left, right) in enumerate(
            zip(delimiters, delimiters[1:]), start=1
        )
    ]


def is_table_row(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("|") and stripped.endswith("|")


def is_separator(cells: list[dict]) -> bool:
    return bool(cells) and all(
        SEPARATOR_RE.fullmatch(cell["rawText"].strip()) for cell in cells
    )


def literal_intervals(raw_text: str, cells: list[dict], headers: list[str]) -> list[dict]:
    """Parse every literal occurrence, without merging or cropping intervals."""
    intervals = []
    for match in TIME_RE.finditer(raw_text):
        end_token = match.group("end")
        interval = {
            "start": seconds(match.group("start")),
            "end": seconds(end_token or match.group("start")),
            "point": end_token is None,
            "token": match.group(0),
            "startToken": match.group("start"),
            "endToken": end_token,
            "rowCharStart": match.start(),
            "rowCharEnd": match.end(),
        }
        containing_cell = next(
            (
                cell
                for cell in cells
                if cell["rowCharStart"] <= match.start()
                and match.end() <= cell["rowCharEnd"]
            ),
            None,
        )
        if containing_cell is not None:
            column_index = containing_cell["columnIndex"]
            interval["columnIndex"] = column_index
            interval["columnHeader"] = (
                headers[column_index - 1] if column_index <= len(headers) else None
            )
        intervals.append(interval)
    return intervals


def extract_sections(answer_text: str) -> tuple[str, dict]:
    lines = answer_text.splitlines(keepends=True)
    headings = [
        (index, match.group(1))
        for index, line in enumerate(lines)
        if (match := QUESTION_RE.match(line)) is not None
    ]
    actual_questions = tuple(question for _, question in headings)
    if actual_questions != EXPECTED_QUESTIONS:
        raise ValueError(f"Expected Q01-Q10 once each; found {actual_questions!r}")

    sections = {}
    for heading_index, (start, question) in enumerate(headings):
        end = headings[heading_index + 1][0] if heading_index + 1 < len(headings) else len(lines)
        row_evidence = []
        table_index = 0
        cursor = start
        while cursor < end:
            if not is_table_row(lines[cursor]):
                cursor += 1
                continue
            table_index += 1
            table_start = cursor
            while cursor < end and is_table_row(lines[cursor]):
                cursor += 1
            table_end = cursor
            all_cells = [
                table_cells(lines[line_index].rstrip("\r\n"))
                for line_index in range(table_start, table_end)
            ]
            has_header = len(all_cells) >= 2 and is_separator(all_cells[1])
            headers = (
                [cell["rawText"].strip() for cell in all_cells[0]] if has_header else []
            )
            for table_row_index, line_index in enumerate(
                range(table_start, table_end), start=1
            ):
                line = lines[line_index]
                raw_text = line.rstrip("\r\n")
                cells = all_cells[table_row_index - 1]
                row_type = (
                    "separator"
                    if is_separator(cells)
                    else "header"
                    if has_header and table_row_index == 1
                    else "data"
                )
                row_evidence.append(
                    {
                        "rowId": f"{question}.T{table_index:02d}.R{table_row_index:03d}",
                        "lineNumber": line_index + 1,
                        "rawText": raw_text,
                        "lineEnding": line[len(raw_text) :],
                        "rowType": row_type,
                        "tableIndex": table_index,
                        "tableRowIndex": table_row_index,
                        "conclusionId": cells[0]["rawText"].strip() if row_type == "data" and cells else None,
                        "cells": cells,
                        "intervals": literal_intervals(raw_text, cells, headers),
                    }
                )
        sections[question] = {
            "answer": "".join(lines[start:end]),
            "answerLineStart": start + 1,
            "answerLineEnd": end,
            "rowEvidence": row_evidence,
        }
    return "".join(lines[: headings[0][0]]), sections

