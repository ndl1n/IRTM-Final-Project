"""Freeze method rankings, export missing judgments, and build the research-page data."""
import argparse
import csv
import hashlib
import json
import tempfile
from pathlib import Path

from src.corpus.annotations import read_retrieval_pool
from src.evaluation.metrics import METRICS, load_judgments, score_run
from src.retrieval.semantic import MODEL_REPO, MODEL_REVISION, SemanticE5
from src.services import ROOT, LawExploreService
from src.retrieval.rrf import ReciprocalRankFusion

TOP_K = 10
DATA = ROOT / 'data/research'
WORK = ROOT / 'results/research'
METHODS = {
    'character_bigram_bm25_baseline': '原始 BM25',
    'mapping_expansion_bm25': 'BM25＋口語擴充',
    'character_bigram_tfidf_cosine': 'TF-IDF',
    SemanticE5.backend: '語意檢索（E5）',
    ReciprocalRankFusion.backend: '排名融合（RRF）',
}
DOMAINS = dict(zip('ABCDE', ('租賃', '勞動', '消費', '個資', '交通')))


def load_datasets(service):
    queries, judgments = load_judgments(pooled=True)
    development = {qid: {**query, 'domain': DOMAINS[query['author']]}
                   for qid, query in sorted(queries.items())}
    datasets = {'development': (development, judgments)}
    seen = set(development)
    for split, filename in [('holdout', 'holdout.json'), ('civil', 'civil-questions.json')]:
        source = read_json(DATA / filename)
        if source['corpus_id'] != service.corpus_id:
            raise ValueError(f'{filename} uses another corpus')
        cases, relevance = {}, {}
        for row in source['cases']:
            qid = row['id']
            if qid in seen:
                raise ValueError(f'duplicate research question: {qid}')
            if (row['domain'] not in service.domain_counts or not row['query'].strip()
                    or set(row['relevance']) - service.by_id.keys()
                    or not any(grade > 0 for grade in row['relevance'].values())):
                raise ValueError(f'invalid research question or documents: {qid}')
            seen.add(qid)
            cases[qid] = {'text': row['query'], 'domain': row['domain'], 'author': qid.split('_')[0],
                          'split': split, 'source': row.get('source') or source.get('source'),
                          'evidence': row.get('evidence')}
            relevance[qid] = row['relevance'].copy()
        datasets[split] = cases, relevance
    validate_demo_review(service, datasets)
    return datasets


