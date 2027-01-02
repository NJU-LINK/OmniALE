"""Keep the musical content when only playback tempo is hidden."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from notation import parse


class TempoVisibility(unittest.TestCase):
    def score(self, marks, note_attrs=''):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'player_1.musicxml'
            path.write_text(f"""<score-partwise><part-list><score-part id="P1">
                <part-name>P1 Violin</part-name></score-part></part-list>
                <part id="P1"><measure number="1"><attributes><divisions>1</divisions>
                <key><fifths>0</fifths></key><time><beats>4</beats><beat-type>4</beat-type></time>
                <clef><sign>G</sign><line>2</line></clef></attributes>{marks}
                <note {note_attrs}><pitch><step>C</step><octave>4</octave></pitch>
                <duration>4</duration><type>whole</type></note></measure></part></score-partwise>""",
                encoding='utf-8')
            return parse(path, 1)

    hidden = ('<direction><direction-type><metronome print-object="no"><beat-unit>quarter</beat-unit>'
              '<per-minute>220</per-minute></metronome></direction-type><sound tempo="220"/></direction>')
    visible = ('<direction><direction-type><metronome><beat-unit>eighth</beat-unit>'
               '<per-minute>180</per-minute></metronome></direction-type></direction>')

    def test_hidden_tempo_equals_missing_not_missing_part(self):
        notes, meta = self.score(self.hidden)
        self.assertEqual((notes, meta), self.score(''))
        self.assertEqual(len(notes), 1)
        self.assertIsNone(meta['bpm'])
        self.assertLess(meta['E'][0], self.score(self.visible)[1]['E'][0])

    def test_visible_mark_wins_in_either_order(self):
        for marks in (self.hidden + self.visible, self.visible + self.hidden):
            self.assertEqual(self.score(marks), self.score(self.visible))
            self.assertEqual(self.score(marks)[1]['bpm'], 90)

    def test_hidden_ancestor_or_number_cannot_set_clock(self):
        for name in ('direction', 'direction-type', 'per-minute'):
            marks = self.visible.replace(f'<{name}>', f'<{name} print-object="no">')
            self.assertIsNone(self.score(marks)[1]['bpm'])
        self.assertIsNone(self.score(self.visible.replace('180', 'not numeric'))[1]['bpm'])

    def test_hidden_notes_and_playback_overrides_still_fail(self):
        with self.assertRaisesRegex(ValueError, 'hidden or styled note'):
            self.score(self.hidden, 'print-object="no"')
        with self.assertRaisesRegex(ValueError, 'playback override'):
            self.score(self.hidden.replace('sound tempo', 'sound pizzicato="yes" tempo'))
