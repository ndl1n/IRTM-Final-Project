import copy
import math
import unittest
from src.services import LawExploreService, ServiceError, ROOT
from src.corpus.validation import validate_records
from src.corpus.parser import parse_broker_fee, parse_official, parse_rental_rules
from src.phrase_mining.reference import ReferencePhraseIndex, positions
from src.retrieval.bm25 import BM25Baseline
from src.retrieval.snippets import search_excerpt
from src.retrieval.tfidf import TFIDFCosine
from src.evaluation.metrics import evaluate
import json

class CorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.s=LawExploreService()

    def test_source_roundtrip(self):
        scopes=json.loads((ROOT/'config/scope.json').read_text(encoding='utf-8'))
        manifest=json.loads((ROOT/'data/seed/source_manifest.json').read_text(encoding='utf-8'))
        parsed=parse_official(ROOT/'data/seed/official_sample.xml',scopes,self.s.corpus_id,manifest['retrieved_at'])
        self.assertEqual(sum(len(s["articles"]) for s in scopes),len(parsed))
        source=manifest['rental_rules']
        rules=parse_rental_rules(ROOT/source['points_file'],source,self.s.corpus_id)
        fee_source = manifest['broker_fee']
        fee = parse_broker_fee(ROOT/fee_source['text_file'], fee_source, self.s.corpus_id)
        self.assertEqual(sorted(parsed + rules + [fee], key=lambda doc: doc['doc_id']), self.s.documents)
        power_rule=self.s.by_id['moi_residential_lease_required_6']
        self.assertIn('當期每度平均電價',power_rule['text'])
        result=self.s.search('不得遷入戶籍',5,'租賃')
        self.assertIn('moi_residential_lease_prohibited_4',{doc['doc_id'] for doc in result['results']})
        self.assertGreater(len(parsed),400)
        self.assertIn("moj_B0000001_463-1",self.s.by_id)
        self.assertTrue(all(d["text"].strip() not in ("（刪除）", "(刪除)") for d in parsed))

    def test_expansion_preserves_complete_official_texts_and_version_status(self):
        fee = self.s.by_id['moi_broker_fee_standard_1']
        self.assertEqual(fee['document_type'], 'administrative_rule')
        self.assertEqual(len(fee['text'].splitlines()), 6)
        self.assertIn('二、前項規定', fee['text'])
        self.assertIn('查明後以適當方式通知當事人', self.s.by_id['moj_I0050021_12']['text'])
        self.assertIn('moj_I0050021_27', self.s.by_id)
        self.assertNotIn('moj_I0050021_21-1', self.s.by_id)
        self.assertEqual(self.s.by_id['moj_K0040012_92-2']['effective_status'], 'pending')

    def test_tamper_duplicate_and_cross_corpus(self):
        bad=copy.deepcopy(self.s.documents);bad[0]['text']+='x'
        with self.assertRaises(ValueError):validate_records(bad)
        with self.assertRaises(ValueError):validate_records(self.s.documents*2)
        with self.assertRaises(ValueError):validate_records(self.s.documents,'benchmark_v1')
        with self.assertRaises(ServiceError):self.s.check_corpus('benchmark_v1')

    def test_phrase_invariants_and_context(self):
        for phrase in self.s.phrases:
            result=self.s.phrase(phrase)
            self.assertEqual(result['frequency'],sum(d['tf'] for d in result['documents']))
            self.assertEqual(result['df'],len(result['documents']))
            for d in result['documents']:
                for p in d['positions']:
                    self.assertEqual(self.s.by_id[d['doc_id']]['text'][p['start']:p['end']],phrase)
                for c in d['contexts']:
                    self.assertEqual(c['text'][c['match_start']:c['match_end']],phrase)

    def test_literal_overlap_unicode_and_boundaries(self):
        self.assertEqual(positions('哈哈哈','哈哈'),[{'start':0,'end':2},{'start':1,'end':3}])
        self.assertEqual(positions('😀修繕','修繕'),[{'start':1,'end':3}])
        index=ReferencePhraseIndex([{'doc_id':'a','text':'出租'},{'doc_id':'b','text':'人'}])
        self.assertEqual(index.lookup('出租人')['frequency'],0)
        self.assertEqual(index.lookup('不存在')['df'],0)

    def test_search_determinism_and_domain(self):
        a=self.s.search('工資',5,'勞動')
        self.assertEqual(a,self.s.search('工資',5,'勞動'))
        self.assertTrue(a['results'])
        self.assertTrue(all(d['domain']=='勞動' for d in a['results']))
        self.assertEqual(self.s.search('zzzzzzzzz')['results'],[])
        for query in ('',' '*5,'x'*201):
            with self.assertRaises(ServiceError):self.s.search(query)
        with self.assertRaises(ServiceError):self.s.search('工資',0)

    def test_bm25_known_score_and_ties(self):
        docs=[{'doc_id':'b','text':'a','domain':'x'},{'doc_id':'a','text':'a','domain':'x'}]
        ranked=BM25Baseline(docs).search('a')
        self.assertEqual([d['doc_id'] for d in ranked],['a','b'])
        self.assertAlmostEqual(ranked[0]['score'],math.log(1+0.5/2.5),places=5)

    def test_bm25_weighted_expansion_and_length_factors(self):
        documents = [
            {'doc_id': 'a', 'text': 'apple pear', 'domain': 'x'},
            {'doc_id': 'b', 'text': 'pear', 'domain': 'x'},
            {'doc_id': 'c', 'text': 'apple banana banana banana', 'domain': 'x'},
        ]
        bm25 = BM25Baseline(documents)
        self.assertEqual(bm25.search('apple', added_terms=['apple pear'], expansion_weight=0),
                         bm25.search('apple'))
        self.assertEqual(bm25.search('apple', added_terms=['apple pear'], expansion_weight=1),
                         bm25.search('apple pear'))
        rows = bm25.search('apple', added_terms=['apple pear'], expansion_weight=.5, explain=True)
        doc_a = next(row for row in rows if row['doc_id'] == 'a')
        self.assertAlmostEqual(doc_a['original_score'] + doc_a['weighted_expansion_score'],
                               doc_a['score'], places=5)
        self.assertAlmostEqual(doc_a['expansion_score'] * .5, doc_a['weighted_expansion_score'], places=5)
        raw = bm25.search('apple', b=0, explain=True)
        self.assertEqual([row['length_factor'] for row in raw], [1, 1])
        self.assertAlmostEqual(raw[0]['score'], raw[1]['score'])
        self.assertEqual(bm25.b, .75)

    def test_tfidf_cosine_scores_and_ties(self):
        docs = [
            {'doc_id': 'c', 'text': 'common rare', 'domain': 'x'},
            {'doc_id': 'b', 'text': 'common common', 'domain': 'y'},
            {'doc_id': 'a', 'text': 'common', 'domain': 'x'},
        ]
        retriever = TFIDFCosine(docs)
        ranked = retriever.search('ＣＯＭＭＯＮ unknown')
        self.assertEqual([row['doc_id'] for row in ranked], ['a', 'b', 'c'])
        self.assertEqual([row['score'] for row in ranked[:2]], [1.0, 1.0])
        rare_idf = 1 + math.log(4 / 2)
        self.assertAlmostEqual(ranked[2]['score'], 1 / math.sqrt(1 + rare_idf**2), places=6)
        self.assertEqual(retriever.search('common', 1, 'y'), [ranked[1]])
        self.assertEqual(retriever.search('unknown'), [])

    def test_rental_repair_expansion_uses_context(self):
        queries = (
            '租屋漏水，房東一直不修怎麼辦？',
            '租屋處天花板漏水，房東不肯修理怎麼辦？',
            '租的房子漏水，房東拖著不修，我可以怎麼辦？',
            '租屋處漏水，可以查哪些規定？',
            '租屋的浴室壞了，房東一直不修怎麼辦？',
        )
        target_docs = {'moj_B0000001_429', 'moj_B0000001_430'}
        for query in queries:
            with self.subTest(query=query):
                result = self.s.search(query, expand=True)
                self.assertEqual(set(result['expanded_terms']), {'修繕', '出租人', '租賃物'})
                self.assertLessEqual(target_docs, {row['doc_id'] for row in result['results']})
        for query, domain in (
            ('網購買到漏水的水壺，賣家一直不修怎麼辦？', None),
            ('租屋押金可以收幾個月？', None),
            ('租屋處漏水，可以查哪些規定？', '消費'),
        ):
            with self.subTest(query=query, domain=domain):
                self.assertNotIn('修繕', self.s.search(query, domain=domain, expand=True)['expanded_terms'])
        result = self.s.search('租屋漏水需要修繕，應該找出租人嗎？', expand=True)
        self.assertEqual(result['expanded_terms'], ['租賃物'])

    def test_suggestions_and_jaccard_have_evidence(self):
        for s in self.s.search('出租人')['suggestions']:
            self.assertTrue(s['source_doc_ids'])
            for doc_id in s['source_doc_ids']:self.assertIn(s['phrase'],self.s.by_id[doc_id]['text'])
        for r in self.s.phrase('修繕')['related_terms']:
            a={d['doc_id'] for d in self.s.phrase_index.lookup('修繕')['documents']}
            b={d['doc_id'] for d in self.s.phrase_index.lookup(r['phrase'])['documents']}
            self.assertEqual(r['score'],len(a&b)/len(a|b))

    def test_phrase_profile_uses_exact_corpus_statistics_and_contexts(self):
        profile = self.s.phrase('租賃契約', profile=True)
        reference = ReferencePhraseIndex(self.s.documents).lookup('租賃契約')
        self.assertEqual((profile['frequency'], profile['df'], profile['length']),
                         (reference['frequency'], reference['df'], 4))
        self.assertEqual(sum(profile[field] for field in ('article_count', 'contract_rule_count',
                                                         'administrative_rule_count')), profile['df'])
        self.assertEqual(self.s.phrase('仲介業務', profile=True)['administrative_rule_count'], 1)
        self.assertEqual(sum(profile['domain_counts'].values()), profile['df'])
        self.assertEqual(profile['statistics']['quality_score'], self.s.phrase_scores['租賃契約'])
        self.assertEqual([doc['tf'] for doc in profile['documents']],
                         sorted((doc['tf'] for doc in profile['documents']), reverse=True))
        for row in profile['common_contexts']:
            exact = self.s.phrase_index.lookup(row['phrase'])
            self.assertEqual((row['frequency'], row['df']), (exact['frequency'], exact['df']))
        single = self.s.phrase('車', profile=True)
        self.assertIsNone(single['statistics']['pmi'])
        self.assertGreater(single['statistics']['left_entropy'], 0)

    def test_phrase_profile_suggests_real_terms_for_a_literal_miss(self):
        for term, near, reason in (
            ('修繕義務', '修繕', 'substring'),
            ('房東', '出租人', 'colloquial_mapping'),
        ):
            with self.subTest(term=term):
                profile = self.s.phrase(term, profile=True)
                self.assertEqual(profile['df'], 0)
                self.assertTrue(all(value is None for value in profile['statistics'].values()))
                self.assertEqual(profile['nearby_phrases'][0],
                                 {'phrase': near, 'df': self.s.phrase(near)['df'], 'reason': reason})

    def test_search_excerpt_finds_late_literal_matches_in_unicode(self):
        text = '前' * 220 + '😀租賃物出租人修繕。' + '後' * 220
        excerpt = search_excerpt(text, ['租賃', '租賃物', '出租人', '修繕'])
        snippet = excerpt['snippet']
        self.assertIn(snippet, text)
        self.assertTrue(excerpt['snippet_truncated_start'])
        self.assertTrue(excerpt['snippet_truncated_end'])
        self.assertEqual([snippet[hit['start']:hit['end']] for hit in excerpt['snippet_matches']],
                         ['租賃物', '出租人', '修繕'])

class MetricTests(unittest.TestCase):
    def test_hand_calculated(self):
        m=evaluate({'q':['x','a','b']},{'q':{'a':2,'b':1}})['metrics']
        self.assertEqual(m['MRR@10'],.5);self.assertEqual(m['Recall@5'],1)
        self.assertAlmostEqual(m['nDCG@10'],(3/math.log2(3)+1/math.log2(4))/(3+1/math.log2(3)))

    def test_missing_run_is_zero_and_invalid_judgments_fail(self):
        self.assertEqual(evaluate({}, {'q':{'a':1}})['metrics']['MRR@10'],0)
        with self.assertRaises(ValueError):evaluate({'q':['a','a']},{'q':{'a':1}})
        with self.assertRaises(ValueError):evaluate({}, {'q':{'a':0}})
        with self.assertRaises(ValueError):evaluate({'unknown':[]},{'q':{'a':1}})

if __name__=='__main__':unittest.main()
