"""E: error-analysis tests — selection rule, label coverage and mapping impact on toy data."""
import unittest
from src.evaluation.errors import (BM25, CATEGORIES, E5, EXPANDED, RRF, analyse, is_failure, mapping_impact,
                                   read_labels, signals)


def case(qid, query, hits, ranks):
    methods = {m: {'metrics': {'DirectHit@5': hits.get(m, 1), 'nDCG@10': ranks.get(m, (0, 0.5))[1]},
                   'document_ids': ranks.get(m, (['x'], 0))[0]} for m in (BM25, EXPANDED, E5, RRF)}
    return {'id': qid, 'query': query, 'domain': 'D', 'relevance': {'a': 2}, 'methods': methods}


class Expander:
    mappings = {'房東': ['出租人']}
    contextual_expansions = []

    def expand(self, query):
        return ['出租人'] if '房東' in query else []


class ErrorAnalysisTests(unittest.TestCase):
    def test_failure_rule_uses_main_and_fused_methods(self):
        self.assertTrue(is_failure(case('q', '', {EXPANDED: 0}, {})))
        self.assertTrue(is_failure(case('q', '', {RRF: 0}, {})))
        self.assertFalse(is_failure(case('q', '', {BM25: 0, E5: 0}, {})))

    def test_labels_must_match_failures(self):
        report = {'datasets': [{'id': 'dev', 'cases': [
            case('q1', '房東不修', {EXPANDED: 0}, {EXPANDED: (['b', 'a'], .4), BM25: (['b'], .1)}),
            case('q2', '押金', {}, {})]}]}
        by_id = {d: {'text': '出租人應修繕' if d == 'a' else '其他', 'domain': 'D'} for d in 'abx'}
        tok = lambda s: [s[i:i + 2] for i in range(len(s) - 1)]
        failures, impact, summary = analyse(report, {'q9': {'category': '用詞落差'}}, by_id, tok, Expander())
        self.assertEqual([f['query_id'] for f in failures], ['q1'])
        self.assertEqual(summary['problems'], {'unlabelled': ['q1'], 'stale_labels': ['q9']})
        self.assertEqual(failures[0]['rank_BM25+小抄'], 2)
        self.assertEqual(impact[0]['mapping'], '房東')
        self.assertAlmostEqual(impact[0]['sum_query_delta'], .3)
        self.assertEqual(summary['mapping_coverage']['dev']['triggered'], 1)

    def test_multiple_answers_are_ranked_per_method(self):
        sample = case('q', '房屋', {}, {BM25: (['x', 'a'], .2), E5: (['b'], .6)})
        sample['relevance'] = {'missing': 2, 'a': 2, 'b': 2, 'x': 1}
        docs = {doc: {'text': doc, 'domain': 'D'} for doc in sample['relevance']}
        docs['b']['text'] = '房屋'
        result = signals('dev', sample, docs, lambda query: [query], Expander())
        self.assertEqual(result['rank_BM25'], 2)
        self.assertEqual(result['rank_E5'], 1)
        self.assertIsNone(result['rank_RRF'])
        self.assertEqual(result['shared_bigrams'], 1)

    def test_project_labels_are_valid(self):
        labels = read_labels()
        self.assertTrue(labels)
        self.assertTrue(all(r['category'] in CATEGORIES and r['explanation'] for r in labels.values()))


if __name__ == '__main__':
    unittest.main()
