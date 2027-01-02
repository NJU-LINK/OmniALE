"""Joint two-board replay of retained moves and physical piece transfers.

Captured material stays in transit until give. Promotion, its pawn delivery
and its replacement take may interleave with actions on the neighbor board.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
import re
import chess

try:
    from .bpgn import CAUSE, PIECE, SQUARE, SAN, LINE_ERRORS, Game, Move, Operation, effective_records
except ImportError:
    from bpgn import CAUSE, PIECE, SQUARE, SAN, LINE_ERRORS, Game, Move, Operation, effective_records

DROP = re.compile(r'([PNBRQ])@([a-h][1-8])([+#]?)\Z')

class CannotExecute(ValueError):
    pass

class WaitingForDependency(CannotExecute):
    pass


class CannotAssess(CannotExecute):
    """Missing action data prevents a physical legality decision."""
    pass

@dataclass
class State:
    boards: dict = field(default_factory=lambda:{b:chess.Board() for b in 'AB'})
    pockets: dict = field(default_factory=lambda:{s:Counter() for s in ['Aw','Ab','Bw','Bb']})
    transit: dict = field(default_factory=dict)
    promotions: dict = field(default_factory=dict)
    terminal_move: str | None = None
    strict_san: bool = True
    captures: dict = field(default_factory=dict)
    pocket_sources: dict = field(default_factory=lambda:{s:{} for s in ['Aw','Ab','Bw','Bb']})
    last_moves: dict = field(default_factory=dict)
    last_drop: tuple | None = None

    def copy(self):
        return State(boards={b:p.copy(stack=False) for b,p in self.boards.items()},
                     pockets={s:Counter(p) for s,p in self.pockets.items()},transit=dict(self.transit),
                     promotions={c:dict(p) for c,p in self.promotions.items()},
                     terminal_move=self.terminal_move,strict_san=self.strict_san,
                     captures={c:dict(p) for c,p in self.captures.items()},
                     pocket_sources={s:{code:set(sources) for code,sources in p.items()}
                                     for s,p in self.pocket_sources.items()},
                     last_moves=dict(self.last_moves),last_drop=self.last_drop)

def piece_code(piece):
    return ('w' if piece.color else 'b')+piece.symbol().upper()

def seat(board,color):
    return board+('w' if color else 'b')

def other(board):
    return 'B' if board=='A' else 'A'

def removable_piece(board,square):
    piece=board.piece_at(square)
    if piece is None:
        raise CannotExecute('The source square is empty')
    return piece

def remove_piece(board,square):
    p=removable_piece(board,square)
    board.remove_piece_at(square)
    board.castling_rights &= ~chess.BB_SQUARES[square]
    return p

def has_blocking_drop(board):
    """Can a future supplied piece interpose? No material is credited here."""
    # Any non-pawn blocking square can hold a knight; using this one type
    # also covers a blocker on a back rank without inventing a pawn drop.
    for square in chess.scan_forward(~board.occupied & chess.BB_ALL):
        p=board.copy(stack=False)
        p.set_piece_at(square,chess.Piece(chess.KNIGHT,p.turn))
        if not p.is_check():
            return True
    return False

def check_suffix(board):
    if not board.is_check():
        return ''
    # WR permits waiting for a possible blocking supply even with no piece
    # currently in hand. A single-board ordinary-chess mate test is insufficient.
    return '+' if any(board.generate_legal_moves()) or has_blocking_drop(board) else '#'

def record_completion(state,record,suffix,captured=None):
    cause=f'{record.board}:{record.ply}'
    if suffix=='#':
        previous=state.last_moves.get(record.board)
        state.terminal_move=cause
        state.last_drop=None
        # WBN permits only the mated player's partner, already on turn, to
        # drop the physical piece captured on the immediately preceding move.
        if previous is not None and previous[0]==f'{record.board}:{record.ply-1}' and previous[1]:
            source,code=previous
            neighbor=other(record.board)
            recipient=seat(neighbor,state.boards[neighbor].turn)
            if recipient==neighbor+code[0]:
                state.last_drop=(recipient,code,(source,'capture'))
    state.last_moves[record.board]=(cause,captured)

def staged_move(board,record):
    """Resolve a move before landing; king safety is checked at completion.

    A neighbor's promotion can remove an attacking piece between the release
    of a captured piece and the mover's final placement.
    """
    san=(record.san or '').rstrip('+#')
    try:
        return board.parse_san(san)
    except ValueError:
        match=re.fullmatch(r'([KQRBN]?)([a-h]?[1-8]?)x?([a-h][1-8])(?:=([NBRQ]))?',san)
        if match is None:
            raise CannotExecute('Could not parse the staged move')
        symbol,origin,target,promote=match.groups()
        typ=chess.PIECE_SYMBOLS.index((symbol or 'P').lower())
        promotion=chess.PIECE_SYMBOLS.index(promote.lower()) if promote else None
        candidates=[m for m in board.generate_pseudo_legal_moves()
                    if board.piece_type_at(m.from_square)==typ
                    and all(c in chess.square_name(m.from_square) for c in origin)
                    and m.to_square==chess.parse_square(target) and m.promotion==promotion]
        if len(candidates)>1:
            raise CannotAssess('Several pieces could make the staged move')
        if not candidates:
            raise CannotExecute('The piece making the staged move could not be uniquely identified')
        return candidates[0]

def completion_base(board,pending):
    """Check the intended move against the actual state at final placement."""
    preview=board.copy(stack=False)
    code=pending['piece']
    mover=chess.Piece.from_symbol(code[1] if code[0]=='w' else code[1].lower())
    preview.set_piece_at(pending['from'],mover)
    if pending.get('victim') is not None:
        code=pending['victim']
        preview.set_piece_at(pending['victim_square'],
                            chess.Piece.from_symbol(code[1] if code[0]=='w' else code[1].lower()))
    move=chess.Move.from_uci(pending['uci'])
    if not preview.is_legal(move):
        raise CannotExecute('The staged move is illegal at final placement')
    return preview.san(move).rstrip('+#')

def begin_promotion(state:State,record:Move):
    """Release the actual pawn/capture before the replacement is taken.

    The promoting board remains on this half-move; its neighbor can receive
    the pawn, continue moving, then supply the replacement at its own gap.
    """
    if state.terminal_move is not None:
        raise CannotExecute(f'Checkmate at {state.terminal_move} ended the game. No further formal moves are allowed')
    cause=f'{record.board}:{record.ply}'
    if cause in state.promotions:
        raise CannotExecute('Promotion has already started')
    board=state.boards[record.board];color=board.turn
    expected=2*(board.fullmove_number-1)+int(not color)+1
    if not record.valid or record.ply!=expected:
        raise CannotExecute('Incorrect promotion move or side to move')
    move=staged_move(board,record)
    if not move.promotion or not board.is_pseudo_legal(move):
        raise CannotExecute('This promotion cannot begin')
    base=board.san(move).rstrip('+#')
    captured=board.piece_at(move.to_square)
    if captured is not None:
        if captured.piece_type==chess.KING:
            raise CannotExecute('A king cannot be captured')
        state.transit[(cause,'capture')]=piece_code(captured)
        remove_piece(board,move.to_square)
    remove_piece(board,move.from_square)
    state.transit[(cause,'promotion-pawn')]=('w' if color else 'b')+'P'
    state.promotions[cause]={'board':record.board,'color':color,
        'to':move.to_square,'piece_type':move.promotion,'base':base,
        'from':move.from_square,'piece':('w' if color else 'b')+'P',
        'victim':piece_code(captured) if captured is not None else None,
        'victim_square':move.to_square,'uci':move.uci()}

def execute_take(state:State,take:Operation):
    if take.kind!='take' or not take.valid:
        raise CannotExecute('Invalid take record')
    cause=take.fields.get('cause');pending=state.promotions.get(cause)
    if pending is None:
        last = state.last_moves.get(cause[0])
        if last is not None and int(last[0][2:]) >= int(cause[2:]):
            raise CannotExecute('The referenced move has finished. It is too late to take the promotion replacement')
        raise WaitingForDependency('No corresponding promotion is in progress')
    if 'taken' in pending:
        raise CannotExecute('A replacement has already been taken for this promotion')
    if take.board!=other(pending['board']):
        raise CannotExecute('The board or cause of the promotion take does not match')
    target=state.boards[take.board]
    square=chess.parse_square(take.fields['square']);piece=removable_piece(target,square)
    if (piece.color!=pending['color'] or piece.piece_type!=pending['piece_type']
            or piece.piece_type in [chess.PAWN,chess.KING]
            or piece_code(piece)!=take.fields['piece']):
        raise CannotExecute('The replacement from the partner board has the wrong piece identity')
    remove_piece(target,square)
    pending['taken']=piece_code(piece)

def finish_promotion(state:State,record:Move,take:Operation|None):
    if state.terminal_move is not None:
        raise CannotExecute(f'Checkmate at {state.terminal_move} ended the game. No further formal moves are allowed')
    cause=f'{record.board}:{record.ply}';pending=state.promotions[cause]
    if take is not None:
        if take.fields.get('cause')!=cause:
            raise CannotExecute('The take cause does not match the current promotion')
        execute_take(state,take)
    if 'taken' not in pending:
        raise CannotExecute('The promotion still lacks its replacement piece')
    piece=chess.Piece.from_symbol(pending['taken'][1] if pending['color'] else pending['taken'][1].lower())
    board=state.boards[record.board]
    if board.piece_at(pending['to']) is not None:
        raise CannotExecute('The promotion destination is occupied')
    base=completion_base(board,pending)
    board.set_piece_at(pending['to'],piece,promoted=True)
    king=board.king(pending['color'])
    if king is None or board.is_attacked_by(not pending['color'],king):
        raise CannotExecute('The moving side is still in check after promotion')
    board.ep_square=None;board.halfmove_clock=0
    if not pending['color']:board.fullmove_number+=1
    board.turn=not pending['color']
    suffix=check_suffix(board)
    expected=base+suffix
    if state.strict_san and record.san!=expected:
        raise CannotExecute(f'Full SAN mismatch: submitted {record.san}, position requires {expected}')
    del state.promotions[cause]
    record_completion(state,record,suffix,pending['victim'])

def begin_capture(state:State,record:Move):
    """Release captured material before the capturing piece finally lands."""
    if state.terminal_move is not None:
        raise CannotExecute('Checkmate ended the game. A new capture cannot begin')
    cause=f'{record.board}:{record.ply}'
    board=state.boards[record.board];color=board.turn
    expected=2*(board.fullmove_number-1)+int(not color)+1
    if not record.valid or record.ply!=expected or cause in state.captures:
        raise CannotExecute('The capture move is missing, has the wrong number, or has already begun')
    move=staged_move(board,record)
    if not board.is_capture(move) or move.promotion or not board.is_pseudo_legal(move):
        raise CannotExecute('This ordinary capture cannot begin')
    square=move.to_square
    if board.is_en_passant(move):square+=-8 if color else 8
    victim=removable_piece(board,square)
    if victim.piece_type==chess.KING:
        raise CannotExecute('A king cannot be captured')
    moving=removable_piece(board,move.from_square)
    pending={'board':record.board,'color':color,'to':move.to_square,
             'piece':piece_code(moving),'promoted':bool(board.promoted & chess.BB_SQUARES[move.from_square]),
             'base':board.san(move).rstrip('+#'),'from':move.from_square,
             'victim':piece_code(victim),'victim_square':square,'uci':move.uci()}
    remove_piece(board,square);remove_piece(board,move.from_square)
    if moving.piece_type==chess.KING:
        board.castling_rights &= ~(chess.BB_RANK_1 if color else chess.BB_RANK_8)
    state.transit[(cause,'capture')]=piece_code(victim)
    state.captures[cause]=pending

def finish_capture(state:State,record:Move):
    if state.terminal_move is not None:
        raise CannotExecute('Checkmate ended the game. A new capture cannot finish')
    cause=f'{record.board}:{record.ply}';pending=state.captures[cause]
    board=state.boards[record.board]
    if board.piece_at(pending['to']) is not None:
        raise CannotExecute('The capture destination is occupied')
    base=completion_base(board,pending)
    code=pending['piece'];piece=chess.Piece.from_symbol(code[1] if code[0]=='w' else code[1].lower())
    board.set_piece_at(pending['to'],piece,promoted=pending['promoted'])
    king=board.king(pending['color'])
    if king is None or board.is_attacked_by(not pending['color'],king):
        raise CannotExecute('The moving side is still in check after the capture')
    board.ep_square=None;board.halfmove_clock=0
    if not pending['color']:board.fullmove_number+=1
    board.turn=not pending['color']
    suffix=check_suffix(board)
    expected=base+suffix
    if state.strict_san and record.san!=expected:
        raise CannotExecute(f'Full SAN mismatch: submitted {record.san}, position requires {expected}')
    del state.captures[cause]
    record_completion(state,record,suffix,pending['victim'])

def execute_move(state:State,record:Move,take:Operation|None=None):
    board=state.boards[record.board]
    color=board.turn
    cause=f'{record.board}:{record.ply}'
    san=record.san
    drop=DROP.fullmatch(san or '')
    recipient=seat(record.board,color)
    if state.terminal_move is not None:
        eligible=state.last_drop
        if (drop is None or eligible is None or eligible[:2]!=(recipient,recipient[1]+drop[1])):
            raise CannotExecute(f'Checkmate at {state.terminal_move} ended the game. No further formal moves are allowed')
        if eligible[2] not in state.pocket_sources[recipient].get(eligible[1],set()):
            raise CannotExecute('The final drop must use the same piece captured immediately before checkmate and still available after physical delivery')
    if cause in state.captures:
        finish_capture(state,record)
        return
    if cause in state.promotions:
        finish_promotion(state,record,take)
        return
    if not record.valid or not san or san=='?':
        raise CannotExecute('Missing, invalid, or unknown move')
    if (record.ply%2==1)!=color:
        raise CannotExecute('Incorrect side to move or ply order')
    if any(len(board.pieces(chess.KING,c))!=1 for c in chess.COLORS):
        raise CannotExecute('Each side must have exactly one king on the board')
    captured_code=None
    if drop:
        if take is not None:
            raise CannotExecute('A drop cannot be linked to a promotion take')
        typ=chess.PIECE_SYMBOLS.index(drop[1].lower())
        square=chess.parse_square(drop[2])
        code=('w' if color else 'b')+drop[1]
        if board.piece_at(square) is not None:
            raise CannotExecute('The drop destination is occupied')
        if typ==chess.PAWN and chess.square_rank(square) in [0,7]:
            raise CannotExecute('A pawn cannot be dropped on the first or eighth rank')
        if state.pockets[recipient][code]<=0:
            raise WaitingForDependency('The pocket does not yet contain the dropped piece')
        state.pockets[recipient][code]-=1
        # Only one specific source is ever queried, for the final drop. Until
        # then each identical entity can survive a drop if any stock remains.
        # Depletion clears all possibilities before later gives add new ones.
        if not state.pockets[recipient][code]:
            state.pocket_sources[recipient].pop(code,None)
        elif state.terminal_move is not None:
            state.pocket_sources[recipient][code].discard(state.last_drop[2])
        board.push(chess.Move(square,square,drop=typ))
        king=board.king(color)
        if king is None or board.is_attacked_by(not color,king):
            raise CannotExecute('The moving side is still in check after the drop')
        suffix=check_suffix(board)
        if suffix=='#':
            raise CannotExecute('This match prohibits checkmate by a drop')
        expected=drop[1]+'@'+drop[2]+suffix
    else:
        try:
            move=board.parse_san(san.rstrip('+#'))
        except chess.AmbiguousMoveError as exc:
            raise CannotAssess('Ambiguous SAN leaves the moving piece undetermined: '+str(exc)) from exc
        except ValueError as exc:
            raise CannotExecute('SAN cannot be played in the current two-board position: '+str(exc)) from exc
        if not board.is_legal(move):
            raise CannotExecute('Illegal ordinary move')
        if move.promotion:
            if take is None:
                raise CannotExecute('The promotion lacks a take from the partner board')
            begin_promotion(state,record)
            finish_promotion(state,record,take)
            return
        elif take is not None:
            raise CannotExecute('A take was linked to a move without promotion')
        # SAN disambiguation is calculated before the ordinary move. A capture
        # is tracked by its actual physical type, including a taken replacement.
        expected_base=board.san(move).rstrip('+#')
        if board.is_capture(move):
            square=move.to_square
            if board.is_en_passant(move):
                square+=-8 if color else 8
            captured=removable_piece(board,square)
            if captured.piece_type==chess.KING:
                raise CannotExecute('The archive cannot record capture of a king')
            captured_code=piece_code(captured)
            state.transit[(cause,'capture')]=captured_code
        board.push(move)
        suffix=check_suffix(board)
        expected=expected_base+suffix
    if state.strict_san and san!=expected:
        raise CannotExecute(f'Full SAN mismatch: submitted {san}, position requires {expected}')
    if state.terminal_move is not None:
        state.last_drop=None
    record_completion(state,record,suffix,captured_code)

def execute_give(state:State,op:Operation):
    if op.kind!='give' or not op.valid:
        raise CannotExecute('Invalid handover record')
    cause=op.fields['cause'];code=op.fields['piece'];to=op.fields['to']
    candidates=[key for key,piece in state.transit.items() if key[0]==cause and piece==code]
    if not candidates:
        last = state.last_moves.get(cause[0])
        if (cause in state.captures or cause in state.promotions
                or last is not None and int(last[0][2:]) >= int(cause[2:])):
            raise CannotExecute('The cause move was played without releasing that physical piece for delivery')
        raise WaitingForDependency('The cause action has not produced that piece yet')
    if len(candidates)!=1:
        raise CannotAssess('Several pending pieces match the same cause and piece identity, so the piece cannot be identified uniquely')
    expected=other(cause[0])+code[0]
    if to!=expected or op.board!=to[0]:
        raise CannotExecute('Incorrect handover recipient')
    del state.transit[candidates[0]]
    state.pockets[to][code]+=1
    state.pocket_sources[to].setdefault(code,set()).add(candidates[0])

def _record_evidence(record, reason):
    address = {'board': record.board, 'line': record.line, 'column': record.column,
               'index': record.index, 'reason': reason}
    if isinstance(record, Move):
        return {**address, 'kind': 'move', 'ply': record.ply, 'san': record.san}
    return {**address, 'kind': record.kind, 'operation': record.fields.get('id')}


def _record_key(record):
    return ('move' if isinstance(record, Move) else record.kind, record.index)


def _waiting_for_drop_supply(game, state, record):
    drop = DROP.fullmatch(record.san or '')
    if drop is None:
        return False, False
    recipient = seat(record.board, state.boards[record.board].turn)
    code = recipient[1] + drop[1]
    gives = [op for op in game.operations if op.kind == 'give' and op.valid
             and op.fields['to'] == recipient and op.fields['piece'] == code]
    omitted = any(piece == code and other(cause[0]) == record.board
                  and not any(op.fields['cause'] == cause for op in gives)
                  for (cause, _), piece in state.transit.items())
    late = any(op.line > record.line for op in gives)
    return omitted, late


def _replay_game(game:Game,explanation=None,*,physical=False):
    """Find one complete legal interleaving of the submitted board sequences."""
    if not physical:
        # Header values, the result, and annotation IDs are checked separately.
        metadata_issues = {'bad_header', 'unknown_header', 'duplicate_header', 'late_header',
                           'missing_header', 'header_value', 'invalid_result',
                           'missing_or_multiple_result', 'result_mismatch', 'duplicate_result', 'duplicate_id'}
        issue = next((issue for issue in game.issues if issue.code not in metadata_issues), None)
        if game.input_status != 'read' or issue is not None:
            return {'status':'failed','first_inconsistency':{'reason':'The move or operation cannot be replayed as recorded','issue':vars(issue) if issue else None}}
        bad = next((r for r in (*game.moves, *game.operations) if not r.valid), None)
        if bad is not None:
            return {'status':'failed','first_inconsistency':_record_evidence(bad, 'No valid single-line record')}
    sequences={}
    for board in 'AB':
        moves=[m for m in game.moves if m.board==board]
        if not physical and [m.ply for m in moves]!=list(range(1,len(moves)+1)):
            return {'status':'failed','first_inconsistency':{'board':board,'reason':'The board mainline has nonconsecutive or duplicate numbering'}}
        ops=[o for o in game.operations if o.board==board]
        sequences[board]=sorted(moves+ops,key=lambda r:(r.line,r.column))
    failed=set();best_failure=None;explored=0;uncertainty=None
    executed = set()
    conflicts = {}

    def state_key(pos,state):
        return (pos,tuple(state.boards[b].fen(en_passant='fen') for b in 'AB'),
                tuple((s,tuple(sorted(p.items()))) for s,p in sorted(state.pockets.items())),
                tuple(sorted(state.transit.items())),
                tuple((c,tuple(sorted(p.items()))) for c,p in sorted(state.promotions.items())),
                tuple((c,tuple(sorted(p.items()))) for c,p in sorted(state.captures.items())),
                tuple((s,tuple((code,tuple(sorted(sources))) for code,sources in sorted(p.items())))
                      for s,p in sorted(state.pocket_sources.items())),
                tuple(sorted(state.last_moves.items())),state.terminal_move,state.last_drop)

    def search(pos,state,path):
        nonlocal best_failure,explored,uncertainty
        memo=state_key(pos,state)
        if memo in failed:
            return None
        explored+=1
        if all(pos[k]==len(sequences[b]) for k,b in enumerate('AB')):
            return state,path
        reasons=[]
        # A promotion may have started physically while an incoming give at
        # its preceding gap is still being delivered. Find the next formal
        # move without consuming those local operations.
        for k,b in enumerate('AB'):
            upcoming=next((x for x in sequences[b][pos[k]:] if isinstance(x,Move)),None)
            if upcoming is None or '=' not in (upcoming.san or '') or f'{b}:{upcoming.ply}' in state.promotions:
                continue
            if physical and (upcoming.ply != 2*(state.boards[b].fullmove_number-1)+int(not state.boards[b].turn)+1 or not upcoming.valid):
                continue
            early=state.copy()
            try:
                begin_promotion(early,upcoming)
            except CannotAssess as exc:
                if physical:
                    uncertainty={'board':b,'line':upcoming.line,'reason':str(exc)}
            except CannotExecute:
                pass
            else:
                answer=search(pos,early,path+[{'begin_promotion':f'{b}:{upcoming.ply}'}])
                if answer is not None:return answer
        for k,b in enumerate('AB'):
            if pos[k]>=len(sequences[b]):
                continue
            r=sequences[b][pos[k]]
            npos=list(pos);nstate=state.copy();description=None
            try:
                if physical:
                    _physical_record(r,nstate)
                if isinstance(r,Move):
                    cause=f'{b}:{r.ply}'
                    if '=' in (r.san or ''):
                        if not any(o.kind=='take' and o.fields.get('cause')==cause for o in game.operations):
                            error=CannotAssess if physical else CannotExecute
                            raise error('The submission omits the promotion take, so the replacement piece cannot be verified')
                        if cause not in nstate.promotions or 'taken' not in nstate.promotions[cause]:
                            raise WaitingForDependency('The take from the partner board is still pending')
                    execute_move(nstate,r)
                    npos[k]+=1;description={'move':cause,'san':r.san}
                elif r.kind=='take':
                    execute_take(nstate,r);npos[k]+=1;description={'take':r.fields.get('id')}
                    if 'id' not in r.fields:description['line']=r.line
                else:
                    execute_give(nstate,r);npos[k]+=1;description={'give':r.fields.get('id')}
                    if 'id' not in r.fields:description['line']=r.line
            except CannotExecute as exc:
                unknown=isinstance(exc,CannotAssess)
                conflict = not isinstance(exc, (CannotAssess, WaitingForDependency))
                reason = str(exc)
                if physical and isinstance(exc, WaitingForDependency) and isinstance(r, Move):
                    unknown, late = _waiting_for_drop_supply(game, nstate, r)
                    if not unknown and late:
                        conflict = True
                        reason = 'The pocket lacks the dropped piece and the recorded handover of that piece type follows the drop'
                evidence = _record_evidence(r, reason)
                if unknown:
                    uncertainty = evidence
                if physical and conflict:
                    conflicts.setdefault(_record_key(r), evidence)
                reasons.append(evidence)
                continue
            if physical:
                executed.add(_record_key(r))
            answer=search(tuple(npos),nstate,path+[description])
            if answer is not None:
                return answer
        # Ordinary captures may also release their victim before the moving
        # piece lands. Try these staged starts when atomic actions cannot finish.
        for b in 'AB':
            k='AB'.index(b)
            upcoming=next((x for x in sequences[b][pos[k]:] if isinstance(x,Move)),None)
            if upcoming is None or '=' in (upcoming.san or ''):
                continue
            cause=f'{b}:{upcoming.ply}'
            if cause in state.captures or not any(o.kind=='give' and o.fields.get('cause')==cause
                    for o in game.operations):
                continue
            early=state.copy()
            try:
                begin_capture(early,upcoming)
            except CannotAssess as exc:
                if physical:
                    uncertainty={'board':b,'line':upcoming.line,'reason':str(exc)}
                continue
            except CannotExecute:
                continue
            answer=search(pos,early,path+[{'begin_capture':cause}])
            if answer is not None:return answer
        failed.add(memo)
        progress=sum(pos)
        if best_failure is None or progress>best_failure['processed_objects']:
            best_failure={'processed_objects':progress,'blocked_heads':reasons}
        return None

    answer=search((0,0),State(strict_san=not physical),[])
    if answer is None:
        result = {'status':'undetermined' if physical and uncertainty else 'failed',
                  'first_inconsistency':best_failure,'uncertainty':uncertainty,'explored_states':explored}
        if physical and not uncertainty:
            # A blocked head from one interleaving does not prove that record
            # impossible. Keep direct conflicts only if it never executes.
            result['conflicts'] = [item for key, item in conflicts.items() if key not in executed]
        return result
    state,path=answer
    return {'status':'passed','first_inconsistency':None,'explored_states':explored,
            'execution':path,'final_boards':{b:p.fen() for b,p in state.boards.items()},
            'final_pockets':{s:dict(p) for s,p in state.pockets.items()},
            'in_transit_at_end':[{'cause':key[0],'reason':key[1],'piece':v} for key,v in state.transit.items()]}

def _physical_record(record,state):
    """Check that a submitted action has an unambiguous physical meaning."""
    if isinstance(record,Move):
        expected=2*(state.boards[record.board].fullmove_number-1)+int(not state.boards[record.board].turn)+1
        if record.ply!=expected or not record.san or record.san=='?' or not record.valid:
            raise CannotAssess('The move is missing, has nonconsecutive numbering, or is ambiguous')
    elif not record.valid:
        raise CannotAssess('The cross-board action has missing or ambiguous fields')

def _can_reach(typ,color,source,to):
    dx=abs(chess.square_file(to)-chess.square_file(source))
    dy=chess.square_rank(to)-chess.square_rank(source);ady=abs(dy)
    if typ==chess.PAWN:
        forward=1 if color else -1
        # Capture spelling is checked by exact SAN scoring. Here an extra or
        # missing x must not turn a possible physical displacement into a proof.
        return (dx==1 and dy==forward) or (dx==0 and (dy==forward or
            (dy==2*forward and chess.square_rank(source)==(1 if color else 6))))
    if typ==chess.KNIGHT:return sorted((dx,ady))==[1,2]
    if typ==chess.KING:return max(dx,ady)==1
    if typ==chess.BISHOP:return dx==ady and dx>0
    if typ==chess.ROOK:return (dx==0)!=(ady==0)
    return ((dx==0)!=(ady==0)) or dx==ady>0


def _independent_movement_conflicts(game):
    """Prove impossibility using a superset of all neighbor-removal histories.

    Keep possibly removed pieces and every possible mover identity when SAN is
    ambiguous. Ignore check and removable blockers. Initial pawns remain certain
    blockers until a recorded move could move or capture them: a neighbor's take
    cannot remove a pawn. Additions occur only in recorded drops/promotions.
    Each board stops at its own missing, unknown or uninterpretable move.
    This abstraction only proves failures; it cannot certify a legal replay.
    """
    pieces={b:{str(i):[p.color,{(p.piece_type,square)}]
               for i,(square,p) in enumerate(chess.Board().piece_map().items())} for b in 'AB'}
    fixed_pawns={b:chess.BB_RANK_2 | chess.BB_RANK_7 for b in 'AB'}
    expected={b:1 for b in 'AB'};unknown=set()
    for m in game.moves:
        b=m.board
        if b in unknown:continue
        if not m.valid or not m.san or m.san=='?' or m.ply!=expected[b]:
            unknown.add(b);continue
        expected[b]+=1;color=bool(m.ply%2);san=m.san.rstrip('+#')
        drop=DROP.fullmatch(san)
        if drop:
            if drop[1] == 'P' and drop[2][1] in '18':
                unknown.add(b)
                continue
            occupant=chess.Board().piece_at(chess.parse_square(drop[2])) if m.ply==1 else None
            if occupant is not None and occupant.piece_type in {chess.PAWN,chess.KING}:
                yield _record_evidence(m, 'The first move drops onto a starting pawn or king, which a promotion on the partner board cannot remove')
                unknown.add(b)
                continue
            pieces[b]['drop-'+str(m.index)]=[color,{(chess.PIECE_SYMBOLS.index(drop[1].lower()),chess.parse_square(drop[2]))}]
            continue
        if san in {'O-O','O-O-O'}:
            rank='1' if color else '8'
            king_to=chess.parse_square(('g' if san=='O-O' else 'c')+rank)
            rook_from=chess.parse_square(('h' if san=='O-O' else 'a')+rank)
            rook_to=chess.parse_square(('f' if san=='O-O' else 'd')+rank)
            for p in pieces[b].values():
                if p[0]!=color:continue
                if any(t==chess.KING for t,q in p[1]):p[1]={(chess.KING,king_to)}
                elif (chess.ROOK,rook_from) in p[1]:p[1].add((chess.ROOK,rook_to))
            continue
        match=re.fullmatch(r'([KQRBN]?)([a-h]?[1-8]?)x?([a-h][1-8])(?:=([NBRQ]))?',san)
        if not match:
            unknown.add(b);continue
        symbol,origin,target,promote=match.groups()
        typ=chess.PIECE_SYMBOLS.index((symbol or 'P').lower());to=chess.parse_square(target)
        own_pawns=fixed_pawns[b] & (chess.BB_RANK_2 if color else chess.BB_RANK_7)
        actors=[]
        for ident,(pcolor,locations) in pieces[b].items():
            if pcolor!=color:continue
            if any(t==typ and all(c in chess.square_name(q) for c in origin)
                   and _can_reach(typ,color,q,to)
                   and not (chess.between(q,to) & fixed_pawns[b])
                   and not (chess.BB_SQUARES[to] & own_pawns)
                   for t,q in locations):actors.append(ident)
        if not actors:
            yield _record_evidence(m, 'No piece in the known position on this board can reach the destination')
            unknown.add(b)
            continue
        # Forget a pawn's guaranteed occupancy as soon as any possible mover
        # could move it, or an opponent could capture it on its initial square.
        fixed_pawns[b] &= ~chess.BB_SQUARES[to]
        final_type=chess.PIECE_SYMBOLS.index(promote.lower()) if promote else typ
        for ident in actors:
            for t,q in pieces[b][ident][1]:
                if t==chess.PAWN:fixed_pawns[b] &= ~chess.BB_SQUARES[q]
            if len(actors)==1:pieces[b][ident][1]={(final_type,to)}
            else:pieces[b][ident][1].add((final_type,to))


def _physical_san(san):
    """Read explicit pawn fields despite a missing x or promotion separator.

    This copy is used only by physical replay; exact object scoring keeps the
    submitted SAN. No origin, destination or piece type is supplied here.
    """
    if san and re.fullmatch(r'[a-h](?:x?[a-h])?[1-8](?:=?[NBRQ])?[+#]?',san):
        san=re.sub(r'^([a-h])([a-h][1-8])',r'\1x\2',san)
        san=re.sub(r'([1-8])([NBRQ])(?=[+#]?$)',r'\1=\2',san)
    return san


def _dependent_conflicts(game, physical, conflicts, sources):
    """Follow unique submitted cause links and explicitly supplied drop stock."""
    def mark(record, antecedents, reason):
        conflicts.setdefault(_record_key(record), {
            **_record_evidence(record, reason),
            'depends_on': sorted({antecedent['line'] for antecedent in antecedents}),
        })

    gives = [op for op in physical.operations if op.kind == 'give']
    takes = Counter(o.fields.get('cause') for o in game.operations if o.kind == 'take')
    while True:
        previous = len(conflicts)
        for operation in physical.operations:
            cause = operation.fields.get('cause')
            source = sources.get(cause, [])
            if not operation.valid or len(source) != 1:
                continue
            move = source[0]
            source_conflict = conflicts.get(_record_key(move))
            operation_conflict = conflicts.get(_record_key(operation))
            if source_conflict:
                mark(operation, [source_conflict], 'The linked move was proved illegal')
            if operation_conflict and operation.kind == 'take' and takes[cause] == 1 and '=' in (move.san or ''):
                mark(move, [operation_conflict], 'The only take linked to this promotion was proved illegal')

        for move in physical.moves:
            drop = DROP.fullmatch(move.san or '') if move.valid else None
            if drop is None:
                continue
            recipient = seat(move.board, bool(move.ply % 2))
            code = recipient[1] + drop[1]
            supply = [o for o in gives if o.board == move.board and o.line < move.line
                      and ('duplicate_field' in o.errors
                           or ((o.fields.get('to') not in {'Aw', 'Ab', 'Bw', 'Bb'} or o.fields['to'] == recipient)
                               and (not PIECE.fullmatch(o.fields.get('piece', '')) or o.fields['piece'] == code)))]
            # An absent or ambiguous supply gives no basis for attribution.
            if supply and all(_record_key(o) in conflicts for o in supply):
                mark(move, [conflicts[_record_key(o)] for o in supply], 'Every preceding handover of that piece type to this seat was proved illegal')
        if len(conflicts) == previous:
            return


def assess_legality(game:Game):
    """Check physical claims without consulting the reference or filling gaps."""
    if game.input_status != 'read':
        return {'status':'undetermined','evidence':{'reason':'The game archive could not be read'}}
    physical = replace(game, moves=[], operations=[])
    sources = {}
    conflicts = {}
    claims = {}
    incompatible_takes = None
    for m in game.moves:
        san = _physical_san(m.san)
        valid = bool(san and SAN.fullmatch(san) and not (LINE_ERRORS | {'wrong_board'}).intersection(m.errors))
        record = replace(m, san=san, valid=valid)
        physical.moves.append(record)
        sources.setdefault(f'{m.board}:{m.ply}', []).append(record)
        drop = DROP.fullmatch(san or '')
        if valid and drop and drop[1] == 'P' and drop[2][1] in '18':
            conflicts[_record_key(m)] = _record_evidence(m, 'A pawn cannot be dropped on the first or eighth rank')
        if valid and san.startswith('K@'):
            conflicts[_record_key(m)] = _record_evidence(m, 'A king cannot be dropped from the pocket')

    for o in game.operations:
        f = o.fields
        valid = (o.board in {'A','B'} and not (LINE_ERRORS | {'duplicate_field'}).intersection(o.errors)
                 and bool(CAUSE.fullmatch(f.get('cause','')) and PIECE.fullmatch(f.get('piece',''))))
        reason = None
        if o.kind == 'give':
            valid = valid and f.get('to') in {'Aw','Ab','Bw','Bb'}
            if valid and f['to'] != other(f['cause'][0]) + f['piece'][0]:
                reason = 'The receiving seat does not match the source board and piece color'
            valid = valid and o.board == f.get('to','')[:1]
        else:
            valid = valid and bool(SQUARE.fullmatch(f.get('square','')))
            if valid and (o.board != other(f['cause'][0]) or f['piece'][0] != ('w' if int(f['cause'][-1]) % 2 else 'b')
                          or f['piece'][1] in 'PK'):
                reason = 'The source board, color, or type of the replacement violates the promotion rules'
        source = sources.get(f.get('cause'), [])
        if valid and len(source) == 1 and source[0].valid:
            san = source[0].san.rstrip('+#')
            color = 'w' if source[0].ply % 2 else 'b'
            if o.kind == 'take':
                possible = '=' in san and san[-1] == f['piece'][1]
            else:
                # Exact SAN spelling is scored separately. A straight pawn
                # move, drop or castle still cannot produce a capture.
                can_capture = ('@' not in san and not san.startswith('O-')
                               and not re.fullmatch(r'[a-h][1-8](?:=[NBRQ])?', san))
                possible = (f['piece'][0] != color and can_capture
                            or f['piece'] == color+'P' and '=' in san)
            if not possible:
                reason = reason or 'The referenced move cannot cause this handover or promotion take'
        if valid and reason is None:
            claim = (o.kind, f['cause'], f['piece'] if o.kind == 'give' else None)
            first = claims.setdefault(claim, o)
            if first is not o:
                repeated = o.kind == 'give' or (first.fields['piece'], first.fields['square']) == (f['piece'], f['square'])
                if not repeated:
                    # Both takes cannot be right. Without execution evidence
                    # we cannot choose between the two different squares.
                    incompatible_takes = {
                        'lines': [first.line, o.line],
                        'reason': 'Two different replacement takes were recorded for the same promotion',
                    }
                elif first.valid:
                    reason = 'The same cause repeats a physical handover or promotion take'
        if reason:
            conflicts[_record_key(o)] = _record_evidence(o, reason)
        physical.operations.append(replace(o, valid=bool(valid and source)))

    for evidence in _independent_movement_conflicts(physical):
        conflicts.setdefault(('move', evidence['index']), evidence)
    lost = {'unexpected_token','bad_board','unknown_operation','variation','unclosed_variation'}
    direct = next(iter(conflicts.values()), None)
    if any(i.code in lost for i in game.issues):
        status, evidence = 'undetermined', {'reason':'Some archive content leaves the physical action undetermined'}
    else:
        evidence = _replay_game(physical, physical=True)
        status = {'passed':'legal','failed':'illegal','undetermined':'undetermined'}[evidence['status']]
        for conflict in evidence.get('conflicts', []):
            conflicts.setdefault((conflict['kind'], conflict['index']), conflict)
    if conflicts:
        # Preserve the local diagnostic used by existing callers.
        if direct is not None:
            evidence = direct
        _dependent_conflicts(game, physical, conflicts, sources)
        return {'status':'illegal', 'evidence':evidence, 'conflicts':list(conflicts.values())}
    if incompatible_takes is not None:
        return {'status':'illegal', 'evidence':incompatible_takes}
    return {'status':status, 'evidence':evidence}


def replay_game(game:Game,explanation=None):
    """Report strict replay and a separate physical legality verdict."""
    game, _ = effective_records(game)
    result=_replay_game(game,explanation)
    result['legality']=({'status':'legal','evidence':{'reason':'Complete two-board replay passed'}}
                        if result['status']=='passed' else assess_legality(game))
    return result
