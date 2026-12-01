#!/usr/bin/env python3
"""Regression checks for delimiters and record integrity in the testvoc runner."""
import tempfile
from pathlib import Path
import unittest
import testvoc


class TestStreamFormat(unittest.TestCase):
    def test_percent_entry_is_not_a_separator(self):
        self.assertEqual(testvoc.split_expansion('%:%<num>'), (':', '%<num>'))

    def test_colons_in_escaped_text_and_tags(self):
        self.assertEqual(testvoc.split_expansion(r'a\:b:>:\:<num>'), (':>:', r'\:<num>'))
        self.assertEqual(testvoc.split_expansion('x:<tag:variant><n>'), (':', '<tag:variant><n>'))

    def test_directional_separator(self):
        self.assertEqual(testvoc.split_expansion('x:<:x<n>'), (':<:', 'x<n>'))

    def test_existing_slash_escape_is_preserved(self):
        self.assertEqual(testvoc.escape_key(r'hab\/km²<n>'), r'hab\/km²<n>')
        self.assertEqual(testvoc.escape_key('hab/km²<n>'), r'hab\/km²<n>')

    def test_unterminated_record_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'records.bin'
            path.write_bytes(b'one\0two')
            with self.assertRaises(ValueError):
                list(testvoc.frames(path))
            path.write_bytes(b'one\0two\0')
            self.assertEqual(list(testvoc.frames(path)), ['one', 'two'])


if __name__ == '__main__':
    unittest.main()
