import csv
import json
import unittest
from pathlib import Path
from src.services import LawExploreService
from src.corpus.parser import article_key, read_verified_snapshot
import xml.etree.ElementTree as ET

class CivilTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = LawExploreService()

    def test_csv_and_lookup(self):
        seen = set()
        scopes = json.loads(Path('config/scope.json').read_text(encoding='utf-8'))
        groups = [scope for scope in scopes if scope.get('civil_extension')]
        self.assertCountEqual([group['role'] for group in groups], list('FGHIJK'))
        for group in groups:
            role = group['role']
            articles = []
            with open(f'data/civil/{role}.csv',encoding='utf-8-sig',newline='') as stream:
                for row in csv.DictReader(stream):
                    key = row['doc_id']
                    self.assertNotIn(key,seen)
                    seen.add(key)
                    doc = self.s.by_id[key]
                    self.assertEqual(row,{k:v or '' for k,v in doc.items()})
                    self.assertEqual(doc['domain'], group['domain'])
                    articles.append(doc['article_key'])
                    self.assertEqual(self.s.search('民法'+doc['article_no'])['results'][0]['doc_id'],key)
            self.assertCountEqual(articles, group['articles'])
        self.assertEqual(len(seen),1167)
        for key in ['166-1','1223','9999']:
            self.assertFalse(self.s.search('民法第'+key+'條')['results'])

    def test_raw_snapshot(self):
        path = Path('data/raw/official/laws-expanded.xml')
        if not path.exists():
            self.skipTest('full official snapshot not bundled')
        sources = json.loads(Path('data/seed/source_manifest.json').read_text(encoding='utf-8'))
        manifest = sources['civil_extension_source']
        root = ET.fromstring(read_verified_snapshot(path,manifest['sha256']))
        civil = next(l for l in root if l.findtext('法規名稱')=='民法')
        source = {article_key(a.findtext('條號')):a.findtext('條文內容') for a in civil.iter('條文')}
        for doc in self.s.documents:
            if doc['law_name']=='民法':
                self.assertEqual(doc['text'],source[doc['article_key']])


    def test_intent_pairs(self):
        for question, target in [
            ('車禍闖紅燈會罰多少','K0040012_53'), ('車禍修車費誰賠','B0000001_196'),
            ('網購七天退貨','J0170001_19'), ('私人賣家二手相機壞了能退貨嗎','B0000001_361'),
            ('房東漏水一直不修','B0000001_430'), ('裝潢師傅做壞能要求修補嗎','B0000001_493'),
            ('鄰居圍牆越界','B0000001_796'), ('離婚孩子生活費','B0000001_1116-2'),
            ('爸爸過世欠錢','B0000001_1148'),
        ]:
            results = self.s.search(question,3,expand=True)['results']
            self.assertIn('moj_'+target,[d['doc_id'] for d in results])
