"""Equal line weights, physical legality, archive format and result scoring."""
import copy
import json
import re
from pathlib import Path
import unittest

from bpgn import parse
from replay import replay_game
from score import score_game
from test_scoring import approved, document, explanation, fixture_at, give, moves, op, reference, sample_file

BASE = Path(__file__).resolve().parents[1]
CYCLE = ['Nf3', 'Nf6', 'Ng1', 'Ng8'] * 3


def example():
    text = sample_file('game.bpgn').read_text(encoding='utf8')
    return json.loads((BASE / 'tests/ground_truth/reference.json').read_bytes()), text


def swap_boards(text):
    header, body = text.split('{[%wr board A]}', 1)
    a, b = body.split('{[%wr board B]}', 1)
    b, ending = b.rsplit('\n1-0', 1)
    return header+'{[%wr board B]}'+b+'\n{[%wr board A]}'+a+'\n1-0'+ending


class UnifiedScoringTests(unittest.TestCase):
    def grade(self, a, b='', ref=None):
        return score_game(parse(document(a, b)), ref or reference(explanation(a=CYCLE, b=[], operations=[])),
                          approved(), replay=replay_game)

    def test_all_173_reference_items_have_the_same_weight(self):
        payload, text = example()
        game = parse(text)
        self.assertEqual((len(game.moves), len(game.operations)), (126, 47))
        for kind in ('moves', 'operations'):
            for index in range(len(getattr(game, kind))):
                with self.subTest(kind=kind, index=index):
                    changed = copy.deepcopy(game)
                    item = getattr(changed, kind)[index]
                    if kind == 'moves':
                        item.san = '?'
                    else:
                        item.fields = dict(item.fields, piece='bQ' if item.fields['piece']!='bQ' else 'wQ')
                    result = score_game(changed, payload, approved())
                    self.assertEqual(result['reconstruction']['matched'], 172)
                    self.assertEqual(result['reconstruction']['unmatched_submitted_lines'], 1)
                    self.assertAlmostEqual(result['reconstruction']['base_score'], 80*172/174)

    def test_legal_wrong_move_keeps_accuracy_score_without_cap(self):
        r = self.grade(moves('A', CYCLE[:-1]+['Nh5']))
        self.assertEqual(r['legality']['status'], 'legal')
        self.assertEqual(r['counts']['C'], 11)
        self.assertEqual(r['scores']['reconstruction'], 80*11/13)
        self.assertAlmostEqual(r['scores']['total'], 20+80*11/13)

    def test_legal_omitted_final_move_is_not_a_rules_violation(self):
        r = self.grade(moves('A', CYCLE[:-1]))
        self.assertEqual(r['legality']['status'], 'legal')
        self.assertEqual(r['scores']['total'], 20+80*11/12)

    def test_missing_middle_move_does_not_invent_a_board_or_trigger_cap(self):
        text = moves('A', CYCLE).replace('3A. Nf3\n', '')
        r = self.grade(text)
        self.assertEqual(r['counts']['C'], 11)
        self.assertEqual(r['legality']['status'], 'undetermined')
        self.assertEqual(r['reconstruction']['base_score'], 80*11/12)

    def test_known_illegal_drop_keeps_line_credit(self):
        r = self.grade(moves('A', CYCLE[:-1]+['N@f4']))
        self.assertEqual(r['counts']['C'], 11)
        self.assertEqual(r['legality']['status'], 'illegal')
        self.assertEqual(r['reconstruction']['base_score'], 80*11/13)
        self.assertAlmostEqual(r['scores']['total'], 20+80*11/13)

    def test_illegal_record_uses_line_formula(self):
        r = self.grade(moves('A', CYCLE[:3]+['?']*8+['P@h8']))
        self.assertEqual(r['legality']['status'], 'illegal')
        self.assertEqual(r['scores']['reconstruction'], 80*3/21)
        self.assertAlmostEqual(r['scores']['total'], 20+80*3/21)

    def test_legal_wrong_delivery_gap_uses_only_object_loss(self):
        ref = reference(explanation(a=['e4','d5','exd5'], b=['Nf3','Nf6'], operations=[op()]))
        r = self.grade(moves('A',['e4','d5','exd5']), moves('B',['Nf3','Nf6'])+'\n'+give(), ref)
        self.assertEqual((r['counts']['C'], r['counts']['H'], r['counts']['F']), (5,0,0))
        self.assertEqual(r['legality']['status'], 'legal')
        self.assertEqual(r['scores']['reconstruction'], 80*5/7)
        self.assertEqual(r['scores']['total'], 20+80*5/7)

    def test_multiple_records_on_one_line_are_unavailable_to_both_checks(self):
        ref = reference(explanation(a=CYCLE, b=['Nf3'], operations=[]))
        a = moves('A', CYCLE).replace('1A. Nf3\n1a. Nf6', '1A. Nf3 1a. Nf6')
        r = self.grade(a, '1B. Nf3', ref)
        self.assertEqual(r['replay']['status'], 'failed')
        self.assertEqual(r['legality']['status'], 'undetermined')
        self.assertEqual(r['reconstruction']['matched_lines'], len(CYCLE) - 1)
        self.assertEqual(r['reconstruction']['unmatched_submitted_lines'], 1)
        self.assertEqual([row['status'] for row in r['moves']['submitted'][:3]],
                         ['invalid', 'invalid', 'matched'])

    def test_illegal_capture_excludes_its_delivery_and_dependent_drop_only(self):
        ref = reference(explanation(a=['e4','d5','exd5'], b=['Nf3','P@e6','Ng1'], operations=[op()]))
        a = moves('A', ['e3', 'd5', 'exd5'])
        for with_supply in (True, False):
            with self.subTest(with_supply=with_supply):
                b = '1B. Nf3\n' + (give() + '\n' if with_supply else '') + '1b. P@e6\n2B. Ng1'
                r = self.grade(a, b, ref)
                self.assertEqual(r['legality']['status'], 'illegal')
                self.assertEqual([row['status'] for row in r['moves']['submitted']],
                                 ['substitution', 'matched', 'replay_conflict', 'matched',
                                  'replay_conflict' if with_supply else 'matched', 'matched'])
                expected = ['move', 'give', 'move'] if with_supply else ['move']
                self.assertEqual([item['kind'] for item in r['legality']['conflicts']], expected)
                if with_supply:
                    self.assertEqual(r['operations']['submitted'][0]['status'], 'replay_conflict')
                    self.assertEqual(r['reconstruction']['unmatched_submitted_lines'], 4)
                self.assertEqual(r['scores']['result'], 5)

    def test_capture_with_different_piece_excludes_matching_handover(self):
        # A legal capture of a knight instead of the reference pawn.
        a = moves('A', ['e4', 'Nf6', 'a3', 'Nd5', 'exd5'])
        ref = reference(explanation(a=['d4','d5','e4','a6','exd5'], b=['Nf3'],
                                    operations=[op(cause='A:5')]))
        r = self.grade(a, '1B. Nf3\n' + give(cause='A:5'), ref)
        self.assertEqual(r['legality']['status'], 'illegal')
        self.assertEqual(r['operations']['submitted'][0]['status'], 'replay_conflict')

    def test_missing_delivery_without_a_dependent_drop_is_an_omission(self):
        ref = reference(explanation(a=['e4','d5','exd5'], b=['Nf3'], operations=[op()]))
        r = self.grade(moves('A',['e4','d5','exd5']), '1B. Nf3', ref)
        self.assertEqual(r['legality']['status'], 'legal')
        self.assertEqual(r['scores']['reconstruction'], 64)
        self.assertEqual(r['counts']['F'], 0)

    def test_missing_delivery_needed_for_drop_remains_undetermined(self):
        game = parse(document(moves('A',['e4','d5','exd5']), moves('B',['Nf3','P@e6'])))
        r = replay_game(game)
        self.assertEqual(r['legality']['status'], 'undetermined')

    def test_wrong_recipient_is_illegal_even_with_an_unrelated_unknown(self):
        game = parse(document(moves('A',['e4','d5','exd5','?']), give(to='Bw')))
        r = replay_game(game)
        self.assertEqual(r['legality']['status'], 'illegal')
        self.assertIn('receiving seat', r['legality']['evidence']['reason'])

    def test_duplicate_delivery_of_one_captured_piece_is_illegal(self):
        b = give('first', at='B:0.1')+'\n'+give('second', at='B:0.2')
        r = replay_game(parse(document(moves('A',['e4','d5','exd5']), b)))
        self.assertEqual(r['legality']['status'], 'illegal')

    def test_a_different_board_may_supply_a_blocked_drop(self):
        b = moves('B',['Nf3'])+'\n'+give()+'\n1b. P@e6'
        r = replay_game(parse(document(moves('A',['e4','d5','exd5']), b)))
        self.assertEqual(r['status'], 'passed')
        self.assertEqual(r['legality']['status'], 'legal')

    def test_drop_dependency_cycle_has_no_legal_interleaving(self):
        a = '1A. Nf3\n'+give('from-b',cause='B:3',to='Ab')+'\n1a. P@e6\n2A. Nxe5'
        b = '1B. Nf3\n'+give('from-a',cause='A:3')+'\n1b. P@e6\n2B. Nxe5'
        r = replay_game(parse(document(a,b)))
        self.assertEqual(r['legality']['status'], 'illegal')
        self.assertGreater(r['legality']['evidence']['explored_states'], 0)

    def test_missing_check_symbol_is_a_notation_error_without_cap(self):
        mate = ['e4','e5','Bc4','Nc6','Qh5','Nf6','Qxf7#']
        r = self.grade(moves('A',mate[:-1]+['Qxf7']),ref=reference(explanation(a=mate,b=[],operations=[])))
        self.assertEqual(r['legality']['status'], 'legal')
        self.assertEqual(r['counts']['C'], 6)
        self.assertAlmostEqual(r['scores']['total'], 20+80*6/8)

    def test_capture_marker_errors_lose_only_the_move_without_a_legality_cap(self):
        payload, text = example()
        original=replay_game(parse(text))
        for before,after in [('17A. Rxc1','17A. Rc1'),('6B. Qxd8+','6B. Qd8+'),
                             ('1A. d4','1A. dxd4'),('5B. dxe5','5B. de5'),
                             ('21B. d8=Q+','21B. d8Q+')]:
            with self.subTest(change=after):
                changed=parse(text.replace(before,after))
                r=score_game(changed,payload,approved(),replay=replay_game)
                self.assertEqual(r['counts']['C'],125)
                self.assertEqual(r['counts']['H'],47)
                self.assertEqual((r['counts']['E'],r['counts']['F']),(0,0))
                self.assertEqual(r['legality']['status'],'legal')
                self.assertEqual(r['replay']['status'],'failed')
                self.assertEqual(r['scores']['result'],5)
                self.assertAlmostEqual(r['scores']['total'],20+80*172/174)
                self.assertEqual(r['legality']['evidence']['final_boards'],original['final_boards'])
                self.assertEqual(r['legality']['evidence']['final_pockets'],original['final_pockets'])

    def test_missing_disambiguation_is_unknown_not_proven_illegal(self):
        payload, text = example()
        text = text.replace('21b. Raxd8','21b. Rxd8')
        for content in (text,swap_boards(text)):
            with self.subTest(board_order=content.index('{[%wr board A]}')):
                r=score_game(parse(content),payload,approved(),replay=replay_game)
                self.assertEqual((r['counts']['C'],r['counts']['H']),(125,47))
                self.assertEqual((r['counts']['E'],r['counts']['F']),(0,0))
                self.assertEqual(r['legality']['status'],'undetermined')
                self.assertAlmostEqual(r['reconstruction']['base_score'],80*172/174)
                self.assertEqual(r['scores']['result'],5)

    def test_ambiguous_knight_move_does_not_trigger_illegal_cap(self):
        a=['d4','Nf6','Nf3','Ng8','Ng1','Nf6','Nf3','Ng8','Ng1','Nf6',
           'Nf3','Ng8','Nbd2']
        ref=reference(explanation(a=a,b=[],operations=[]))
        for last in ('Nbd2','Nfd2'):
            self.assertEqual(self.grade(moves('A',a[:-1]+[last]),ref=ref)['legality']['status'],'legal')
        r=self.grade(moves('A',a[:-1]+['Nd2']),ref=ref)
        self.assertEqual(r['counts']['C'],12)
        self.assertEqual(r['legality']['status'],'undetermined')
        self.assertAlmostEqual(r['reconstruction']['base_score'],80*12/14)

    def test_result_scoring_is_independent_of_format(self):
        text = document(moves('A',CYCLE))
        ref = reference(explanation(a=CYCLE,b=[],operations=[]))
        for changed, format_passed in [
            (text.replace('[Site "Provided video"]', '[Site "Elsewhere"]'), False),
            (text.replace('[Result "1-0"]', '[Result "0-1"]').replace('\n1-0\n', '\n0-1\n'), True),
            (text.replace('{[%wr board B]}', '{[%wr board A]}'), False),
        ]:
            with self.subTest(text=changed[-30:]):
                r=score_game(parse(changed),ref,approved(),replay=replay_game)
                self.assertIs(r['archive_format']['passed'], format_passed)
                self.assertEqual(r['scores']['result'],0)
                self.assertEqual(r['scores']['reconstruction'], 80 if format_passed else 0)
                self.assertEqual(r['scores']['total'], 95 if format_passed else 0)

    def test_bad_at_loses_only_its_object_and_not_archive_or_physical_legality(self):
        a=moves('A',['e4','d5','exd5'])
        text=document(a,'1B. Nf3\n'+give()).replace('at=B:1.1','at=B:1.2')
        ref=reference(explanation(a=['e4','d5','exd5'],b=['Nf3'],operations=[op()]))
        r=score_game(parse(text),ref,approved(),replay=replay_game)
        self.assertEqual(r['legality']['status'],'legal')
        self.assertEqual(r['scores']['result'],5)
        self.assertEqual(r['scores']['reconstruction'],80*4/6)

    def test_reference_needs_no_special_association_annotations(self):
        payload, text = example()
        self.assertNotIn('[%wr promotion', text)
        self.assertNotIn(' reason=', text)
        r=score_game(parse(text),payload,approved(),replay=replay_game)
        self.assertEqual(r['counts']['H'],47)
        self.assertEqual(r['legality']['status'],'legal')
        self.assertEqual(r['scores']['result'],5)
        self.assertEqual(r['scores']['total'],100)

    def test_not_running_legality_keeps_score(self):
        ref=reference(explanation(a=CYCLE,b=[],operations=[]))
        r=score_game(parse(document(moves('A',CYCLE))),ref,approved())
        self.assertEqual(r['reconstruction']['base_score'],80)
        self.assertEqual(r['legality']['status'],'undetermined')

    def test_missing_operation_id_is_a_notation_error_not_a_replay_crash(self):
        a=moves('A',['e4','d5','exd5'])
        text=document(a,'1B. Nf3\n'+give()).replace(' id=delivery','')
        ref=reference(explanation(a=['e4','d5','exd5'],b=['Nf3'],operations=[op()]))
        r=score_game(parse(text),ref,approved(),replay=replay_game)
        self.assertEqual(r['legality']['status'],'legal')
        self.assertEqual(r['counts']['H'],0)

    def test_broken_ordinary_comment_after_a_move_fails_archive(self):
        text=document(moves('A',CYCLE)).replace('1A. Nf3','1A. Nf3 {broken comment')
        ref=reference(explanation(a=CYCLE,b=[],operations=[]))
        r=score_game(parse(text),ref,approved(),replay=replay_game)
        self.assertEqual(r['reconstruction']['base_score'],80*11/13)
        self.assertFalse(r['archive_format']['passed'])
        self.assertEqual(r['scores']['result'],0)
        self.assertEqual(r['scores']['total'],0)

    def test_association_instruction_is_unknown_structure(self):
        payload, text = example()
        text=text.replace('{[%wr board B]}', '{[%wr promotion take=t pawn-out=p]}\n{[%wr board B]}')
        r=score_game(parse(text),payload,approved(),replay=replay_game)
        self.assertEqual(r['counts']['H'],47)
        self.assertEqual(r['scores']['result'],0)
        self.assertIn('unknown_operation',{i['code'] for i in r['archive_format']['issues']})

    def test_malformed_san_with_equals_does_not_invent_a_promotion_requirement(self):
        r=self.grade(moves('A',CYCLE[:-1]+['bad=SAN']))
        self.assertEqual(r['counts']['C'],11)
        self.assertEqual(r['scores']['result'],5)

    def test_mutual_early_capture_deliveries_have_a_legal_joint_replay(self):
        a=moves('A',['e4','d5'])+'\n'+give('from_b',cause='B:3',to='Ab')+'\n2A. exd5'
        b=moves('B',['e4','d5'])+'\n'+give('from_a',cause='A:3')+'\n2B. exd5'
        ref=reference(explanation(a=['e4','d5','exd5'],b=['e4','d5','exd5'],
            operations=[op('from_b',cause='B:3',to='Ab',board='A',gap=2),op('from_a',gap=2)]))
        r=self.grade(a,b,ref)
        self.assertEqual(r['legality']['status'],'legal')
        self.assertEqual(r['scores']['total'],100)
        self.assertTrue(any('begin_capture' in step for step in r['replay']['execution']))

    def test_independent_impossible_movement_is_not_masked_by_neighbor_unknown(self):
        for a in [['e5']+CYCLE[1:], CYCLE[:-1]+['Ke8'], CYCLE[:-1]+['a4']]:
            with self.subTest(a=a):
                ref=reference(explanation(a=CYCLE,b=['Nf3'],operations=[]))
                r=self.grade(moves('A',a),'1B. ?',ref)
                self.assertEqual(r['legality']['status'],'illegal')

    def test_initial_impossible_move_in_real_record_survives_neighbor_unknown(self):
        payload, text = example()
        text=text.replace('1A. d4','1A. d5').replace('1B. d4','1B. ?')
        r=score_game(parse(text),payload,approved(),replay=replay_game)
        self.assertEqual(r['counts']['C'],124)
        self.assertEqual(r['counts']['H'],47)
        self.assertEqual(r['legality']['status'],'illegal')

    def test_impossible_prefix_is_not_masked_by_later_invalid_content(self):
        for suffix, format_passed in (('{[%wr promotion]}', False), ('unrecognized', True),
                                      ('(1A. e4)', False), ('{[%wr board C]}', False)):
            with self.subTest(suffix=suffix):
                a=moves('A',['e5']+CYCLE[1:])+'\n'+suffix
                r=self.grade(a)
                self.assertEqual(r['counts']['C'],11)
                self.assertEqual(r['legality']['status'],'illegal')
                self.assertIs(r['archive_format']['passed'], format_passed)
                self.assertEqual(r['scores']['result'], 5 if format_passed else 0)

    def test_real_record_impossible_prefix_and_unknown_structure_get_numeric_cap(self):
        payload, text = example()
        text=text.replace('1A. d4','1A. d5',1).replace(
            '{[%wr board B]}','{[%wr promotion]}\n{[%wr board B]}',1)
        r=score_game(parse(text),payload,approved(),replay=replay_game)
        self.assertEqual((r['counts']['C'],r['counts']['H']),(125,47))
        self.assertEqual(r['legality']['status'],'illegal')
        self.assertEqual(r['scores']['result'],0)

    def test_unknown_structure_does_not_erase_the_other_board_initial_violation(self):
        text=document(moves('A',CYCLE)+'\n{[%wr unexplained]}','1B. e5')
        ref=reference(explanation(a=CYCLE,b=['Nf3'],operations=[]))
        for source in (text,swap_boards(text)):
            with self.subTest(b_first=source.index('board B')<source.index('board A')):
                r=score_game(parse(source),ref,approved(),replay=replay_game)
                self.assertEqual(r['counts']['C'],12)
                self.assertEqual(r['legality']['status'],'illegal')
                self.assertEqual((r['legality']['evidence']['board'],r['legality']['evidence']['ply']),('B',1))
                self.assertEqual(r['scores']['result'],0)

    def test_real_known_prefix_violations_survive_unknown_structure_and_board_order(self):
        payload, text = example()
        variants=[
            text.replace('1B. d4','1B. e5',1).replace(
                '{[%wr board B]}','{[%wr unexplained]}\n{[%wr board B]}',1),
            text.replace('1A. d4','1A. c4',1).replace(
                '\n1-0\n','\n{[%wr unexplained]}\n1-0\n'),
        ]
        for variant in variants:
            for source in (variant,swap_boards(variant)):
                with self.subTest(b_first=source.index('board B')<source.index('board A'),
                                  blocked_bishop='1A. c4' in source):
                    r=score_game(parse(source),payload,approved(),replay=replay_game)
                    blocked_bishop = '1A. c4' in source
                    self.assertEqual((r['counts']['C'],r['counts']['H']),(124 if blocked_bishop else 125,47))
                    if blocked_bishop:
                        rejected = [(row['board'], row['ply']) for row in r['moves']['submitted']
                                    if row['status'] == 'replay_conflict']
                        self.assertEqual(rejected, [('A', 5)])
                    self.assertEqual((r['counts']['E'],r['counts']['F']),(0,0))
                    self.assertEqual(r['legality']['status'],'illegal')
                    expected = 80*171/176 if blocked_bishop else 80*172/175
                    self.assertAlmostEqual(r['reconstruction']['base_score'], expected)
                    self.assertEqual(r['scores']['result'],0)

    def test_unknown_structure_after_moves_does_not_erase_independent_conflict(self):
        r=self.grade('1A. Nf3\n1a. Ke8\n{[%wr promotion]}')
        self.assertEqual(r['legality']['status'],'illegal')
        self.assertEqual(r['legality']['evidence']['ply'],2)

    def test_unknown_structure_without_an_independent_violation_remains_undetermined(self):
        ref=reference(explanation(a=['Nf3','Nf6'],b=[],operations=[]))
        for a in ('1A. Nf3 {[%wr promotion]} 1a. Nc6',
                  '1A. Nf3 {[%wr promotion]} 2a. Ke8'):
            with self.subTest(a=a):
                r=self.grade(a,ref=ref)
                self.assertEqual(r['legality']['status'],'undetermined')

    def test_a_captured_initial_pawn_no_longer_proves_a_blocked_move(self):
        a=moves('A',['Nf3','e5','Ng1','Bb4','a3','Bxd2+','Bxd2','Nf6','Bf4'])
        text=document(a+'\n{[%wr unexplained]}')
        for source in (text,swap_boards(text)):
            with self.subTest(b_first=source.index('board B')<source.index('board A')):
                self.assertEqual(replay_game(parse(source))['legality']['status'],'undetermined')

    def test_omitting_required_actions_loses_objects_without_extra_archive_penalty(self):
        payload, original = example()
        operations=payload['explanations'][0]['operations']
        causes={o['cause'] for o in operations if o['kind']=='take'}
        for one in causes | {'both'}:
            with self.subTest(cause=one):
                removed=causes if one=='both' else {one}
                text=original
                for o in operations:
                    if (o['kind']=='take' or o.get('reason')=='promotion-pawn') and o['cause'] in removed:
                        text='\n'.join(l for l in text.splitlines() if (' id='+o['id']+' ') not in l)+'\n'
                text=fixture_at(re.sub(r' at=[AB]:[0-9]+[.][0-9]+','',text))
                r=score_game(parse(text),payload,approved(),replay=replay_game)
                self.assertEqual(r['counts']['C'],126)
                self.assertEqual(r['counts']['H'],47-2*len(removed))
                self.assertEqual(r['counts']['F'],0)
                self.assertEqual(r['scores']['result'],5)



if __name__=='__main__':
    unittest.main()
