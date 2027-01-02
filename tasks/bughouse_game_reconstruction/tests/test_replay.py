import unittest
from itertools import permutations
import chess
from bpgn import Move,Operation,parse
from replay import (State,CannotExecute,CannotAssess,execute_move,execute_give,check_suffix,begin_capture,
                    replay_game,begin_promotion,execute_take,finish_promotion)
from test_scoring import document,moves

MATE = ['e4','e5','Bc4','Nc6','Qh5','Nf6','Qxf7#']
PROMOTION = ['a4','h5','a5','h4','a6','h3','axb7','hxg2','bxa8=R']
# The e7 pawn blocks Ra7's line to Kf7, so Ng6 can legally answer next.
LAST_DROP_FEN = 'r5Bk/P3PK2/8/4N3/8/8/8/8 b - - 0 1'
LAST_DROP_LINE = ['e4','e5','Bc4','Nh6','Qh5','Nc6','g4','Nxg4','a3','Nxh2','Qxf7#']

def move(ply,san,board='A'):
    return Move(ply-1,board,ply,san,ply,1,True)

def op(kind,board,gap,**fields):
    return Operation(0,kind,fields,board,gap,1,1,True)

def give(ident='delivery',cause='A:3',piece='bP',to='Bb',at=None):
    position='' if at is None else f' at={at}'
    return f'{{[%wr give id={ident} cause={cause} piece={piece} to={to}{position}]}}'

def take(ident='replacement',cause='A:9',piece='wR',square='a1'):
    return f'{{[%wr take id={ident} cause={cause} piece={piece} square={square}]}}'

