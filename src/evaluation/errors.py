"""E: error analysis — which questions fail, why, and score differences on queries matching each colloquial mapping.

Reads the frozen research report (data/research/retrieval-report.json) and the manual labels in
data/research/error-analysis.csv. Run from the project root:
    python -X utf8 -m src.evaluation.errors
Outputs go to results/research/error-analysis/: failures.csv, mapping-impact.csv, summary.json, report.md.
Exits non-zero when the labelled questions no longer match the failing questions, so a changed ranking
cannot silently reuse stale labels.
"""
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT/'data/research/retrieval-report.json'
LABELS = ROOT/'data/research/error-analysis.csv'
BM25, EXPANDED, E5, RRF = ('character_bigram_bm25_baseline', 'mapping_expansion_bm25',
                          'multilingual_e5_small', 'rrf_bm25_e5')
SHORT = {BM25: 'BM25', EXPANDED: 'BM25+小抄', E5: 'E5', RRF: 'RRF'}
CATEGORIES = ('用詞落差', '跑到別的法律', '相似條文太多', '合併後變差', '需要推理', '標註問題')


def cases(report):
    for dataset in report['datasets']:
        for case in dataset['cases']:
            yield dataset['id'], case


def is_failure(case):
    """Fails when the main method (BM25 + mappings) or the fused method has no direct answer in its top 5."""
    return any(case['methods'][m]['metrics']['DirectHit@5'] == 0 for m in (EXPANDED, RRF))


def signals(dataset_id, case, by_id, tokenize, expander):
    """Objective numbers that support (not replace) the manual label."""
    targets = [d for d, g in case['relevance'].items() if g == 2]
    bigrams = sorted({t for t in tokenize(case['query']) if len(t) == 2})
    ranks = {
        method: next((rank for rank, doc in enumerate(case['methods'][method]['document_ids'], 1)
                      if doc in targets), None)
        for method in SHORT
    }
    shared = [term for term in bigrams if any(term in by_id[doc]['text'] for doc in targets)]
    top5 = case['methods'][EXPANDED]['document_ids'][:5]
    return {
        'dataset': dataset_id, 'query_id': case['id'], 'domain': case['domain'], 'query': case['query'],
        'targets': '、'.join(targets),
        **{'rank_' + SHORT[m]: ranks[m] for m in SHORT},
        'shared_bigrams': len(shared), 'query_bigrams': len(bigrams), 'shared_terms': '、'.join(shared),
        'other_domain_in_top5': sum(by_id[d]['domain'] != case['domain'] for d in top5),
        'expanded_terms': '、'.join(expander.expand(case['query'])),
        **{'nDCG_' + SHORT[m]: round(case['methods'][m]['metrics']['nDCG@10'], 3) for m in SHORT},
    }


def triggered(expander, query):
    keys = [k for k in expander.mappings if k in query]
    for rule in expander.contextual_expansions:
        if any(t in query for t in rule['trigger_terms']) and any(t in query for t in rule['context_terms']):
            keys.append('規則:' + '/'.join(rule['context_terms'][:3]))
    return keys


def mapping_impact(report, expander):
    """Per mapping: on the questions it fires, how much nDCG@10 changes from BM25 to BM25 + mappings."""
    rows, coverage = defaultdict(list), {}
    for dataset_id, case in cases(report):
        delta = case['methods'][EXPANDED]['metrics']['nDCG@10'] - case['methods'][BM25]['metrics']['nDCG@10']
        keys = triggered(expander, case['query'])
        cov = coverage.setdefault(dataset_id, {'questions': 0, 'triggered': 0, 'delta_triggered': 0.0})
        cov['questions'] += 1
        if expander.expand(case['query']):  # count only questions where new words were actually added
            cov['triggered'] += 1
            cov['delta_triggered'] += delta
        for key in keys:
            rows[key].append((case['id'], delta))
    for cov in coverage.values():
        cov['delta_triggered'] = round(cov['delta_triggered'] / cov['triggered'], 3) if cov['triggered'] else 0.0
    impact = [{'mapping': k, 'targets': '、'.join(expander.mappings.get(k, [])), 'questions': len(v),
               'queries_improved': sum(d > 1e-9 for _, d in v), 'queries_declined': sum(d < -1e-9 for _, d in v),
               'sum_query_delta': round(sum(d for _, d in v), 3), 'query_ids': '、'.join(q for q, _ in v)}
              for k, v in rows.items()]
    impact.sort(key=lambda r: (r['sum_query_delta'], r['mapping']))
    return impact, coverage


def read_labels(path=LABELS):
    with Path(path).open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    bad = [r['query_id'] for r in rows if r['category'] not in CATEGORIES]
    if bad:
        raise ValueError('unknown category for ' + ', '.join(bad))
    return {r['query_id']: r for r in rows}


