"""E: evaluate on the frozen new questions N01–N22 — does the PAT-tree auto-mapping table help?

Methods: BM25, BM25 + existing mappings, BM25 + existing + auto mappings (data/research/auto-mappings.csv),
and E5 / RRF when the local semantic model is installed. Relevance = the question writer's answers plus
pool judgments (data/research/new-questions-pool.csv) for every top-10 document no one has judged yet.
Run from the project root:
    python -X utf8 -m src.evaluation.new_test            # scores + list of documents still to judge
Outputs: results/research/new-test/{report.md, per_query.csv, summary.json, pool-todo.csv}
"""
import csv
import json
import random
from pathlib import Path

from src.evaluation.metrics import METRICS, evaluate, paired_tests

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = ROOT/'data/research/new-questions.json'
POOL = ROOT/'data/research/new-questions-pool.csv'
OUT = ROOT/'results/research/new-test'
TOP_K = 10
BASE, EXPANDED, AUTO = 'BM25', 'BM25+小抄', 'BM25+小抄+自動小抄'


def read_pool(path=POOL):
    if not Path(path).exists():
        return {}
    pool = {}
    with Path(path).open(encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            if r['grade'].strip() == '':
                continue
            pool.setdefault(r['query_id'], {})[r['doc_id']] = int(r['grade'])
    return pool


def qrels_for(questions, pool):
    """Writer's answers win over pool judgments for the same document."""
    qrels = {}
    for q in questions:
        merged = dict(pool.get(q['id'], {}))
        merged.update(q['relevance'])
        qrels[q['id']] = merged
    return qrels


def build_methods(service, auto_mappings):
    from src.retrieval.bm25 import MappingExpansionBM25
    merged = {k: list(v) for k, v in service.expanded_retriever.mappings.items()}
    for colloquial, terms in auto_mappings.items():
        merged.setdefault(colloquial, [])
        merged[colloquial] += [t for t in terms if t not in merged[colloquial]]
    auto = MappingExpansionBM25(service.documents, merged, baseline=service.retriever,
                                contextual_expansions=service.expanded_retriever.contextual_expansions)
    methods = {BASE: service.retriever, EXPANDED: service.expanded_retriever, AUTO: auto}
    if getattr(service, 'semantic', None) is not None:
        methods['E5'] = service.semantic
    return methods, auto


def rank(methods, questions):
    runs = {name: {} for name in methods}
    for q in questions:
        for name, retriever in methods.items():
            runs[name][q['id']] = [r['doc_id'] for r in retriever.search(q['query'], TOP_K)]
    if 'E5' in runs:  # reciprocal rank fusion of expanded BM25 and E5, as in src/retrieval/rrf.py
        runs['RRF'] = {}
        for qid in runs[EXPANDED]:
            scores = {}
            for name in (EXPANDED, 'E5'):
                for i, d in enumerate(runs[name][qid], 1):
                    scores[d] = scores.get(d, 0) + 1 / (60 + i)
            runs['RRF'][qid] = [d for d, _ in sorted(scores.items(), key=lambda kv: -kv[1])[:TOP_K]]
    return runs


def pool_todo(runs, qrels, questions, by_id, seed=13):
    """Unjudged top-10 documents, shuffled per question and without method names (blind judging)."""
    rng, rows = random.Random(seed), []
    for q in questions:
        docs = sorted({d for run in runs.values() for d in run[q['id']]} - set(qrels[q['id']]))
        rng.shuffle(docs)
        for d in docs:
            doc = by_id[d]
            rows.append({'query_id': q['id'], 'query': q['query'], 'doc_id': d, 'law_name': doc['law_name'],
                         'article_no': doc['article_no'], 'text': doc['text'].replace('\n', ' '),
                         'grade': '', 'note': ''})
    return rows


def score(runs, qrels, questions, triggered):
    per_method = {name: {d['query_id']: d for d in evaluate(run, qrels)['per_query']} for name, run in runs.items()}
    ids = [q['id'] for q in questions]
    summary = {}
    for name, rows in per_method.items():
        summary[name] = {m: sum(rows[i][m] for i in ids) / len(ids) for m in METRICS}
        summary[name]['DirectHit@5'] = sum(any(qrels[i].get(d, 0) == 2 for d in runs[name][i][:5]) for i in ids) / len(ids)
    groups = {'有觸發自動小抄': [i for i in ids if triggered[i]], '沒觸發': [i for i in ids if not triggered[i]]}
    by_group = {g: {name: (sum(per_method[name][i]['nDCG@10'] for i in qs) / len(qs) if qs else None)
                    for name in runs} for g, qs in groups.items()}
    tests = {m: paired_tests([per_method[EXPANDED][i][m] for i in ids], [per_method[AUTO][i][m] for i in ids])
             for m in METRICS}
    return per_method, summary, by_group, groups, tests


def render(questions, runs, qrels, per_method, summary, by_group, groups, tests, added, todo, by_id):
    names = list(runs)
    fmt = lambda x: '—' if x is None else '%.3f' % x
    judged = sum(1 for q in questions for name in names for d in runs[name][q['id']] if d in qrels[q['id']])
    total = sum(len(runs[name][q['id']]) for q in questions for name in names)
    lines = ['# 新考卷 N01–N22 評估', '',
             '題數 %d；前 %d 名已判分比例 %.0f%%%s。' % (len(questions), TOP_K, 100 * judged / total,
                                                  '' if not todo else '（還有 %d 筆待判，分數是下限）' % len(todo)),
             '', '| 方法 | MRR@10 | Recall@5 | nDCG@10 | 前 5 名有直接答案 |', '|---|---:|---:|---:|---:|']
    for n in names:
        s = summary[n]
        lines.append('| %s | %s | %s | %s | %.0f%% |' % (n, fmt(s['MRR@10']), fmt(s['Recall@5']), fmt(s['nDCG@10']), 100 * s['DirectHit@5']))
    lines += ['', '## 自動小抄的效果（BM25+小抄 → BM25+小抄+自動小抄）', '',
              '| 指標 | 變化 | 95% CI | p 值 | 進步/退步/持平 |', '|---|---:|---|---:|---|']
    for m in METRICS:
        t = tests[m]
        lines.append('| %s | %+.3f | [%+.3f, %+.3f] | %.3f | %d / %d / %d |' % (m, t['mean_diff'], t['ci95'][0], t['ci95'][1], t['p_value'], t['wins'], t['losses'], t['ties']))
    lines += ['', '| 題組 | 題數 | ' + ' | '.join(names) + ' |', '|---|---:|' + '---:|' * len(names)]
    for g, qs in groups.items():
        lines.append('| %s | %d | %s |' % (g, len(qs), ' | '.join(fmt(by_group[g][n]) for n in names)))
    lines += ['', '## 逐題', '', '| 題號 | 問題 | 自動小抄補上的詞 | 第一筆 2 分條文名次（' + ' / '.join(names) + '） |', '|---|---|---|---|']
    for q in questions:
        ranks = []
        for n in names:
            r = next((i for i, d in enumerate(runs[n][q['id']], 1) if qrels[q['id']].get(d, 0) == 2), None)
            ranks.append(str(r) if r else '—')
        lines.append('| %s | %s | %s | %s |' % (q['id'], q['query'], '、'.join(added[q['id']]) or '—', ' / '.join(ranks)))
    return '\n'.join(lines) + '\n'


def write_csv(path, rows):
    if rows:
        with Path(path).open('w', encoding='utf-8-sig', newline='') as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)


