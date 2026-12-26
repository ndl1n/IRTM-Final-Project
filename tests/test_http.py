import json
import threading
import unittest
import urllib.request
import urllib.error
from urllib.parse import urlencode, quote
from src.api.server import create_server
from src.services import LawExploreService

class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service=LawExploreService()
        cls.server=create_server(port=0,service=cls.service)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.base='http://127.0.0.1:'+str(cls.server.server_port)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join()

    def request(self,path):
        try:
            with urllib.request.urlopen(self.base+path,timeout=5) as r:return r.status,r.read()
        except urllib.error.HTTPError as e:return e.code,e.read()

    def test_phrase_filter_candidates_and_excerpts_follow_all_selected_terms(self):
        def fetch(terms):
            return self.request('/phrase-filter?' + urlencode({
                'corpus_id': self.service.corpus_id, 'term': terms}, doseq=True))

        terms = ['押金', '點交']
        status, body = fetch(terms)
        self.assertEqual(status, 200)
        result = json.loads(body)
        expected = [d for d in self.service.documents if all(t in d['text'] for t in terms)]
        self.assertEqual({d['doc_id'] for d in expected}, {d['doc_id'] for d in result['documents']})
        self.assertTrue(result['candidates'])
        for candidate in result['candidates']:
            self.assertNotIn(candidate['phrase'], terms)
            self.assertEqual(candidate['cooccurrence_df'],
                             sum(candidate['phrase'] in d['text'] for d in expected))
        third = '所有權'
        status, body = fetch(terms + [third])
        self.assertEqual(status, 200)
        docs = json.loads(body)['documents']
        self.assertEqual(len(docs), sum(third in d['text'] for d in expected))
        self.assertTrue(docs)
        for doc in docs:
            highlighted = []
            for excerpt in doc['excerpts']:
                self.assertIn(excerpt['text'], self.service.by_id[doc['doc_id']]['text'])
                highlighted.extend(excerpt['text'][r['start']:r['end']] for r in excerpt['ranges'])
            self.assertEqual(set(highlighted), set(terms + [third]))
        self.assertEqual(json.loads(fetch(terms + ['無此測試詞組'])[1])['documents'], [])
        self.assertEqual(fetch([])[0], 400)

    def test_end_to_end_search_document_phrase(self):
        corpus=self.service.corpus_id
        status,body=self.request('/search?'+urlencode({'query':'修繕','corpus_id':corpus}))
        self.assertEqual(status,200);data=json.loads(body);self.assertTrue(data['results'])
        status,body=self.request('/documents/'+data['results'][0]['doc_id']+'?corpus_id='+corpus)
        self.assertEqual(status,200);self.assertTrue(json.loads(body)['text'])
        status,body=self.request('/phrases/'+quote('修繕')+'?corpus_id='+corpus)
        self.assertEqual(status,200);self.assertGreater(json.loads(body)['frequency'],0)

    def test_errors_and_static_isolation(self):
        for path in ('/search?query=x','/documents/missing?corpus_id='+self.service.corpus_id,'/data/raw/official/laws.xml','/docs/../config/project.json','/docs/%2e%2e/config/project.json'):
            self.assertEqual(self.request(path)[0],404,path)
        self.assertEqual(self.request('/search?'+urlencode({'query':'','corpus_id':self.service.corpus_id}))[0],400)
        self.assertEqual(self.request('/search?'+urlencode({'query':'x','top_k':'abc','corpus_id':self.service.corpus_id}))[0],400)

    def test_phrase_cooccurrence_evidence_is_optional_and_matches_source(self):
        path = '/phrases/' + quote('押金') + '?' + urlencode({'corpus_id': self.service.corpus_id})
        status, body = self.request(path)
        self.assertEqual(status, 200)
        summary = next(row for row in json.loads(body)['related_terms'] if row['phrase'] == '點交')
        self.assertNotIn('evidence', summary)

        status, body = self.request(path + '&evidence=1')
        self.assertEqual(status, 200)
        row = next(row for row in json.loads(body)['related_terms'] if row['phrase'] == '點交')
        self.assertEqual({key: row[key] for key in summary}, summary)
        self.assertEqual(row['cooccurrence_df'], 4)
        status, body = self.request(path + '&' + urlencode({'candidate': '點交'}))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['related_terms'], [row])
        status, body = self.request(path + '&' + urlencode({'candidate': '蒐集'}))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['related_terms'], [])
        self.assertEqual([item['doc_id'] for item in row['evidence']], row['cooccurrence_doc_ids'])
        for item in row['evidence']:
            text = self.service.by_id[item['doc_id']]['text']
            self.assertEqual([match['phrase'] for match in item['matches']], ['押金', '點交'])
            for match in item['matches']:
                self.assertTrue(match['positions'])
                self.assertEqual(len(match['positions']), len(match['contexts']))
                for hit, context in zip(match['positions'], match['contexts']):
                    self.assertEqual(text[hit['start']:hit['end']], match['phrase'])
                    self.assertEqual(context['text'][context['match_start']:context['match_end']], match['phrase'])

    def test_phrase_profile_preserves_graph_edges_and_evidence(self):
        path = '/phrases/' + quote('租賃契約') + '?' + urlencode({'corpus_id': self.service.corpus_id})
        status, body = self.request(path + '&profile=1')
        self.assertEqual(status, 200)
        profile = json.loads(body)
        self.assertEqual(len(profile['related_terms']), 7)
        self.assertTrue(profile['common_contexts'])
        _, body = self.request(path)
        self.assertEqual(profile['related_terms'][:5], json.loads(body)['related_terms'])
        edge = profile['related_terms'][0]
        _, body = self.request(path + '&' + urlencode({'candidate': edge['phrase']}))
        evidence = json.loads(body)['related_terms'][0]
        self.assertEqual(evidence['cooccurrence_df'], edge['cooccurrence_df'])
        self.assertEqual(len(evidence['evidence']), edge['cooccurrence_df'])

    def test_relation_preview_uses_source_text_for_different_pairs(self):
        for term, candidate in [('個人資料', '蒐集'), ('蒐集', '個人資料'), ('押金', '點交')]:
            path = '/phrases/' + quote(term) + '?' + urlencode({
                'corpus_id': self.service.corpus_id, 'candidate': candidate})
            status, body = self.request(path)
            self.assertEqual(status, 200)
            preview = json.loads(body)['preview']
            excerpt, = preview['excerpts']
            self.assertIn(excerpt['text'], self.service.by_id[preview['doc_id']]['text'])
            self.assertEqual({excerpt['text'][r['start']:r['end']] for r in excerpt['ranges']},
                             {term, candidate})

    def test_search_expansion_uses_c_mappings_without_changing_default(self):
        path = '/search?' + urlencode({'query': '網購退貨', 'domain': '消費',
                                       'corpus_id': self.service.corpus_id})
        status, body = self.request(path)
        self.assertEqual(status, 200)
        baseline = json.loads(body)
        self.assertEqual(baseline['expanded_terms'], [])
        status, body = self.request(path + '&expand=1')
        self.assertEqual(status, 200)
        expanded = json.loads(body)
        self.assertEqual(expanded['method'], 'mapping_expansion_bm25')
        self.assertIn('通訊交易', expanded['expanded_terms'])
        self.assertTrue(expanded['results'])
        self.assertTrue(all(item['domain'] == '消費' for item in expanded['results']))
        self.assertNotEqual(baseline['results'], expanded['results'])

    def test_search_comparison_matches_individual_methods(self):
        params = urlencode({'query': '租屋處漏水', 'domain': '租賃', 'top_k': 3,
                            'corpus_id': self.service.corpus_id})
        status, body = self.request('/search/compare?' + params)
        self.assertEqual(status, 200)
        comparison = json.loads(body)
        self.assertEqual(comparison['top_k'], 3)
        self.assertEqual(comparison['domain_filter'], '租賃')
        methods = comparison['methods']
        self.assertEqual([item['method'] for item in methods[:3]], [
            'character_bigram_bm25_baseline',
            'mapping_expansion_bm25',
            'character_bigram_tfidf_cosine',
        ])
        self.assertEqual([item['method'] for item in methods], list(self.service.search_methods))
        for item in methods:
            with self.subTest(method=item['method']):
                status, body = self.request('/search?' + params + '&method=' + item['method'])
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body), item)
                self.assertTrue(item['method_version'])
                self.assertEqual([row['rank'] for row in item['results']], [1, 2, 3])
                self.assertTrue(all(row['domain'] == '租賃' for row in item['results']))
        status, body = self.request('/search?' + params + '&expand=1')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), methods[1])

    def test_invalid_comparison_parameters(self):
        params = urlencode({'query': '修繕', 'corpus_id': self.service.corpus_id})
        for path, error in (
            ('/search?' + params + '&method=', 'invalid_method'),
            ('/search?' + params + '&method=unknown', 'invalid_method'),
            ('/search?' + params + '&method=mapping_expansion_bm25&expand=1', 'conflicting_search_options'),
            ('/search/compare?' + params + '&method=unknown', 'conflicting_search_options'),
            ('/search/compare?' + params + '&top_k=0', 'invalid_top_k'),
            ('/search/compare?' + params + '&term=', 'invalid_refinement_terms'),
            ('/search/compare?' + params + '&term=x' * 9, 'invalid_refinement_terms'),
        ):
            status, body = self.request(path)
            self.assertEqual(status, 400)
            self.assertEqual(json.loads(body)['error']['code'], error)

    def test_search_refinements_apply_to_each_ranker_and_keep_original_query(self):
        query = '租屋漏水，房東一直不修怎麼辦？'
        params = urlencode({'query': query, 'term': ['修繕', ' 修繕 ', '房東'],
                            'corpus_id': self.service.corpus_id}, doseq=True)
        status, body = self.request('/search/compare?' + params)
        self.assertEqual(status, 200)
        comparison = json.loads(body)
        self.assertEqual(comparison['refinement_terms'], ['修繕'])
        for result in comparison['methods']:
            self.assertEqual(result['query'], query)
            self.assertEqual(result['refinement_terms'], ['修繕'])
            self.assertNotIn('修繕', result['expanded_terms'])
            _, separate = self.request('/search?' + params + '&method=' + result['method'])
            self.assertEqual(json.loads(separate), result)
            if result['method'] == 'multilingual_e5_small':
                continue
            card = next(row for row in result['results'] if row['doc_id'] == 'moj_B0000001_430')
            self.assertIn(card['snippet'], self.service.by_id[card['doc_id']]['text'])
            self.assertIn('修繕', [card['snippet'][hit['start']:hit['end']]
                                 for hit in card['snippet_matches']])

    def test_frontend_and_guides(self):
        for path in ('/','/style.css','/app.js','/phrase-explorer.js','/team','/meta','/health','/docs/TEAM.md','/docs/TECHNICAL.md'):
            status,body=self.request(path);self.assertEqual(status,200,path);self.assertTrue(body)
        with urllib.request.urlopen(self.base + '/legal-search-hero.webp') as response:
            self.assertEqual(response.headers.get_content_type(), 'image/webp')
            self.assertEqual(response.read(4), b'RIFF')
        with urllib.request.urlopen(self.base + '/phrase-explorer-hero.webp') as response:
            self.assertEqual(response.headers.get_content_type(), 'image/webp')
            self.assertEqual(response.read(4), b'RIFF')

    def test_research_report_covers_eleven_domains_and_five_methods(self):
        status, body = self.request('/research/results')
        self.assertEqual(status, 200)
        report = json.loads(body)
        self.assertEqual(report['corpus_id'], self.service.corpus_id)
        self.assertEqual([(row['id'], row['query_count']) for row in report['datasets']],
                         [('development', 70), ('holdout', 16), ('civil', 24)])
        self.assertEqual(report['domain_counts'], self.service.domain_counts)
        civil = report['datasets'][-1]['cases']
        domains = {row['domain'] for row in civil}
        self.assertEqual(len(domains), 6)
        for domain in domains:
            self.assertEqual(sum(row['domain'] == domain for row in civil), 4)
        self.assertEqual({row['domain'] for group in report['datasets'] for row in group['cases']},
                         self.service.domain_counts.keys())
        self.assertIn('multilingual_e5_small', report['methods'])
        for dataset in report['datasets']:
            self.assertEqual(dataset['judged_candidates'], dataset['total_candidates'])
            self.assertEqual(len(dataset['methods']), 5)
            for case in dataset['cases']:
                methods = case['methods']
                sources = [methods[name]['document_ids'] for name in
                           ('mapping_expansion_bm25', 'multilingual_e5_small')]
                def score(key):
                    return sum(1 / (61 + ids.index(key)) for ids in sources if key in ids)
                expected = sorted(dict.fromkeys(sources[0] + sources[1]), key=score, reverse=True)
                self.assertEqual(methods['rrf_bm25_e5']['document_ids'], expected[:10])
            self.assertEqual(dataset['total_candidates'] - dataset['judged_candidates'],
                             sum(len(case['unjudged_document_ids']) for case in dataset['cases']))
            for method, metrics in dataset['methods'].items():
                observed = sum(1 - len(set(case['unjudged_document_ids']) & set(ids)) / len(ids)
                               for case in dataset['cases'] if (ids := case['methods'][method]['document_ids']))
                self.assertAlmostEqual(metrics['judged_at_10'], observed / dataset['query_count'])
                hits = []
                for case in dataset['cases']:
                    result = case['methods'][method]
                    ids = result['document_ids']
                    hit = int(any(case['relevance'].get(doc_id) == 2 for doc_id in ids[:5]))
                    self.assertEqual(result['metrics']['DirectHit@5'], hit)
                    self.assertEqual(result['judged_count'],
                                     len(set(ids) - set(case['unjudged_document_ids'])))
                    if dataset['id'] == 'civil':
                        self.assertNotIn(ids[0], case['unjudged_document_ids'])
                    hits.append(hit)
                self.assertAlmostEqual(metrics['DirectHit@5'], sum(hits) / dataset['query_count'])

    def test_bm25_experiments_return_live_ranks_and_measured_coverage(self):
        status, body = self.request('/research/bm25-results')
        self.assertEqual(status, 200)
        snapshot = json.loads(body)
        self.assertEqual(snapshot['index_id'], self.service.index_id)
        self.assertEqual(snapshot['query_count'], 70)
        self.assertEqual(set(snapshot['experiments']), {'expansion', 'length'})
        self.assertEqual(snapshot['unjudged_union_count'], 0)
        for experiment in snapshot['experiments'].values():
            for setting in experiment['settings']:
                self.assertEqual(setting['judged_at_10'], 1)

        cases = (
            ('expansion', .5, '特休沒休完，離職時可以換成錢嗎？', 'moj_N0030001_38', 1, 2),
            ('length', .5, '喝酒後開車被警察攔下來，拒絕酒測會怎樣？', 'moj_K0040012_35', 3, 1),
        )
        for experiment, value, query, target, before, after in cases:
            with self.subTest(experiment=experiment):
                path = '/research/bm25?' + urlencode({'corpus_id': self.service.corpus_id,
                                                     'experiment': experiment, 'value': value,
                                                     'query': query})
                status, body = self.request(path)
                self.assertEqual(status, 200)
                result = json.loads(body)
                doc = next(row for row in result['documents'] if row['doc_id'] == target)
                self.assertEqual((doc['reference']['rank'], doc['variant']['rank']), (before, after))
                if experiment == 'length':
                    self.assertEqual(result['added_terms'], [])
                    self.assertLess(doc['variant']['length_factor'], doc['reference']['length_factor'])
        invalid = '/research/bm25?' + urlencode({'corpus_id': self.service.corpus_id, 'experiment': 'length',
                                                'value': 'nan', 'query': '租屋'})
        self.assertEqual(self.request(invalid)[0], 400)

    def test_semantic_method_or_explicit_fallback(self):
        params = urlencode({'query': '屋頂漏水', 'domain': '租賃', 'top_k': 5,
                           'corpus_id': self.service.corpus_id, 'method': 'multilingual_e5_small'})
        status, body = self.request('/search?' + params)
        data = json.loads(body)
        if 'multilingual_e5_small' not in self.service.search_methods:
            self.assertEqual(status, 503)
            self.assertEqual(data['error']['code'], 'semantic_unavailable')
            return
        self.assertEqual(status, 200)
        self.assertEqual(len(data['results']), 5)
        self.assertTrue(all(row['domain'] == '租賃' for row in data['results']))
        self.assertEqual(data['expanded_terms'], [])

    def test_logging_disabled(self):
        req=urllib.request.Request(self.base+'/events',data=b'{}',headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(req) as r:self.assertFalse(json.load(r)['stored'])

if __name__=='__main__':unittest.main()
