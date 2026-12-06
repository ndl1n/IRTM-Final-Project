"""Reproduce the two BM25 sweeps on the existing development judgments."""
import argparse
import csv

from src.corpus.annotations import read_retrieval_pool
from src.evaluation.metrics import score_run, load_judgments
from src.evaluation.research import DATA, WORK, load_datasets, query_fingerprint, write_json
from src.retrieval.bm25 import tokenize
from src.retrieval.bm25_experiments import SETTINGS, rank_variant, reference_value
from src.services import LawExploreService


def load_development_judgments():
    queries, judgments = load_judgments(splits={'development', 'demo'}, pooled=True)
    for row in read_retrieval_pool(DATA / 'semantic_pool.csv'):
        if row['query_id'] in queries:
            judgments[row['query_id']][row['doc_id']] = int(row['label'])
    return queries, judgments


def evaluate_experiments(service, queries, judgments):
    affected = {
        qid for qid, row in queries.items()
        if set(tokenize(' '.join(service.expanded_retriever.expand(row['text']))))
        - set(tokenize(row['text']))
    }
    experiments, missing = {}, set()
    for experiment, values in SETTINGS.items():
        rows = []
        for value in values:
            ranking = {
                qid: [doc['doc_id'] for doc in rank_variant(service, row['text'], experiment, value)]
                for qid, row in queries.items()
            }
            for qid, ids in ranking.items():
                missing.update((qid, doc_id) for doc_id in set(ids) - judgments[qid].keys())
            report = score_run(ranking, judgments, queries)
            summary = {
                'value': value, 'metrics': report['metrics'],
                'judged_at_10': report['mean_judged_at_10'],
                'unjudged_count': sum(len(set(ids) - judgments[qid].keys()) for qid, ids in ranking.items()),
            }
            if experiment == 'expansion' and affected:
                selected = [row['nDCG@10'] for row in report['per_query'] if row['query_id'] in affected]
                summary['expanded_query_ndcg'] = sum(selected) / len(selected)
            rows.append(summary)
        experiments[experiment] = {
            'reference_value': reference_value(service.retriever, experiment), 'settings': rows,
        }
    return {
        'corpus_id': service.corpus_id, 'index_id': service.index_id,
        'benchmark_version': 'bm25_one_parameter_v1',
        'bm25_version': service.method_versions[service.retriever.backend],
        'expansion_version': service.method_versions[service.expanded_retriever.backend],
        'query_fingerprint': query_fingerprint({'development': (queries, judgments)}),
        'query_count': len(queries), 'expanded_query_count': len(affected), 'top_k': 10,
        'unjudged_union_count': len(missing), 'experiments': experiments,
    }, sorted(missing)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--export-unjudged', action='store_true')
    args = parser.parse_args()
    service = LawExploreService()
    load_datasets(service)  # Check the shared review records before publishing.
    queries, judgments = load_development_judgments()
    report, missing = evaluate_experiments(service, queries, judgments)
    output = DATA / 'bm25-experiments.json'
    if args.export_unjudged:
        WORK.mkdir(parents=True, exist_ok=True)
        with (WORK / 'bm25-unjudged.csv').open('w', encoding='utf-8-sig', newline='') as file:
            writer = csv.writer(file)
            writer.writerow(('query_id', 'query', 'doc_id', 'law_name', 'article_no', 'text'))
            for qid, doc_id in missing:
                doc = service.by_id[doc_id]
                writer.writerow((qid, queries[qid]['text'], doc_id, doc['law_name'], doc['article_no'], doc['text']))
    if missing:
        raise SystemExit(f'{len(missing)} unjudged pairs. Use --export-unjudged and complete judgments before publishing.')
    write_json(output, report)
    print(f'Wrote {output} with {report["query_count"]} queries and complete coverage.')


if __name__ == '__main__':
    main()
