"""E: tests for the PAT-tree mapping draft — evidence lookup and risk flags on toy data."""
import unittest
from src.evaluation.auto_mappings import build, read_csv, SEED
from src.phrase_mining.pat_tree import PATTreeIndex


def doc(doc_id, domain, text):
    return {'doc_id': doc_id, 'domain': domain, 'text': text, 'law_name': 'L', 'article_no': '1', 'source_url': 'u'}


class AutoMappingTests(unittest.TestCase):
    def setUp(self):
        self.docs = [doc('a', '勞動', '雇主應給付資遣費。資遣費依年資計算。'), doc('b', '租賃', '出租人應修繕租賃住宅。')]
        self.index = PATTreeIndex(self.docs)

    def test_evidence_flags_and_missing_target(self):
        seed = [{'domain': '勞動', 'target': '資遣費', 'colloquial': '遣散費', 'label': 'synonym'},
                {'domain': '勞動', 'target': '資遣費', 'colloquial': '年資', 'label': 'contextual'},
                {'domain': '租賃', 'target': '資遣費', 'colloquial': '遣散費', 'label': 'synonym'}]
        out, problems = build(seed, self.docs, self.index, {'勞動': {'資遣費': 1}}, {'散費'})
        self.assertEqual(len(out), 2)
        self.assertEqual(len(problems), 1)  # 資遣費 is not in any 租賃 article
        first, second = out
        self.assertEqual((first['doc_id'], first['source'], first['status']), ('a', 'PAT-tree 第 1 名', '待審'))
        self.assertIn('資遣費', first['evidence'])
        self.assertIn('與既有小抄重疊', first['flags'])
        self.assertIn('短詞易誤觸', second['flags'])
        self.assertIn('法條已有此詞(1條)', second['flags'])

    def test_project_seed_is_complete(self):
        rows = read_csv(SEED)
        self.assertTrue(rows)
        self.assertTrue(all(r['domain'] and r['target'] and r['colloquial'] and r['label'] for r in rows))
        self.assertTrue({r['label'] for r in rows} <= {'synonym', 'near_synonym', 'contextual'})


if __name__ == '__main__':
    unittest.main()
