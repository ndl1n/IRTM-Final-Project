"""Corpus-grounded statistics and neighboring text for a literal phrase."""
import math
from collections import Counter, defaultdict
from difflib import SequenceMatcher

from src.phrase_mining.candidates import CJK_ONLY, END, START, entropy, pmi


def phrase_profile(result, index, documents, domain_count, candidate_scores):
    term = result['phrase']
    left = Counter()
    right = Counter()
    adjacent = defaultdict(set)
    domains = Counter()
    types = Counter()
    for match in result['documents']:
        doc_id = match['doc_id']
        doc = documents[doc_id]
        text = doc['text']
        domains[doc['domain']] += 1
        types[doc.get('document_type', 'article')] += 1
        for hit in match['positions']:
            start, end = hit['start'], hit['end']
            left[text[start - 1] if start else START] += 1
            right[text[end] if end < len(text) else END] += 1
            prefix, suffix = text[max(0, start - 2):start], text[end:end + 2]
            if len(prefix) == 2 and CJK_ONLY.fullmatch(prefix):
                adjacent[prefix + term].add((doc_id, start - 2))
            if len(suffix) == 2 and CJK_ONLY.fullmatch(suffix):
                adjacent[term + suffix].add((doc_id, start))

    metrics = dict.fromkeys(('pmi', 'left_entropy', 'right_entropy', 'domain_idf', 'quality_score'))
    if result['frequency']:
        total_characters = sum(map(len, index.texts))
        metrics.update(pmi=round(pmi(index, term, total_characters), 4) if len(term) > 1 else None,
                       left_entropy=round(entropy(left), 4), right_entropy=round(entropy(right), 4),
                       domain_idf=round(math.log2(1 + domain_count / len(domains)), 4),
                       quality_score=candidate_scores.get(term))
    contexts = [{'phrase': phrase, 'frequency': len(hits), 'df': len({doc for doc, _ in hits})}
                for phrase, hits in adjacent.items() if len(hits) > 1]
    contexts.sort(key=lambda row: (-row['frequency'], -row['df'], row['phrase']))
    return {
        'length': len(term), 'article_count': types['article'],
        'contract_rule_count': types['contract_rule'], 'administrative_rule_count': types['administrative_rule'],
        'domain_counts': dict(domains),
        'statistics': metrics, 'common_contexts': contexts[:6],
    }


def nearby_phrases(term, index, vocabulary, aliases, limit=5):
    candidates = []
    for phrase in dict.fromkeys([*aliases, *vocabulary]):
        if phrase in aliases:
            candidates.append((0, 0, phrase, 'colloquial_mapping'))
        elif min(len(phrase), len(term)) >= 2 and (phrase in term or term in phrase):
            candidates.append((1, abs(len(term) - len(phrase)), phrase, 'substring'))
        elif len(set(term) & set(phrase)) >= 2:
            similarity = SequenceMatcher(None, term, phrase, autojunk=False).ratio()
            if similarity >= .65:
                candidates.append((2, -similarity, phrase, 'similar_text'))
    rows = []
    for _, _, phrase, reason in sorted(candidates):
        match = index.lookup(phrase)
        if match['df']:
            rows.append({'phrase': phrase, 'df': match['df'], 'reason': reason})
            if len(rows) == limit:
                break
    return rows
