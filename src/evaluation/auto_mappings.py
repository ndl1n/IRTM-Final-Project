"""E: draft colloquial mappings whose legal side comes from PAT-tree phrase mining.

Pipeline (see docs/E_AUTO_MAPPINGS.md):
  1. PAT-tree candidates per domain (src/phrase_mining/candidates.py) → a person keeps terms a layperson may meet.
  2. Colloquial phrasings for each kept term were drafted with an AI assistant: data/research/auto-mapping-seed.csv.
  3. This script checks every row against the corpus, attaches evidence from the PAT-tree index and flags risks.
     Output: data/research/auto-mapping-draft.csv, every row status 待審 until a teammate reviews it.
Run from the project root:
    python -X utf8 -m src.evaluation.auto_mappings
    python -X utf8 -m src.evaluation.auto_mappings --top 25   # also print the PAT-tree candidate lists
"""
import csv
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEED = ROOT/'data/research/auto-mapping-seed.csv'
DRAFT = ROOT/'data/research/auto-mapping-draft.csv'
TOP = 25  # how many PAT-tree candidates per domain were shown to the person who chose terms


def read_csv(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def excerpt(text, start, end, width=30):
    left, right = max(0, start - width), min(len(text), end + width)
    return ('…' if left else '') + text[left:right].replace('\n', ' ') + ('…' if right < len(text) else '')


def flags_for(row, lookup, by_id, existing_keys, colloquial_targets):
    """Risk flags a reviewer should look at. None of them rejects a row by itself."""
    flags = []
    phrase = row['colloquial']
    if len(phrase) <= 2:
        flags.append('短詞易誤觸')
    hit = lookup(phrase)
    if hit['df']:
        domains = Counter(by_id[d['doc_id']]['domain'] for d in hit['documents'])
        flags.append('法條已有此詞(%d條)' % hit['df'])
        if set(domains) - {row['domain']}:
            flags.append('出現在其他領域')
    overlap = [k for k in existing_keys if k != phrase and (k in phrase or phrase in k)]
    if phrase in existing_keys:
        flags.append('與既有小抄相同')
    elif overlap:
        flags.append('與既有小抄重疊:' + '/'.join(sorted(overlap)[:3]))
    if len(colloquial_targets[phrase]) > 1:
        flags.append('一詞對多個法律詞')
    return flags


def build(seed_rows, documents, index, mined_by_domain, existing_keys):
    by_id = {d['doc_id']: d for d in documents}
    colloquial_targets = defaultdict(set)
    for r in seed_rows:
        colloquial_targets[r['colloquial']].add(r['target'])
    out, problems = [], []
    for n, r in enumerate(seed_rows, 1):
        hit = index.lookup(r['target'])
        in_domain = [d for d in hit['documents'] if by_id[d['doc_id']]['domain'] == r['domain']]
        if not in_domain:
            problems.append('%s → %s: 法律詞不在該領域的條文中' % (r['colloquial'], r['target']))
            continue
        best = max(in_domain, key=lambda d: (d['tf'], -len(by_id[d['doc_id']]['text'])))
        doc = by_id[best['doc_id']]
        pos = best['positions'][0]
        ranks = mined_by_domain.get(r['domain'], {})
        rank = ranks.get(r['target'])
        out.append({
            'id': 'AM_%03d' % n, 'status': '待審', 'domain': r['domain'],
            'colloquial': r['colloquial'], 'target': r['target'], 'label': r['label'],
            'flags': '；'.join(flags_for(r, index.lookup, by_id, existing_keys, colloquial_targets)),
            'source': 'PAT-tree 第 %d 名' % rank if rank and rank <= TOP else '人工補充',
            'target_frequency': hit['frequency'], 'target_df': hit['df'],
            'doc_id': doc['doc_id'], 'law_name': doc['law_name'], 'article_no': doc['article_no'],
            'evidence': excerpt(doc['text'], pos['start'], pos['end']), 'source_url': doc['source_url'],
            'reviewer': '', 'review_note': '',
        })
    return out, problems


REVIEW = ROOT/'data/research/auto-mapping-review.csv'
ACCEPTED = ROOT/'data/research/auto-mappings.csv'
STATUSES = {'採用', '修改', '刪除'}
MAPPING_FIELDS = ['kind', 'id', 'corpus_id', 'doc_id', 'query_id', 'text', 'target', 'label', 'evidence',
                  'source_url', 'author']


def apply_review(draft_rows, review_rows, by_id, corpus_id):
    """Merge the reviewed decisions into the draft and return (draft, accepted mapping rows, problems).
    `修改` keeps the reviewer's colloquial/target; a changed target must still occur in the evidence article."""
    review = {r['id']: r for r in review_rows}
    problems = sorted(set(review) ^ {r['id'] for r in draft_rows})
    problems = ['編號不一致：' + i for i in problems]
    merged, accepted = [], []
    for row in draft_rows:
        r = review.get(row['id'])
        if not r:
            continue
        if r['status'] not in STATUSES:
            problems.append('%s：審核結果不是採用、修改或刪除' % row['id'])
            continue
        if not r['review_note'].strip():
            problems.append('%s：缺少理由' % row['id'])
        changed = (r['colloquial'], r['target']) != (row['colloquial'], row['target'])
        if changed and r['status'] != '修改':
            problems.append('%s：說法或法律詞被改過，審核結果應為「修改」' % row['id'])
        row = {k: v for k, v in row.items() if k != 'reviewer'}
        row.update(status=r['status'], colloquial=r['colloquial'], target=r['target'], review_note=r['review_note'])
        merged.append(row)
        if r['status'] == '刪除':
            continue
        if r['target'] not in by_id[row['doc_id']]['text']:
            problems.append('%s：法律詞「%s」不在 %s 原文中' % (row['id'], r['target'], row['doc_id']))
            continue
        accepted.append({'kind': 'mapping', 'id': row['id'], 'corpus_id': corpus_id, 'doc_id': row['doc_id'],
                         'query_id': '', 'text': r['colloquial'], 'target': r['target'], 'label': row['label'],
                         'evidence': '%s；法律詞來源：%s；審核：%s' % (row['evidence'], row['source'], r['review_note']),
                         'source_url': row['source_url'], 'author': 'E'})
    return merged, accepted, problems


def load_auto_mappings(path=ACCEPTED):
    """{colloquial: [legal term, ...]} for experiments; not loaded by the website."""
    mappings = {}
    for row in read_csv(path):
        mappings.setdefault(row['text'], [])
        if row['target'] not in mappings[row['text']]:
            mappings[row['text']].append(row['target'])
    return mappings


def write_rows(path, rows, fields=None):
    with Path(path).open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields or list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    import argparse
    from src.phrase_mining.candidates import mine
    from src.services import LawExploreService
    parser = argparse.ArgumentParser(prog='python -m src.evaluation.auto_mappings')
    parser.add_argument('--top', type=int, default=0, help='print the top-N PAT-tree candidates per domain')
    parser.add_argument('--apply-review', action='store_true',
                        help='merge data/research/auto-mapping-review.csv into the draft and write auto-mappings.csv')
    args = parser.parse_args(argv)
    service = LawExploreService()
    if args.apply_review:
        merged, accepted, problems = apply_review(read_csv(DRAFT), read_csv(REVIEW), service.by_id, service.corpus_id)
        for p in problems:
            print('問題：' + p)
        if problems:
            raise SystemExit(1)
        write_rows(DRAFT, merged)
        write_rows(ACCEPTED, accepted, MAPPING_FIELDS)
        counts = Counter(r['status'] for r in merged)
        print('審核完成：採用 %d、修改 %d、刪除 %d；寫出 %s（%d 組，%d 個法律詞）' % (
            counts['採用'], counts['修改'], counts['刪除'], ACCEPTED.relative_to(ROOT), len(accepted),
            len({r['target'] for r in accepted})))
        return
    existing_keys = set(service.expanded_retriever.mappings)
    existing_targets = {t for v in service.expanded_retriever.mappings.values() for t in v}
    mined = {}
    for domain in sorted(service.domain_counts):
        rows = [r['phrase'] for r in mine(service.documents, service.phrase_index, domain=domain)
                if r['phrase'] not in existing_targets]
        mined[domain] = {p: i for i, p in enumerate(rows, 1)}
        if args.top:
            print(domain, '：', ' '.join(rows[:args.top]))
    draft, problems = build(read_csv(SEED), service.documents, service.phrase_index, mined, existing_keys)
    with DRAFT.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(draft[0]))
        w.writeheader()
        w.writerows(draft)
    flagged = sum(bool(r['flags']) for r in draft)
    print('寫出 %s：%d 組（%d 個法律詞），%d 組有風險標記；來自 PAT-tree 前 %d 名的法律詞 %d 個'
          % (DRAFT.relative_to(ROOT), len(draft), len({r['target'] for r in draft}), flagged, TOP,
             len({r['target'] for r in draft if r['source'] != '人工補充'})))
    for p in problems:
        print('略過：' + p)


if __name__ == '__main__':
    main()