def analyse(report, labels, by_id, tokenize, expander):
    failures = [signals(d, c, by_id, tokenize, expander) for d, c in cases(report) if is_failure(c)]
    failing_ids = {f['query_id'] for f in failures}
    problems = {'unlabelled': sorted(failing_ids - set(labels)), 'stale_labels': sorted(set(labels) - failing_ids)}
    for f in failures:
        label = labels.get(f['query_id'], {})
        f.update(category=label.get('category', ''), user_words=label.get('user_words', ''),
                 law_words=label.get('law_words', ''), explanation=label.get('explanation', ''))
    impact, coverage = mapping_impact(report, expander)
    counts = Counter(f['category'] for f in failures)
    rescued_by_e5 = [f['query_id'] for f in failures
                     if f['rank_E5'] and f['rank_E5'] <= 5 and not (f['rank_BM25+小抄'] and f['rank_BM25+小抄'] <= 5)]
    summary = {'questions': sum(1 for _ in cases(report)), 'failures': len(failures),
               'by_category': {c: counts.get(c, 0) for c in CATEGORIES}, 'by_dataset': dict(Counter(f['dataset'] for f in failures)),
               'zero_shared_bigrams': sum(f['shared_bigrams'] == 0 for f in failures if f['targets']),
               'rescued_by_e5': rescued_by_e5, 'mapping_coverage': coverage, 'problems': problems}
    return failures, impact, summary


def render(failures, impact, summary):
    s = summary
    lines = ['# 錯誤分析（自動產生）', '',
             '失敗題：BM25＋小抄或 RRF 的前 5 名沒有直接相關（2 分）條文。共 %d / %d 題。' % (s['failures'], s['questions']), '',
             '| 失敗原因 | 題數 |', '|---|---:|']
    lines += ['| %s | %d |' % (c, n) for c, n in s['by_category'].items()]
    lines += ['', '有正確條文的失敗題中，%d 題與正確條文沒有任何共用的兩字詞。' % s['zero_shared_bigrams'],
              'E5 救回（BM25＋小抄前 5 名沒有、E5 前 5 名有）：%s。' % ('、'.join(s['rescued_by_e5']) or '無'), '',
              '## 小抄觸發率', '', '| 題組 | 題數 | 有觸發小抄 | 觸發時 nDCG 平均變化 |', '|---|---:|---:|---:|']
    for d, c in s['mapping_coverage'].items():
        lines.append('| %s | %d | %d（%.0f%%） | %+.3f |' % (d, c['questions'], c['triggered'], 100 * c['triggered'] / c['questions'], c['delta_triggered']))
    lines += ['', '## 逐題', '', '| 題號 | 原因 | 問題 | 民眾說法 → 法條寫法 | 名次 BM25＋小抄 / E5 / RRF |', '|---|---|---|---|---|']
    fmt = lambda x: '—' if x is None else str(x)
    for f in sorted(failures, key=lambda f: (CATEGORIES.index(f['category']) if f['category'] in CATEGORIES else 99, f['query_id'])):
        lines.append('| %s | %s | %s | %s → %s | %s / %s / %s |' % (
            f['query_id'], f['category'], f['query'], f['user_words'], f['law_words'],
            fmt(f['rank_BM25+小抄']), fmt(f['rank_E5']), fmt(f['rank_RRF'])))
    lines += ['', '## 觸發時曾出現整題分數下降的規則', '', '同題可觸發多條規則。每列統計整題分差，跨列加總會重複計算。', '', '| 小抄 | 補上的詞 | 觸發題數 | 進步 / 退步 | nDCG 變化合計 |', '|---|---|---:|---|---:|']
    for r in impact:
        if r['queries_declined']:
            lines.append('| %s | %s | %d | %d / %d | %+.2f |' % (r['mapping'], r['targets'] or '（規則）', r['questions'], r['queries_improved'], r['queries_declined'], r['sum_query_delta']))
    return '\n'.join(lines) + '\n'


def write_csv(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    import argparse
    from src.retrieval.bm25 import tokenize
    from src.services import LawExploreService
    parser = argparse.ArgumentParser(prog='python -m src.evaluation.errors')
    parser.add_argument('--out', default=str(ROOT/'results/research/error-analysis'))
    args = parser.parse_args(argv)
    report = json.loads(REPORT.read_text(encoding='utf-8'))
    service = LawExploreService()
    if report['corpus_id'] != service.corpus_id:
        raise SystemExit('Report corpus %s differs from current corpus %s; rebuild the report first.'
                         % (report['corpus_id'], service.corpus_id))
    failures, impact, summary = analyse(report, read_labels(), service.by_id, tokenize, service.expanded_retriever)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out/'failures.csv', failures)
    write_csv(out/'mapping-impact.csv', impact)
    (out/'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    (out/'report.md').write_text(render(failures, impact, summary), encoding='utf-8')
    print(json.dumps({k: summary[k] for k in ('failures', 'by_category', 'problems')}, ensure_ascii=False))
    if summary['problems']['unlabelled'] or summary['problems']['stale_labels']:
        sys.exit(1)


if __name__ == '__main__':
    main()