def main():
    from src.evaluation.auto_mappings import load_auto_mappings
    from src.services import LawExploreService
    data = json.loads(QUESTIONS.read_text(encoding='utf-8'))
    questions = data['queries']
    service = LawExploreService()
    methods, auto = build_methods(service, load_auto_mappings())
    runs = rank(methods, questions)
    qrels = qrels_for(questions, read_pool())
    # words the auto table adds on top of the existing expansion
    added = {q['id']: [t for t in auto.expand(q['query']) if t not in service.expanded_retriever.expand(q['query'])]
             for q in questions}
    triggered = {qid: bool(v) for qid, v in added.items()}
    per_method, summary, by_group, groups, tests = score(runs, qrels, questions, triggered)
    todo = pool_todo(runs, qrels, questions, service.by_id)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT/'report.md').write_text(render(questions, runs, qrels, per_method, summary, by_group, groups, tests,
                                        added, todo, service.by_id), encoding='utf-8')
    write_csv(OUT/'pool-todo.csv', todo)
    rows = [{'query_id': q['id'], 'auto_added': '、'.join(added[q['id']]),
             **{'%s_%s' % (n, m): round(per_method[n][q['id']][m], 4) for n in runs for m in METRICS}} for q in questions]
    write_csv(OUT/'per_query.csv', rows)
    (OUT/'summary.json').write_text(json.dumps({'methods': summary, 'by_group': by_group, 'tests': tests,
                                                'pool_todo': len(todo), 'runs': runs}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'pool_todo': len(todo), 'triggered': sum(triggered.values()),
                      'nDCG@10': {n: round(s['nDCG@10'], 3) for n, s in summary.items()}}, ensure_ascii=False))


if __name__ == '__main__':
    main()
