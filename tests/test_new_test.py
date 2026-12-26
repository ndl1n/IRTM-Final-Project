"""E: tests for the new-question evaluation helpers."""
import json
import unittest
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from src.evaluation.new_test import QUESTIONS, POOL_FIELDS, build_methods, qrels_for, read_pool, write_csv


class NewTestTests(unittest.TestCase):
    def test_semantic_methods_follow_service_registry(self):
        service = SimpleNamespace(documents=[], retriever=object(), search_methods={},
                                  expanded_retriever=SimpleNamespace(mappings={}, contextual_expansions=[]))
        self.assertEqual(len(build_methods(service, {})[0]), 3)
        service.search_methods.update(multilingual_e5_small=object(), rrf_bm25_e5=object())
        methods, _ = build_methods(service, {})
        self.assertIs(methods['E5'], service.search_methods['multilingual_e5_small'])
        self.assertIs(methods['RRF'], service.search_methods['rrf_bm25_e5'])

    def test_finished_pool_replaces_previous_tasks_with_header(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'pool-todo.csv'
            write_csv(path, [{'query_id': 'N01'}], POOL_FIELDS)
            write_csv(path, [], POOL_FIELDS)
            with path.open(encoding='utf-8-sig', newline='') as stream:
                self.assertEqual(list(csv.reader(stream)), [list(POOL_FIELDS)])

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