class PhysicalReplayTests(unittest.TestCase):
    def test_initial_pawn_blocks_drop_despite_unknown_neighbor(self):
        for square in ('e2','e7','e1'):
            with self.subTest(square=square):
                game=parse(document('1A. N@'+square,'1B. ?'))
                result=replay_game(game)
                self.assertEqual(result['legality']['status'],'illegal',result)
                self.assertIn('starting pawn or king',result['legality']['evidence']['reason'])

    def test_staged_capture_can_become_safe_after_neighbor_take(self):
        a=(moves('A', ['d4', 'e5', 'dxe5', 'a6', 'e6', 'a5', 'Qd4', 'a4', 'Qe4', 'a3', 'e7'])+'\n'
           '{[%wr take id=t at=A:11.1 cause=B:7 square=e4 piece=wQ]}\n'
           '6a. Kxe7')
        b=(moves('B', ['Nf3', 'b6', 'Ng1', 'Nc6'])+'\n'
           '{[%wr give id=g at=B:4.1 cause=A:12 piece=wP to=Bw]}\n'
           '3B. P@b7\n3b. a6\n4B. b8=Q')
        game=parse(document(a,b))
        self.assertEqual(game.status,'ok',game.report())
        result=replay_game(game)
        self.assertEqual(result['status'],'passed',result)
        self.assertEqual(result['legality']['status'],'legal')
        execution=result['execution']
        start=execution.index({'begin_capture':'A:12'})
        take_index=execution.index({'take':'t'})
        finish=execution.index({'move':'A:12','san':'Kxe7'})
        self.assertLess(start,take_index)
        self.assertLess(take_index,finish)

    def test_staged_unsafe_capture_still_cannot_finish(self):
        state=State()
        state.boards['A']=chess.Board('4k3/4P3/8/8/4Q3/8/8/4K3 b - - 0 1')
        record=move(2,'Kxe7')
        begin_capture(state,record)
        with self.assertRaisesRegex(CannotExecute,'illegal at final placement'):
            execute_move(state.copy(),record)
        state.boards['A'].remove_piece_at(chess.E4)
        execute_move(state,record)
        self.assertEqual(state.boards['A'].king(chess.BLACK),chess.E7)

    def test_staged_capture_preserves_fen_rights_and_physical_material(self):
        for fen,san in [
            ('7k/8/8/3pP3/8/8/8/7K w - d6 0 1','exd6'),
            ('r3k3/8/8/8/8/8/8/R3K3 w Qq - 0 1','Rxa8+'),
            ('4k3/8/8/8/8/8/3r4/R3K2R w KQ - 0 1','Kxd2'),
        ]:
            with self.subTest(san=san):
                state=State();state.boards['A']=chess.Board(fen)
                expected=state.boards['A'].copy();expected.push_san(san)
                count=sum(len(b.piece_map()) for b in state.boards.values())
                begin_capture(state,move(1,san))
                held=len(state.captures)+len(state.transit)
                self.assertEqual(sum(len(b.piece_map()) for b in state.boards.values())+held,count)
                self.assertTrue(state.boards['A'].turn)
                execute_move(state,move(1,san))
                self.assertEqual(state.boards['A'].fen(en_passant='fen',promoted=True),
                                 expected.fen(en_passant='fen',promoted=True))
                self.assertFalse(state.captures)
                self.assertEqual(sum(len(b.piece_map()) for b in state.boards.values())+len(state.transit),count)

    def test_capture_does_not_automatically_credit_partner(self):
        s=State()
        for p,san in enumerate(['e4','d5','exd5'],1):
            execute_move(s,move(p,san))
        self.assertEqual(dict(s.pockets['Bb']),{})
        self.assertEqual(s.transit[('A:3','capture')],'bP')
        give=op('give','B',0,id='g',cause='A:3',piece='bP',to='Bb')
        execute_give(s,give)
        self.assertEqual(s.pockets['Bb']['bP'],1)
        with self.assertRaises(CannotExecute):
            execute_give(s,give)

    def test_give_uses_the_submitted_cause_even_for_identical_pieces(self):
        s=State()
        for ply,san in enumerate(['e4','d5','exd5','e6','dxe6'],1):
            execute_move(s,move(ply,san))
        for cause,code in [('A:2','bP'),('A:3','bQ')]:
            with self.subTest(cause=cause,piece=code),self.assertRaises(CannotExecute):
                execute_give(s,op('give','B',0,cause=cause,piece=code,to='Bb'))
        execute_give(s,op('give','B',0,cause='A:5',piece='bP',to='Bb'))
        self.assertEqual(s.transit,{('A:3','capture'):'bP'})
        self.assertEqual(s.pockets['Bb']['bP'],1)

    def test_ambiguous_give_does_not_choose_or_consume_an_entity(self):
        s=State(transit={('A:1','capture'):'wP',('A:1','promotion-pawn'):'wP'})
        before=dict(s.transit)
        with self.assertRaises(CannotAssess):
            execute_give(s,op('give','B',0,cause='A:1',piece='wP',to='Bw'))
        self.assertEqual(s.transit,before)
        self.assertEqual(dict(s.pockets['Bw']),{})

    def test_promotion_moves_one_physical_piece_and_capture_returns_its_type(self):
        s=State();s.boards['A']=chess.Board('1r5k/P7/8/8/8/8/8/7K w - - 0 1')
        take=op('take','B',0,id='t',cause='A:1',square='a1',piece='wR')
        execute_move(s,move(1,'a8=R'),take)
        self.assertIsNone(s.boards['B'].piece_at(chess.A1))
        self.assertEqual(s.boards['A'].piece_at(chess.A8),chess.Piece(chess.ROOK,chess.WHITE))
        self.assertEqual(sum(sum(p.values()) for p in s.pockets.values()),0)
        self.assertEqual(s.transit[('A:1','promotion-pawn')],'wP')
        execute_move(s,move(2,'Rxa8'))
        self.assertEqual(s.transit[('A:2','capture')],'wR')
        execute_give(s,op('give','B',0,id='g',cause='A:2',piece='wR',to='Bw'))
        execute_move(s,move(1,'R@a3','B'))
        self.assertEqual(s.boards['B'].piece_at(chess.A3),chess.Piece(chess.ROOK,chess.WHITE))
        self.assertEqual(s.pockets['Bw']['wR'],0)

    def test_wrong_neighbor_color_cannot_supply_promotion(self):
        s=State();s.boards['A']=chess.Board('7k/P7/8/8/8/8/8/7K w - - 0 1')
        take=op('take','B',0,id='t',cause='A:1',square='a8',piece='bR')
        with self.assertRaises(CannotExecute):
            execute_move(s,move(1,'a8=R+'),take)

    def test_take_checks_the_actual_piece_on_the_submitted_square(self):
        for square,code in [('a3','wR'),('b1','wR'),('a1','wQ'),('e1','wK'),('a2','wP')]:
            with self.subTest(square=square,piece=code):
                s=State();s.boards['A']=chess.Board('1r5k/P7/8/8/8/8/8/7K w - - 0 1')
                begin_promotion(s,move(1,'a8=R'))
                before=s.boards['B'].fen()
                with self.assertRaises(CannotExecute):
                    execute_take(s,op('take','B',0,cause='A:1',square=square,piece=code))
                self.assertEqual(s.boards['B'].fen(),before)
                self.assertNotIn('taken',s.promotions['A:1'])

    def test_take_cannot_be_reused_or_finish_a_different_cause(self):
        s=State();s.boards['A']=chess.Board('1r5k/P7/8/8/8/8/8/7K w - - 0 1')
        promotion=move(1,'a8=R')
        begin_promotion(s,promotion)
        wrong=op('take','B',0,cause='A:3',square='a1',piece='wR')
        with self.assertRaisesRegex(CannotExecute,'cause'):
            finish_promotion(s,promotion,wrong)
        replacement=op('take','B',0,cause='A:1',square='a1',piece='wR')
        execute_take(s,replacement)
        for square in ['a1','h1']:
            with self.subTest(square=square),self.assertRaises(CannotExecute):
                execute_take(s,op('take','B',0,cause='A:1',square=square,piece='wR'))
        self.assertEqual(s.boards['B'].piece_at(chess.H1),chess.Piece(chess.ROOK,chess.WHITE))
        finish_promotion(s,promotion,None)

    def test_pawn_delivery_and_neighbor_move_can_precede_replacement_take(self):
        s=State();s.boards['A']=chess.Board('1r5k/P7/8/8/8/8/8/7K w - - 0 1')
        promotion=move(1,'a8=R')
        begin_promotion(s,promotion)
        execute_give(s,op('give','B',0,id='p',cause='A:1',piece='wP',to='Bw'))
        execute_move(s,move(1,'d4','B'))
        take=op('take','B',1,id='t',cause='A:1',square='a1',piece='wR')
        execute_move(s,promotion,take)
        self.assertEqual(s.pockets['Bw']['wP'],1)
        self.assertEqual(s.boards['A'].piece_at(chess.A8),chess.Piece(chess.ROOK,chess.WHITE))
        self.assertIsNone(s.boards['B'].piece_at(chess.A1))
        self.assertEqual(s.promotions,{})
        self.assertFalse(s.boards['A'].turn)

    def test_capture_promotion_can_deliver_both_pawn_and_capture_before_take(self):
        s=State();s.boards['A']=chess.Board('r6k/1P6/8/8/8/8/8/7K w - - 0 1')
        promotion=move(1,'bxa8=R+')
        begin_promotion(s,promotion)
        for ident,code,to in [('c','bR','Bb'),('p','wP','Bw')]:
            execute_give(s,op('give','B',0,id=ident,cause='A:1',piece=code,to=to))
        execute_move(s,promotion,op('take','B',0,id='t',cause='A:1',square='a1',piece='wR'))
        self.assertEqual(s.pockets['Bb']['bR'],1)
        self.assertEqual(s.pockets['Bw']['wP'],1)
        self.assertEqual(s.transit,{})

    def test_capture_promotion_replays_three_generic_operations_on_either_board(self):
        for board in 'AB':
            neighbor='B' if board=='A' else 'A'
            records=[give('captured',cause=f'{board}:9',piece='bR',to=neighbor+'b'),
                     give('pawn',cause=f'{board}:9',piece='wP',to=neighbor+'w'),
                     take(cause=f'{board}:9')]
            for order in permutations(records):
                with self.subTest(board=board,order=order):
                    sections={board:moves(board,PROMOTION),neighbor:'\n'.join(order)}
                    game=parse(document(sections['A'],sections['B']))
                    self.assertEqual(game.status,'ok')
                    result=replay_game(game)
                    self.assertEqual(result['status'],'passed',result)
                    self.assertEqual(result['legality']['status'],'legal')
                    self.assertEqual(result['final_pockets'][neighbor+'b'],{'bR':1})
                    self.assertEqual(result['final_pockets'][neighbor+'w'],{'wP':1})
                    self.assertIsNone(chess.Board(result['final_boards'][neighbor]).piece_at(chess.A1))
                    self.assertEqual(chess.Board(result['final_boards'][board]).piece_at(chess.A8),
                                     chess.Piece(chess.ROOK,chess.WHITE))

    def test_joint_promotion_can_deliver_pawn_then_allow_a_drop_before_take(self):
        b=give('pawn',cause='A:9',piece='wP',to='Bw')+'\n1B. P@a3\n'
        b+=give('captured',cause='A:9',piece='bR')+'\n'+take()
        result=replay_game(parse(document(moves('A',PROMOTION),b)))
        self.assertEqual(result['status'],'passed',result)
        events=[s for s in result['execution'] if 'give' in s or 'take' in s or s.get('move')=='B:1']
        self.assertEqual(events,[{'give':'pawn'},{'move':'B:1','san':'P@a3'},
                                 {'give':'captured'},{'take':'replacement'}])

    def test_promotion_uses_the_actual_neighbor_position_after_its_moves(self):
        for square,status in [('a3','passed'),('a1','failed'),('b1','failed')]:
            with self.subTest(square=square):
                b=moves('B',['a4','h5','Ra3'])+'\n'+take(square=square)
                result=replay_game(parse(document(moves('A',PROMOTION),b)))
                self.assertEqual(result['status'],status,result)
                self.assertEqual(result['legality']['status'],'legal' if status=='passed' else 'illegal')
                if status=='passed':
                    self.assertIsNone(chess.Board(result['final_boards']['B']).piece_at(chess.A3))

    def test_wrong_cause_is_not_repaired_from_other_actions_or_reference(self):
        for record in [give(cause='A:1'),take(cause='A:7')]:
            with self.subTest(record=record):
                game=parse(document(moves('A',PROMOTION),record))
                self.assertEqual(game.status,'ok')
                result=replay_game(game,{'operations':[{'cause':'A:9','piece':'bR'}]})
                self.assertEqual(result['status'],'failed')
                self.assertEqual(result['legality']['status'],'illegal',result)

    def test_duplicate_give_or_take_is_illegal_even_with_an_unrelated_unknown(self):
        for records in [[give('first'),give('second')],
                        [take('first'),take('second')],
                        [take('first'),take('second',square='h1')]]:
            for unknown in [False,True]:
                with self.subTest(records=records,unknown=unknown):
                    a=moves('A',PROMOTION+(['?'] if unknown else []))
                    game=parse(document(a,'\n'.join(records)))
                    self.assertEqual(game.status,'ok')
                    result=replay_game(game)
                    self.assertEqual(result['status'],'failed')
                    self.assertEqual(result['legality']['status'],'illegal',result)

    def test_missing_promotion_take_remains_undetermined_without_filling_it(self):
        for b in ['',give('pawn',cause='A:9',piece='wP',to='Bw'),
                  give('pawn',cause='A:9',piece='wP',to='Bw')+'\n1B. P@a3']:
            with self.subTest(b=b):
                game=parse(document(moves('A',PROMOTION),b))
                self.assertEqual(game.status,'ok')
                result=replay_game(game)
                self.assertEqual(result['status'],'failed')
                self.assertEqual(result['legality']['status'],'undetermined',result)
                self.assertIn('omits the promotion take',result['legality']['evidence']['uncertainty']['reason'])

    def test_missing_gives_leave_material_in_transit_without_inventing_operations(self):
        game=parse(document(moves('A',PROMOTION),take()))
        self.assertEqual(game.status,'ok')
        result=replay_game(game)
        self.assertEqual(result['status'],'passed',result)
        self.assertEqual([s for s in result['execution'] if 'give' in s],[])
        self.assertEqual(result['final_pockets']['Bw'],{})
        self.assertEqual(result['final_pockets']['Bb'],{})
        self.assertEqual({(r['cause'],r['piece']) for r in result['in_transit_at_end']},
                         {('A:7','bP'),('A:8','wP'),('A:9','wP'),('A:9','bR')})

    def test_missing_give_for_one_of_two_same_cause_entities_is_undetermined(self):
        for b in [take()+'\n'+give('captured',cause='A:9',piece='bR')+'\n1B. P@a3',
                  take()+'\n'+give('pawn',cause='A:9',piece='wP',to='Bw')+'\n'+moves('B',['Nf3','R@e6'])]:
            with self.subTest(b=b):
                result=replay_game(parse(document(moves('A',PROMOTION),b)))
                self.assertEqual(result['status'],'failed')
                self.assertEqual(result['legality']['status'],'undetermined',result)

    def test_ordinary_captures_on_both_boards_can_release_before_landing(self):
        a=moves('A',['e4','d5'])+'\n'+give('from_b',cause='B:3',to='Ab')+'\n2A. exd5'
        b=moves('B',['e4','d5'])+'\n'+give('from_a',cause='A:3')+'\n2B. exd5'
        result=replay_game(parse(document(a,b)))
        self.assertEqual(result['status'],'passed',result)
        self.assertTrue(any('begin_capture' in step for step in result['execution']))
        self.assertEqual(result['final_pockets']['Ab'],{'bP':1})
        self.assertEqual(result['final_pockets']['Bb'],{'bP':1})

    def test_single_board_mate_can_wait_for_blocking_material(self):
        b=chess.Board('7k/5K2/8/8/8/8/8/7R b - - 0 1')
        self.assertTrue(b.is_checkmate())
        self.assertEqual(check_suffix(b),'+')

    def test_unblockable_drop_mate_is_forbidden(self):
        s=State();s.boards['A']=chess.Board('6Bk/5K2/8/8/8/8/8/8 w - - 0 1');s.pockets['Aw']['wN']=1
        with self.assertRaisesRegex(CannotExecute,'prohibits checkmate by a drop'):
            execute_move(s,move(1,'N@g6#'))

    def test_wrong_check_symbol_is_not_silently_repaired(self):
        s=State();s.boards['A']=chess.Board('7k/8/8/8/8/8/R7/7K w - - 0 1')
        with self.assertRaisesRegex(CannotExecute,'Full SAN mismatch'):
            execute_move(s,move(1,'Ra8'))

    def test_move_before_delivery_is_rejected(self):
        s=State();execute_move(s,move(1,'Nf3','B'))
        with self.assertRaisesRegex(CannotExecute,'pocket does not yet contain'):
            execute_move(s,move(2,'P@e6','B'))

    def test_both_players_share_gap_positions_and_keep_replay_order(self):
        captures=['e4','d5','exd5','Nf6','Nf3','Nxd5']
        b=give('white',cause='A:6',piece='wP',to='Bw',at='B:0.1')+'\n'
        b+=give('black',cause='A:3',at='B:0.2')+'\n'+moves('B',['Nf3','Nf6'])
        game=parse(document(moves('A',captures),b))
        self.assertEqual(game.status,'ok')
        self.assertEqual([o.fields['at'] for o in game.operations],['B:0.1','B:0.2'])
        r=replay_game(game)
        self.assertEqual(r['status'],'passed')
        self.assertEqual([step for step in r['execution']
                          if 'give' in step or step.get('move','').startswith('B:')],[
            {'give':'white'},{'give':'black'},
            {'move':'B:1','san':'Nf3'},{'move':'B:2','san':'Nf6'}])
        self.assertEqual(r['final_pockets']['Bw'],{'wP':1})
        self.assertEqual(r['final_pockets']['Bb'],{'bP':1})
        self.assertEqual(r['in_transit_at_end'],[])

    def test_mate_capture_can_supply_before_its_final_landing(self):
        b='1B. Nf3\n'+give('g',cause='A:7')+'\n1b. P@e6'
        r=replay_game(parse(document(moves('A',MATE),b)))
        self.assertEqual(r['status'],'passed')
        self.assertIn({'begin_capture':'A:7'},r['execution'])
        self.assertEqual(r['execution'][-1],{'move':'A:7','san':'Qxf7#'})

    def test_independent_neighbor_moves_can_precede_mate(self):
        for sans in (['Nf3'],['Nf3','Nf6']):
            with self.subTest(sans=sans):
                r=replay_game(parse(document(moves('A',MATE),moves('B',sans))))
                self.assertEqual(r['status'],'passed')
                self.assertEqual(r['execution'][-1],{'move':'A:7','san':'Qxf7#'})
                self.assertEqual(r['in_transit_at_end'],[
                    {'cause':'A:7','reason':'capture','piece':'bP'}])

    def test_terminal_capture_can_still_be_delivered(self):
        b='1B. Nf3\n'+give('g',cause='A:7')
        r=replay_game(parse(document(moves('A',MATE),b)))
        self.assertEqual(r['status'],'passed')
        self.assertEqual(r['execution'][-2:],[
            {'move':'A:7','san':'Qxf7#'},{'give':'g'}])
        self.assertEqual(r['final_pockets']['Bb'],{'bP':1})
        self.assertEqual(r['in_transit_at_end'],[])

    def test_original_last_drop_example_does_not_excuse_unresolved_check(self):
        s=State();s.boards['A']=chess.Board('r5Bk/P4K2/8/4N3/8/8/8/8 b - - 0 1')
        execute_move(s,move(2,'Rxa7+'))
        self.assertTrue(s.boards['A'].is_check())
        with self.assertRaises(CannotExecute):
            execute_move(s,move(3,'Ng6#'))

    def test_last_drop_uses_preceding_capture_on_either_board(self):
        for board,neighbor in [('A','B'),('B','A')]:
            for staged in [False,True]:
                for late_give in [False,True]:
                    with self.subTest(board=board,staged=staged,late_give=late_give):
                        s=State();s.boards[board]=chess.Board(LAST_DROP_FEN)
                        capture=move(2,'Rxa7',board)
                        if staged:
                            begin_capture(s,capture)
                            self.assertNotIn(board,s.last_moves)
                        else:
                            execute_move(s,capture)
                        delivery=op('give',neighbor,0,cause=f'{board}:2',piece='wP',to=neighbor+'w')
                        if not late_give:execute_give(s,delivery)
                        if staged:execute_move(s,capture)
                        execute_move(s,move(3,'Ng6#',board))
                        if late_give:execute_give(s,delivery)
                        self.assertEqual(s.last_drop,(neighbor+'w','wP',(f'{board}:2','capture')))
                        for record in [move(1,'e4',neighbor),move(4,'Ra8',board)]:
                            with self.assertRaisesRegex(CannotExecute,'ended the game'):
                                execute_move(s.copy(),record)
                        execute_move(s,move(1,'P@e3',neighbor))
                        self.assertEqual(s.boards[neighbor].piece_at(chess.E3),chess.Piece(chess.PAWN,chess.WHITE))
                        self.assertEqual(s.pockets[neighbor+'w']['wP'],0)
                        self.assertEqual(s.terminal_move,f'{board}:3')
                        self.assertIsNone(s.last_drop)
                        s.pockets[neighbor+'b']['bP']=1
                        for san in ['e5','P@e6']:
                            with self.assertRaisesRegex(CannotExecute,'ended the game'):
                                execute_move(s.copy(),move(2,san,neighbor))

    def test_last_drop_requires_actual_give_not_old_stock(self):
        s=State();s.boards['A']=chess.Board(LAST_DROP_FEN)
        s.pockets['Bw']['wP']=1
        execute_move(s,move(2,'Rxa7'))
        execute_move(s,move(3,'Ng6#'))
        with self.assertRaisesRegex(CannotExecute,'same piece'):
            execute_move(s.copy(),move(1,'P@e3','B'))
        execute_give(s,op('give','B',0,cause='A:2',piece='wP',to='Bw'))
        execute_move(s,move(1,'P@e3','B'))
        self.assertEqual(s.pockets['Bw']['wP'],1)
        self.assertNotIn(('A:2','capture'),s.pocket_sources['Bw']['wP'])

    def test_last_drop_rejects_other_capture_source(self):
        s=State()
        for ply,san in enumerate(LAST_DROP_LINE,1):
            execute_move(s,move(ply,san))
        execute_give(s,op('give','B',0,cause='A:8',piece='wP',to='Bw'))
        self.assertEqual(s.last_drop,('Bw','wP',('A:10','capture')))
        self.assertEqual(s.pockets['Bw']['wP'],1)
        with self.assertRaisesRegex(CannotExecute,'same piece'):
            execute_move(s,move(1,'P@e3','B'))

    def test_consumed_source_does_not_return_with_later_same_type_give(self):
        s=State()
        for ply,san in enumerate(LAST_DROP_LINE[:-1],1):
            execute_move(s,move(ply,san))
        execute_give(s,op('give','B',0,cause='A:10',piece='wP',to='Bw'))
        execute_move(s,move(1,'P@e3','B'))
        execute_move(s,move(2,'e5','B'))
        execute_give(s,op('give','B',2,cause='A:8',piece='wP',to='Bw'))
        execute_move(s,move(11,'Qxf7#'))
        self.assertEqual(s.pockets['Bw']['wP'],1)
        self.assertEqual(s.pocket_sources['Bw']['wP'],{('A:8','capture')})
        with self.assertRaisesRegex(CannotExecute,'same piece'):
            execute_move(s,move(3,'P@d3','B'))

    def test_identical_stock_keeps_each_source_possible_and_copy_is_independent(self):
        for causes in permutations(['A:8','A:10']):
            with self.subTest(causes=causes):
                s=State()
                for ply,san in enumerate(LAST_DROP_LINE[:-1],1):
                    execute_move(s,move(ply,san))
                for cause in causes:
                    execute_give(s,op('give','B',0,cause=cause,piece='wP',to='Bw'))
                execute_move(s,move(1,'P@e3','B'))
                execute_move(s,move(2,'e5','B'))
                execute_move(s,move(11,'Qxf7#'))
                sources={('A:8','capture'),('A:10','capture')}
                self.assertEqual(s.pocket_sources['Bw']['wP'],sources)
                copied=s.copy()
                execute_move(copied,move(3,'P@d3','B'))
                self.assertEqual(copied.terminal_move,'A:11')
                self.assertIsNone(copied.last_drop)
                self.assertEqual(s.pocket_sources['Bw']['wP'],sources)
                self.assertEqual(s.pockets['Bw']['wP'],1)
                self.assertEqual(s.last_drop,('Bw','wP',('A:10','capture')))
                self.assertEqual(s.last_moves['B'],('B:2',None))

    def test_last_drop_requires_partner_on_turn_when_mate_completes(self):
        s=State();s.boards['A']=chess.Board(LAST_DROP_FEN)
        execute_move(s,move(2,'Rxa7'))
        execute_give(s,op('give','B',0,cause='A:2',piece='wP',to='Bw'))
        execute_move(s,move(1,'Nf3','B'))
        execute_move(s,move(3,'Ng6#'))
        self.assertIsNone(s.last_drop)
        s.pockets['Bb']['bP']=1
        with self.assertRaisesRegex(CannotExecute,'ended the game'):
            execute_move(s,move(2,'P@e6','B'))

    def test_earlier_capture_does_not_qualify_for_last_drop(self):
        s=State();s.boards['A']=chess.Board(LAST_DROP_FEN)
        for ply,san in enumerate(['Rxa7','Nd3','Ra8','Ne5','Ra7'],2):
            execute_move(s,move(ply,san))
        execute_give(s,op('give','B',0,cause='A:2',piece='wP',to='Bw'))
        execute_move(s,move(7,'Ng6#'))
        self.assertIsNone(s.last_drop)
        with self.assertRaisesRegex(CannotExecute,'ended the game'):
            execute_move(s,move(1,'P@e3','B'))

    def test_last_drop_still_forbids_drop_mate(self):
        s=State();s.boards['A']=chess.Board(LAST_DROP_FEN)
        s.boards['B']=chess.Board('6Bk/5K2/8/8/8/8/8/8 w - - 0 1')
        execute_move(s,move(2,'Rxa7'))
        execute_give(s,op('give','B',0,cause='A:2',piece='wP',to='Bw'))
        execute_move(s,move(3,'Ng6#'))
        for strict in [False,True]:
            with self.subTest(strict=strict):
                copied=s.copy();copied.strict_san=strict
                with self.assertRaisesRegex(CannotExecute,'prohibits checkmate by a drop'):
                    execute_move(copied,move(1,'P@g7#','B'))

    def test_capturing_promotion_tracks_capture_for_last_drop(self):
        s=State();s.boards['A']=chess.Board('6Bk/5K2/8/4N3/8/8/1p6/R7 b - - 0 1')
        promotion=move(2,'bxa1=R')
        begin_promotion(s,promotion)
        self.assertNotIn('A',s.last_moves)
        execute_give(s,op('give','B',0,cause='A:2',piece='wR',to='Bw'))
        execute_give(s,op('give','B',0,cause='A:2',piece='bP',to='Bb'))
        execute_take(s,op('take','B',0,cause='A:2',piece='bR',square='a8'))
        finish_promotion(s,promotion,None)
        execute_move(s,move(3,'Ng6#'))
        self.assertEqual(s.last_drop,('Bw','wR',('A:2','capture')))
        self.assertEqual(s.pocket_sources['Bb']['bP'],{('A:2','promotion-pawn')})
        execute_move(s,move(1,'R@e3','B'))
        self.assertEqual(s.terminal_move,'A:3')

    def test_en_passant_tracks_actual_captured_pawn_for_last_drop(self):
        for staged in [False,True]:
            with self.subTest(staged=staged):
                s=State();s.boards['A']=chess.Board('6Bk/5K2/8/4N3/1pP5/8/8/8 b - c3 0 2')
                capture=move(4,'bxc3')
                if staged:begin_capture(s,capture)
                execute_move(s,capture)
                execute_move(s,move(5,'Ng6#'))
                execute_give(s,op('give','B',0,cause='A:4',piece='wP',to='Bw'))
                execute_move(s,move(1,'P@e3','B'))
                self.assertEqual(s.terminal_move,'A:5')

    def test_joint_last_drop_replays_from_initial_position_on_either_board(self):
        for board,neighbor in [('A','B'),('B','A')]:
            with self.subTest(board=board):
                sections={board:moves(board,LAST_DROP_LINE),
                          neighbor:give('last',cause=f'{board}:10',piece='wP',to=neighbor+'w')
                                   +f'\n1{neighbor}. P@e3'}
                result=replay_game(parse(document(sections['A'],sections['B'])))
                self.assertEqual(result['status'],'passed',result)
                self.assertEqual(result['legality']['status'],'legal')
                execution=result['execution']
                drop=execution.index({'move':f'{neighbor}:1','san':'P@e3'})
                self.assertLess(execution.index({'give':'last'}),drop)
                if board=='A':
                    self.assertLess(execution.index({'move':'A:11','san':'Qxf7#'}),drop)
                self.assertEqual(chess.Board(result['final_boards'][neighbor]).piece_at(chess.E3),
                                 chess.Piece(chess.PAWN,chess.WHITE))

    def test_joint_last_drop_search_retains_same_piece_possibilities(self):
        for causes in permutations(['A:8','A:10']):
            with self.subTest(causes=causes):
                b='\n'.join(give('g'+cause[2:],cause=cause,piece='wP',to='Bw') for cause in causes)
                b+='\n'+moves('B',['P@e3','e5','P@d3'])
                result=replay_game(parse(document(moves('A',LAST_DROP_LINE),b)))
                self.assertEqual(result['status'],'passed',result)
                execution=result['execution']
                mate=execution.index({'move':'A:11','san':'Qxf7#'})
                self.assertLess(execution.index({'move':'B:2','san':'e5'}),mate)
                self.assertGreater(execution.index({'move':'B:3','san':'P@d3'}),mate)

    def test_joint_last_drop_cannot_invent_or_reorder_delivery(self):
        for b in ['1B. P@e3',
                  '1B. P@e3\n'+give('late',cause='A:10',piece='wP',to='Bw'),
                  give('wrong',cause='A:2',piece='wP',to='Bw')+'\n1B. P@e3']:
            with self.subTest(b=b):
                result=replay_game(parse(document(moves('A',LAST_DROP_LINE),b)),
                                   {'operations':[{'cause':'A:10','piece':'wP','to':'Bw'}]})
                self.assertEqual(result['status'],'failed',result)

    def test_mate_on_either_board_blocks_moves_and_new_promotions(self):
        for board,neighbor in [('A','B'),('B','A')]:
            with self.subTest(board=board):
                s=State()
                s.boards[neighbor]=chess.Board('7k/P7/8/8/8/8/8/7K w - - 0 1')
                for ply,san in enumerate(MATE,1):
                    execute_move(s,move(ply,san,board))
                for action in (lambda:execute_move(s.copy(),move(1,'Kh2',neighbor)),
                               lambda:begin_promotion(s.copy(),move(1,'a8=Q+',neighbor))):
                    with self.assertRaisesRegex(CannotExecute,'ended the game'):
                        action()

    def test_staged_promotion_sets_terminal_only_when_completed(self):
        s=State();s.boards['A']=chess.Board('8/5KPk/8/8/5B2/8/8/8 w - - 0 1')
        promotion=move(1,'g8=Q#')
        begin_promotion(s,promotion)
        execute_give(s,op('give','B',0,id='p',cause='A:1',piece='wP',to='Bw'))
        execute_move(s,move(1,'P@a3','B'))
        execute_take(s,op('take','B',1,id='t',cause='A:1',square='d1',piece='wQ'))
        finish_promotion(s,promotion,None)
        self.assertEqual(s.promotions,{})
        self.assertEqual(s.boards['A'].piece_at(chess.G8),chess.Piece(chess.QUEEN,chess.WHITE))
        with self.assertRaisesRegex(CannotExecute,'ended the game'):
            execute_move(s.copy(),move(2,'Nf6','B'))

if __name__=='__main__':
    unittest.main()
