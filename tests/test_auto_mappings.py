"""E: tests for the PAT-tree mapping draft — evidence lookup and risk flags on toy data."""
import unittest
from src.evaluation.auto_mappings import ACCEPTED, apply_review, build, load_auto_mappings, read_csv, SEED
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

    def test_apply_review_rules(self):
        by_id = {d['doc_id']: d for d in self.docs}
        draft = [{'id': 'AM_1', 'colloquial': '遣散費', 'target': '資遣費', 'doc_id': 'a', 'label': 'synonym',
                  'evidence': 'e', 'source': 's', 'source_url': 'u', 'reviewer': '', 'status': '待審'},
                 {'id': 'AM_2', 'colloquial': '年資', 'target': '資遣費', 'doc_id': 'a', 'label': 'contextual',
                  'evidence': 'e', 'source': 's', 'source_url': 'u', 'reviewer': '', 'status': '待審'}]
        ok = [{'id': 'AM_1', 'status': '採用', 'colloquial': '遣散費', 'target': '資遣費', 'review_note': '領域常用詞'},
              {'id': 'AM_2', 'status': '刪除', 'colloquial': '年資', 'target': '資遣費', 'review_note': '太模糊'}]
        merged, accepted, problems = apply_review(draft, ok, by_id, 'c')
        self.assertEqual(problems, [])
        self.assertEqual([r['text'] for r in accepted], ['遣散費'])
        self.assertNotIn('reviewer', merged[0])
        bad = [dict(ok[0], target='出租人'), dict(ok[1], review_note='')]
        _, accepted, problems = apply_review(draft, bad, by_id, 'c')
        self.assertEqual(accepted, [])
        self.assertEqual(len(problems), 3)  # changed without 修改, target not in article, missing reason

    def test_project_accepted_mappings_load(self):
        rows = read_csv(ACCEPTED)
        self.assertTrue(rows and all(r['kind'] == 'mapping' and r['author'] == 'E' for r in rows))
        self.assertEqual(sum(len(v) for v in load_auto_mappings().values()), len(rows))


if __name__ == '__main__':
    unittest.main()
