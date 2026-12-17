"""dev/check_docs.py's checks of text outside the working tree: commit messages and PR descriptions."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import check_docs  # noqa: E402


class Messages(unittest.TestCase):
    def test_a_private_word_in_a_message_is_found(self):
        word = check_docs.PRIVATE_WORDS[0]
        self.assertEqual(check_docs.text_hits('title\n\nsee %s\\x' % word, [word]), [(3, word)])

    def test_git_comment_lines_are_skipped(self):
        word = check_docs.PRIVATE_WORDS[1]
        self.assertEqual(check_docs.text_hits('# %s/x\ntitle' % word, [word]), [])

    def test_local_words_join_the_message_check(self):
        with mock.patch.object(check_docs, 'local_words', return_value=('secret-name',)):
            words = check_docs.message_words(check_docs.ROOT)
        self.assertIn('secret-name', words)
        self.assertTrue(set(check_docs.PRIVATE_WORDS) <= set(words))

    def test_the_git_bash_path_form_is_private(self):
        self.assertTrue(check_docs.text_hits('cd /c/' + 'Users/someone', check_docs.PRIVATE_WORDS))


if __name__ == '__main__':
    unittest.main()
