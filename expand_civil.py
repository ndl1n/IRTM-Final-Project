"""Refresh the civil subset from the pinned official snapshot. Run manage.py build afterwards."""
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from src.corpus.parser import article_key, read_verified_snapshot

groups = [
    (153,344,'契約、欠款與損害賠償'),
    (345,420,'買賣、交換與贈與'),
    (464,756,'借貸、工作與服務契約'),
    (757,966,'房屋、土地與財產權'),
    (967,1137,'婚姻、親子與扶養'),
    (1138,1225,'遺產、繼承與遺囑'),
]

def read(path):
    return json.loads(Path(path).read_text('utf8'))

def save(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n','utf8')

if __name__ == '__main__':
    raw = read('data/raw/official/laws-expanded.manifest.json')
    root = ET.fromstring(read_verified_snapshot(Path('data/raw/official/laws-expanded.xml'),raw['sha256']))
    civil = next(l for l in root if l.findtext('法規名稱')=='民法')
    mp = 'data/seed/source_manifest.json'
    manifest = read(mp)
    path = Path('data/seed/official_sample.xml')
    seed = ET.fromstring(read_verified_snapshot(path,manifest['subset_sha256']))
    law = next(l for l in seed if l.findtext('法規名稱')=='民法')
    assert law.findtext('最新異動日期') == civil.findtext('最新異動日期')
    body = law.find('法規內容')
    scopes = [s for s in read('config/scope.json') if not s.get('civil_extension')]
    rental = next(s for s in scopes if s['law_name']=='民法')
    for a in list(body):
        if article_key(a.findtext('條號')) not in rental['articles']:
            body.remove(a)
    for role,(lo,hi,domain) in zip('FGHIJK',groups):
        keys=[]
        for a in civil.iter('條文'):
            k=article_key(a.findtext('條號'))
            if not lo<=int(k.split('-')[0])<=hi or k in ('166-1','1223') or a.findtext('條文內容').strip()=='（刪除）':
                continue
            keys.append(k)
            a.set('SourceUrl','https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=B0000001&flno='+k)
            body.append(a)
        scopes.append(dict(role=role,domain=domain,law_name='民法',law_id='B0000001',articles=keys,civil_extension=True,scope=f'{lo}～{hi}（含增訂，排除刪除及待施行版本）'))
    save('config/scope.json',scopes)
    path.write_bytes(ET.tostring(seed,encoding='utf-8',xml_declaration=True))
    manifest.update(subset_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),civil_extension_source=raw)
    save(mp,manifest)
