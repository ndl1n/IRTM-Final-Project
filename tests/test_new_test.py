"""E: tests for the new-question evaluation helpers."""
import json
import unittest
from src.evaluation.new_test import QUESTIONS, qrels_for, read_pool


class NewTestTests(unittest.TestCase):
    def test_writer_answers_win_over_pool(self):
        questions = [{'id': 'N1', 'relevance': {'a': 2}}]
        qrels = qrels_for(questions, {'N1': {'a': 0, 'b': 1}})
        self.assertEqual(qrels, {'N1': {'a': 2, 'b': 1}})

    def test_frozen_questions_are_well_formed(self):
        data = json.loads(QUESTIONS.read_text(encoding='utf-8'))
        self.assertEqual(len(data['queries']), 22)
        self.assertTrue(all(any(g == 2 for g in q['relevance'].values()) for q in data['queries']))
        self.assertIsInstance(read_pool(), dict)


if __name__ == '__main__':
    unittest.main()