def validate_demo_review(service, datasets):
    """Bind the reviewed batch to the exact questions, source texts and scores."""
    queries = {key: row['text'] for cases, _ in datasets.values() for key, row in cases.items()}
    pool = {(x['query_id'], x['doc_id']): x for x in read_retrieval_pool(DATA / 'semantic_pool.csv')
            if x['evidence'].startswith('複核｜')}
    if len(pool) != 1388:
        raise ValueError('Incomplete demo review batch')
    with (DATA / 'demo-review.csv').open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            pair = row['query_id'], row['doc_id']
            item = pool.pop(pair, None)
            doc = service.by_id[row['doc_id']]
            evidence = '複核｜' + row['reason'] + '。原文摘錄「' + row['excerpt'] + '」'
            if (not item or item['label'] != row['label'] or item['evidence'] != evidence
                    or queries[pair[0]] != row['query'] or not row['reason'] or not row['excerpt']
                    or row['excerpt'] not in doc['text'] or doc['text_sha256'] != row['text_sha256']):
                raise ValueError(f'Demo judgment mismatch: {pair}')
    if pool:
        raise ValueError('Missing demo review records')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staging = Path(temp.name)
    try:
        staging.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def query_fingerprint(datasets):
    inputs = {name: {qid: row['text'] for qid, row in queries.items()}
              for name, (queries, _) in datasets.items()}
    return hashlib.sha256(json.dumps(inputs, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def rank_questions(service, datasets):
    if SemanticE5.backend not in service.search_methods:
        raise SystemExit('Build the local semantic index with manage.py semantic before ranking.')
    rankings = {}
    for name, (queries, _) in datasets.items():
        rankings[name] = {}
        for qid, query in queries.items():
            result = service.compare_search(query['text'], TOP_K)
            methods = {row['method']: [doc['doc_id'] for doc in row['results']]
                       for row in result['methods']}
            if set(methods) != METHODS.keys():
                raise ValueError(f'incomplete method ranking: {qid}')
            rankings[name][qid] = methods
    return {'corpus_id': service.corpus_id, 'index_id': service.index_id, 'top_k': TOP_K,
            'versions': service.method_versions, 'query_fingerprint': query_fingerprint(datasets),
            'rankings': rankings}


def load_rankings(service, datasets):
    snapshot = read_json(WORK / 'rankings.json')
    if (snapshot['corpus_id'] != service.corpus_id or snapshot['index_id'] != service.index_id
            or snapshot['top_k'] != TOP_K or snapshot['versions'] != service.method_versions
            or snapshot['query_fingerprint'] != query_fingerprint(datasets)):
        raise ValueError('rankings use another corpus, depth, query set or method version')
    rankings = snapshot['rankings']
    if set(rankings) != set(datasets):
        raise ValueError('rankings do not match research datasets')
    for name, (queries, _) in datasets.items():
        if set(rankings[name]) != set(queries):
            raise ValueError(f'rankings do not cover dataset {name}')
        for qid, methods in rankings[name].items():
            if set(methods) != METHODS.keys():
                raise ValueError(f'rankings do not contain all methods: {qid}')
            for ids in methods.values():
                if len(ids) > TOP_K or len(ids) != len(set(ids)) or set(ids) - service.by_id.keys():
                    raise ValueError(f'invalid ranked document IDs: {qid}')
    return rankings


def export_missing(service, datasets, rankings):
    fields = ['corpus_id', 'dataset', 'query_id', 'query', 'question_domain', 'doc_id',
              'law_name', 'article_no', 'domain', 'best_rank', 'text', 'source_url',
              'label', 'evidence']
    with (DATA / 'v6-review.csv').open('w', encoding='utf-8-sig', newline='') as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for name, (queries, judgments) in datasets.items():
            for qid, methods in rankings[name].items():
                best_ranks = {}
                for ranked in methods.values():
                    for rank, doc_id in enumerate(ranked, 1):
                        best_ranks[doc_id] = min(rank, best_ranks.get(doc_id, rank))
                missing = best_ranks.keys() - judgments[qid].keys()
                for doc_id in sorted(missing, key=lambda key: (best_ranks[key], key)):
                    doc = service.by_id[doc_id]
                    writer.writerow({
                        'corpus_id': service.corpus_id, 'dataset': name,
                        'query_id': qid, 'query': queries[qid]['text'],
                        'question_domain': queries[qid]['domain'],
                        'best_rank': best_ranks[doc_id],
                        **{key: doc[key] for key in ('doc_id', 'law_name', 'article_no',
                                                    'domain', 'text', 'source_url')},
                    })


def apply_pool(datasets, rankings, rows, corpus_id, by_id, *, require_complete=True):
    by_query = {qid: (name, judgments[qid])
                for name, (queries, judgments) in datasets.items() for qid in queries}
    for row in rows:
        qid, doc_id = row['query_id'], row['doc_id']
        if row['corpus_id'] != corpus_id or qid not in by_query or doc_id not in by_id:
            raise ValueError(f'unknown supplemental judgment: {qid}, {doc_id}')
        name, judgments = by_query[qid]
        if doc_id in judgments:
            raise ValueError(f'overlapping supplemental judgment: {qid}, {doc_id}')
        judgments[doc_id] = int(row['label'])
        if row.get('evidence'):
            datasets[name][0][qid].setdefault('judgment_notes', {})[doc_id] = row['evidence']
    if not require_complete:
        return
    for qid, (name, judgments) in by_query.items():
        missing = set().union(*rankings[name][qid].values()) - judgments.keys()
        if missing:
            raise ValueError(f'unjudged candidates for {qid}: {sorted(missing)}')


def build_report(service, datasets, rankings):
    docs = {}
    groups = []
    labels = {'development': '原五類開發與展示題', 'holdout': '原五類保留題', 'civil': '新增民法情境題'}
    for name, (queries, judgments) in datasets.items():
        measures = {}
        per_method = {}
        for method in METHODS:
            ranked = {qid: methods[method] for qid, methods in rankings[name].items()}
            scored = score_run(ranked, judgments, queries)
            measures[method] = {**scored['metrics'], 'judged_at_10': scored['mean_judged_at_10']}
            per_method[method] = {row['query_id']: {metric: row[metric] for metric in METRICS}
                                  for row in scored['per_query']}
        cases = []
        judged_candidates = total_candidates = 0
        for qid, query in queries.items():
            related = {doc_id: grade for doc_id, grade in judgments[qid].items() if grade > 0}
            candidates = set().union(*rankings[name][qid].values())
            unjudged = sorted(candidates - judgments[qid].keys())
            judged_candidates += len(candidates) - len(unjudged)
            total_candidates += len(candidates)
            results = {method: {'document_ids': rankings[name][qid][method],
                                'metrics': per_method[method][qid]}
                       for method in METHODS}
            for result in results.values():
                result['metrics']['DirectHit@5'] = int(any(
                    related.get(doc_id) == 2 for doc_id in result['document_ids'][:5]))
                result['judged_count'] = len(set(result['document_ids']) & judgments[qid].keys())
            cases.append({'id': qid, 'query': query['text'], 'domain': query['domain'],
                          'source': query.get('source'), 'evidence': query.get('evidence'),
                          'relevance': related,
                          'judgment_notes': {key: note for key, note in query.get('judgment_notes', {}).items()
                                             if key in candidates},
                          'unjudged_document_ids': unjudged, 'methods': results})
            shown = set().union(related, *rankings[name][qid].values())
            for doc_id in shown:
                doc = service.by_id[doc_id]
                docs[doc_id] = {field: doc[field] for field in ('law_name', 'article_no', 'source_url', 'domain')}
        for method in METHODS:
            measures[method]['DirectHit@5'] = sum(
                case['methods'][method]['metrics']['DirectHit@5'] for case in cases) / len(cases)
        groups.append({
            'id': name, 'label': labels[name], 'query_count': len(queries), 'methods': measures,
            'judged_candidates': judged_candidates, 'total_candidates': total_candidates,
            'cases': cases,
        })
    report = {
        'corpus_id': service.corpus_id, 'index_id': service.index_id, 'top_k': TOP_K,
        'document_count': len(service.documents), 'domain_counts': service.domain_counts,
        'methods': METHODS, 'versions': service.method_versions,
        'query_fingerprint': query_fingerprint(datasets),
        'model': {'repository': MODEL_REPO, 'revision': MODEL_REVISION}, 'datasets': groups,
        'documents': dict(sorted(docs.items())),
    }
    benchmark_path = WORK / 'phrase-benchmark/benchmark.json'
    if benchmark_path.is_file():
        benchmark = read_json(benchmark_path)
        if (benchmark['corpus_id'] != service.corpus_id
                or benchmark['corpus']['documents'] != len(service.documents)
                or not all(row['same_result'] for row in benchmark['queries'])):
            raise ValueError('phrase benchmark is incompatible with this corpus')
        report['phrase_benchmark'] = {key: benchmark[key] for key in
                                      ('environment', 'parameters', 'corpus', 'build', 'summary')}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('rank', 'report'))
    parser.add_argument('--allow-unjudged', action='store_true', help='Export missing judgments without publishing incomplete scores')
    args = parser.parse_args()
    service = LawExploreService()
    datasets = load_datasets(service)
    if args.command == 'rank':
        snapshot = rank_questions(service, datasets)
        write_json(WORK / 'rankings.json', snapshot)
        print(f'Wrote rankings to {WORK}')
        return
    rankings = load_rankings(service, datasets)
    apply_pool(datasets, rankings, read_retrieval_pool(DATA / 'semantic_pool.csv'),
               service.corpus_id, service.by_id, require_complete=not args.allow_unjudged)
    report = build_report(service, datasets, rankings)
    review_path = DATA / 'v6-review.csv'
    if review_path.exists():
        with review_path.open(encoding='utf-8-sig', newline='') as stream:
            if any(row.get('label') or row.get('evidence') for row in csv.DictReader(stream)):
                raise SystemExit('v6-review.csv 有判分或備註。請先另存副本，將確認的判分加入 '
                                 'semantic_pool.csv，再移開原工作表後重跑。')
    if any(g['judged_candidates'] != g['total_candidates'] for g in report['datasets']):
        export_missing(service, datasets, rankings)
        raise SystemExit('Missing judgments exported to v6-review.csv. Demo report was not replaced.')
    write_json(DATA / 'retrieval-report.json', report)
    for group in report['datasets']:
        print(group['label'], group['query_count'], group['judged_candidates'],
              {method: {metric: round(value, 4) for metric, value in data.items()}
               for method, data in group['methods'].items()})


if __name__ == '__main__':
    main()
