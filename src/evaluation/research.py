"""Freeze four rankings, export missing judgments, and build the research-page data."""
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

TOP_K = 10
DATA = ROOT / 'data/research'
WORK = ROOT / 'results/research'
METHODS = {
    'character_bigram_bm25_baseline': '原始 BM25',
    'mapping_expansion_bm25': 'BM25＋口語擴充',
    'character_bigram_tfidf_cosine': 'TF-IDF',
    SemanticE5.backend: '語意檢索（E5）',
}
DOMAINS = dict(zip('ABCDE', ('租賃', '勞動', '消費', '個資', '交通')))


def load_datasets(service):
    queries, judgments = load_judgments(pooled=True)
    development = {qid: {**query, 'domain': DOMAINS[query['author']]}
                   for qid, query in sorted(queries.items())}
    holdout = read_json(DATA / 'holdout.json')
    if holdout['corpus_id'] != service.corpus_id:
        raise ValueError('held-out questions use another corpus')
    cases, judgments_holdout = {}, {}
    for row in holdout['cases']:
        qid = row['id']
        if qid in cases or qid in development:
            raise ValueError(f'duplicate held-out question: {qid}')
        if (row['domain'] not in DOMAINS.values() or not row['query'].strip()
                or set(row['relevance']) - service.by_id.keys()):
            raise ValueError(f'invalid held-out question or documents: {qid}')
        cases[qid] = {'text': row['query'], 'domain': row['domain'],
                      'author': 'H', 'split': 'holdout', 'source': row.get('source')}
        judgments_holdout[qid] = row['relevance']
    return {
        'development': (development, judgments),
        'holdout': (cases, judgments_holdout),
    }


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
                raise ValueError(f'incomplete four-method ranking: {qid}')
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
    fields = ['dataset', 'query_id', 'query', 'doc_id', 'law_name', 'article_no', 'domain', 'text']
    with (WORK / 'pool-to-review.csv').open('w', encoding='utf-8-sig', newline='') as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for name, (queries, judgments) in datasets.items():
            for qid, methods in rankings[name].items():
                pool = set().union(*methods.values())
                for doc_id in sorted(pool - judgments[qid].keys()):
                    doc = service.by_id[doc_id]
                    writer.writerow({
                        'dataset': name, 'query_id': qid, 'query': queries[qid]['text'],
                        **{key: doc[key] for key in ('doc_id', 'law_name', 'article_no', 'domain', 'text')},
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
    if not require_complete:
        return
    for qid, (name, judgments) in by_query.items():
        missing = set().union(*rankings[name][qid].values()) - judgments.keys()
        if missing:
            raise ValueError(f'unjudged candidates for {qid}: {sorted(missing)}')


def build_report(service, datasets, rankings):
    docs = {}
    groups = []
    labels = {'development': '開發與展示題', 'holdout': '保留題'}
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
            cases.append({'id': qid, 'query': query['text'], 'domain': query['domain'],
                          'source': query.get('source'), 'relevance': related,
                          'unjudged_document_ids': unjudged, 'methods': results})
            shown = set().union(related, *rankings[name][qid].values())
            for doc_id in shown:
                doc = service.by_id[doc_id]
                docs[doc_id] = {field: doc[field] for field in ('law_name', 'article_no', 'source_url')}
        groups.append({
            'id': name, 'label': labels[name], 'query_count': len(queries), 'methods': measures,
            'judged_candidates': judged_candidates, 'total_candidates': total_candidates,
            'cases': cases,
        })
    report = {
        'corpus_id': service.corpus_id, 'index_id': service.index_id, 'top_k': TOP_K,
        'document_count': len(service.documents), 'methods': METHODS, 'versions': service.method_versions,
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
    parser.add_argument('--allow-unjudged', action='store_true', help='Publish provisional scores and show actual judgment coverage')
    args = parser.parse_args()
    service = LawExploreService()
    datasets = load_datasets(service)
    if args.command == 'rank':
        snapshot = rank_questions(service, datasets)
        write_json(WORK / 'rankings.json', snapshot)
        export_missing(service, datasets, snapshot['rankings'])
        print(f'Wrote rankings and unjudged candidates to {WORK}')
        return
    rankings = load_rankings(service, datasets)
    apply_pool(datasets, rankings, read_retrieval_pool(DATA / 'semantic_pool.csv'),
               service.corpus_id, service.by_id, require_complete=not args.allow_unjudged)
    report = build_report(service, datasets, rankings)
    write_json(DATA / 'retrieval-report.json', report)
    for group in report['datasets']:
        print(group['label'], group['query_count'], group['judged_candidates'],
              {method: {metric: round(value, 4) for metric, value in data.items()}
               for method, data in group['methods'].items()})


if __name__ == '__main__':
    main()
