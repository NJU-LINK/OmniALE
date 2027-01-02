# BPGN-WR Submission Format

`game.bpgn` is a UTF-8 file containing a header, two board sections, and a result token. Cross-board actions are structured comments.

## Recording and replay

Use board coordinates from White's perspective.

Record pieces by their physical color and type, even if their movement rights change. A piece already removed from its source board may be handed over before its `cause` move is complete. The piece enters the receiving reserve at handover. Hand use, clock presses, and appeals are outside the move record.

## File structure

Use only the headers below and include each exactly once before the body. Keep the header names and fixed values. Set `Result` to the result of this game. The moves in this example illustrate the syntax only.

```bpgn
[Event "Task game"]
[Site "Provided video"]
[Date "????.??.??"]
[Round "-"]
[WhiteA "Rosenstein"]
[BlackA "Praggnanandhaa"]
[WhiteB "So"]
[BlackB "Aronian"]
[Variant "Bughouse"]
[WRFormat "BPGN-WR"]
[Result "*"]

{[%wr board A]}
1A. e4
1a. e5

{[%wr board B]}
1B. c4
1b. e6
*
```

The entire task receives zero points for invalid, missing, extra, duplicate or misplaced headers, an invalid, missing or repeated board section, variations, duplicate operation IDs, or an invalid, missing, repeated or inconsistent result. End the archive with one result token matching the `Result` header, followed by no further records. Malformed archive-level syntax, including unbalanced ordinary comments, malformed board directives and unrecognized `[%wr ...]` directives, also results in zero points. Ordinary braced notes are ignored as game records.

With the file structure intact, errors in a recognizable move or `give`/`take` action are handled at the record level. This includes an incorrect section or placement, invalid move notation or action fields, and a missing closing delimiter confined to an identifiable action record.

| Token | Meaning |
| --- | --- |
| `1-0` | A White and B Black win. |
| `0-1` | A Black and B White win. |
| `1/2-1/2` | Draw. |
| `*` | Unknown result. |

## Moves and half-moves

Prefix every move with its explicit number and board. Use `nA.` or `nB.` for White and `na.` or `nb.` for Black. On each board, White's nth move is half-move `2n−1` and Black's is `2n`. A reference such as `A:17` identifies half-move 17 on board A, written `9A.`.

A normal move, capture, castling move, en passant capture, drop, promotion, or capture with promotion each takes one half-move. Write the move number and SAN together on a single line. Each half-move has one move record. If a move cannot be determined, keep its actual position with `?`, for example `9A. ?`. Continue with the actual numbers for subsequent moves.

Use complete SAN as defined in [PGN §8.2.3](https://www.saremba.de/chessgml/standards/pgn/pgn-complete.htm#c8.2.3). Use `K/Q/R/B/N` for pieces and omit `P` for an ordinary pawn move. Include `x` for captures, any required origin disambiguation, `+` for check, `#` for mate under the match rules, and `=` before the promotion piece. Write `O-O` or `O-O-O` for castling. Write an en passant capture like any other pawn capture, without `e.p.`.

For a drop, write the piece type, `@`, and the destination square, for example `P@e6` or `N@f7`. Include `P` for a dropped pawn. Append the check or mate symbol when applicable.

## Cross-board actions

Put each structured comment on its own line within the affected board section, in the corresponding gap before, between, or after formal moves. The comment does not take a half-move.

| Action | Required fields | Board and event boundary |
| --- | --- | --- |
| `give` | `id at cause piece to` | Write on the receiving board when the giver relinquishes control and the recipient holds the piece or can freely retrieve it. |
| `take` | `id at cause square piece` | Write on the source board when the piece is removed from its source square. |

Replace each placeholder below with a value. Include each listed field once. Field order is unrestricted.

```text
{[%wr give id=<ID> at=<position> cause=<move> piece=<piece> to=<seat>]}
{[%wr take id=<ID> at=<position> cause=<move> square=<source-square> piece=<piece>]}
```

- `id` uses only `A–Z`, `a–z`, `0–9`, `_`, or `-`.
- `at` has the form `<board>:<k>.<j>`. `k` is the number of formal half-moves already played on that board and starts at zero. `j` counts actions in that gap starting at one, across both sides. Start a new count in each gap. For instance, `A:39.2` is the second action between half-moves 39 and 40 on A. Read `k` and `j` as separate integers, so `39.10` follows `39.9`. The board, gap, and index must agree with the actual placement and order of the comment.
- `cause` identifies the formal move that caused the action. Write an uppercase board letter, a colon, and a positive half-move number, for example `A:3`. If a move causes more than one action, record each separately.
- `piece` gives the physical color `w` or `b`, followed by `P/N/B/R/Q/K`, for example `bP`.
- `to` is `Aw`, `Ab`, `Bw`, or `Bb` for A White, A Black, B White, or B Black.
- `square` gives the source coordinate in lowercase, for example `f6`.

For gap placement, a move that stood in play is complete on its board when all of its required piece positions on that board have changed and all pieces placed there have first been released on their final squares. Clock presses do not set these boundaries.

Preserve the order within each board and the causal links between boards. Unrelated actions across boards need no total order. Ordinary braced comments may contain notes in addition to formal move and action records.
