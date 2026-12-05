"""Shared checker for one CSV per role. Checks structure, never legal correctness."""
import csv
from pathlib import Path

FIELDS=['kind','id','corpus_id','doc_id','query_id','text','target','label','evidence','source_url','author']
KINDS={'audit','phrase','mapping','query','qrel'}
RETRIEVAL_POOL = 'retrieval_pool.csv'
POOL_FIELDS = ['corpus_id', 'query_id', 'doc_id', 'label', 'evidence']


def read_retrieval_pool(path):
    rows = []
    seen = set()
    with Path(path).open(encoding='utf-8-sig', newline='') as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != POOL_FIELDS:
            raise ValueError(f'{path}: invalid retrieval pool header')
        for row in reader:
            location = f'{path}:{reader.line_num}'
            if None in row or any(not row[key] or not row[key].strip() for key in POOL_FIELDS):
                raise ValueError(f'{location}: incomplete retrieval pool row')
            pair = row['query_id'], row['doc_id']
            if pair in seen or row['label'] not in ('0', '1', '2'):
                raise ValueError(f'{location}: duplicate pair or invalid relevance label')
            seen.add(pair)
            rows.append(row)
    return rows

def read_work(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if reader.fieldnames!=FIELDS:
            raise ValueError(f'{path}: header must match the shared {len(FIELDS)} columns')
        rows = []
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f'{path}:{reader.line_num}: expected {len(FIELDS)} columns')
            if not any(row.values()):
                continue
            # Git on Windows can change line endings inside quoted CSV fields.
            row['text'] = row['text'].replace('\r\n', '\n')
            rows.append(row)
        return rows

def validate_annotations(directory, documents, corpus_id):
    docs={d['doc_id']:d for d in documents};rows=[];queries={};ids=set();pairs=set();errors=[]
    for role in 'ABCDE':
        path=Path(directory)/(role+'.csv')
        if not path.exists():continue
        for line,r in enumerate(read_work(path),2):
            where='%s:%s'%(path.name,line)
            def fail(message):errors.append(where+': '+message)
            rows.append(r)
            if r['kind'] not in KINDS:fail('unknown kind')
            if not r['id'].startswith(role+'_') or r['id'] in ids:fail('invalid/duplicate record id')
            ids.add(r['id'])
            if r['corpus_id']!=corpus_id:fail('wrong corpus_id')
            if not r['author']:fail('author required')
            if r['kind']!='query' and r['doc_id'] not in docs:fail('unknown doc_id')
            if r['kind'] in ('audit','phrase','mapping','qrel') and not r['evidence'].strip():fail('evidence required')
            if r['kind']=='audit' and r['text']!=docs.get(r['doc_id'],{}).get('text'):fail('audit text differs from corpus')
            if r['kind']=='phrase':
                if not r['text'] or r['text'] not in docs.get(r['doc_id'],{}).get('text',''):fail('phrase not in cited text')
                if r['label'] not in ('valid','incomplete','generic','uncertain'):fail('invalid phrase label')
            if r['kind']=='mapping':
                if r['label'] not in ('synonym','near_synonym','contextual'):fail('invalid relation type')
                if not r['text'] or not r['target'] or r['target'] not in docs.get(r['doc_id'],{}).get('text',''):fail('mapping requires colloquial text and a literal target in source')
            if r['kind']=='query':
                queries[r['id']]=r
                if not r['text'].strip():fail('empty query')
                if r['label'] not in ('development','demo','user_study'):fail('invalid query split')
    for r in rows:
        if r['kind']=='qrel':
            label=r['id'];pair=(r['query_id'],r['doc_id'])
            if r['query_id'] not in queries:errors.append(label+': unknown query_id')
            if pair in pairs:errors.append(label+': duplicate judgment')
            pairs.add(pair)
            if r['label'] not in ('0','1','2'):errors.append(label+': relevance must be 0/1/2')
    stats = {'rows_checked': len(rows), 'queries': len(queries), 'judgments': len(pairs)}
    pool_path = Path(directory) / RETRIEVAL_POOL
    if pool_path.is_file():
        pool = read_retrieval_pool(pool_path)
        for row in pool:
            pair = row['query_id'], row['doc_id']
            if (row['corpus_id'] != corpus_id or row['query_id'] not in queries
                    or row['doc_id'] not in docs or pair in pairs):
                errors.append(f'{pool_path.name}: invalid or previously judged pair {pair}')
        stats['additional_pool_judgments'] = len(pool)
    if errors:raise ValueError('\n'.join(errors))
    return stats
