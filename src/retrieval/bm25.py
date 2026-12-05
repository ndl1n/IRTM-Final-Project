"""C's runnable reference baseline: character unigram+bigram BM25, no synonym inference."""
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path
from src.corpus.annotations import read_work

def tokenize(text):
    normalized = unicodedata.normalize('NFKC', text).lower()
    tokens = []
    for segment in re.findall(r'[\u3400-\u9fff]+|[a-z0-9]+', normalized):
        if re.fullmatch('[a-z0-9]+', segment):
            tokens.append(segment)
        else:
            tokens.extend(segment)
            tokens.extend(segment[i:i+2] for i in range(len(segment)-1))
    return tokens

class BM25Baseline:
    backend = 'character_bigram_bm25_baseline'

    def __init__(self, documents, k1=1.5, b=0.75):
        self.documents = documents
        self.k1, self.b = k1, b
        self.counts = [Counter(tokenize(d['text'])) for d in documents]
        self.lengths = [sum(c.values()) for c in self.counts]
        self.avgdl = sum(self.lengths) / max(1, len(documents)) or 1
        self.df = Counter(t for c in self.counts for t in c)
        n = len(documents)
        self.idf = {term: math.log(1 + (n - frequency + .5) / (frequency + .5))
                    for term, frequency in self.df.items()}

    def search(self, query, top_k=5, domain=None, *, added_terms=(), expansion_weight=1,
               b=None, explain=False):
        original = set(tokenize(query))
        expanded = set(tokenize(' '.join(added_terms))) - original
        terms = sorted((original | expanded) & self.idf.keys())
        weights = [(term, 1 if term in original else expansion_weight, term in original)
                   for term in terms]
        b = self.b if b is None else b
        rows = []
        for doc, counts, length in zip(self.documents, self.counts, self.lengths):
            if domain and doc['domain'] != domain:
                continue
            score, original_score, expansion_score = 0.0, 0.0, 0.0
            length_factor = 1 - b + b * length / self.avgdl
            norm = self.k1 * length_factor
            for term, weight, from_query in weights:
                tf = counts.get(term, 0)
                if tf:
                    contribution = self.idf[term] * tf * (self.k1 + 1) / (tf + norm)
                    score += contribution * weight
                    if explain:
                        if from_query:
                            original_score += contribution
                        else:
                            expansion_score += contribution
            if score > 0:
                row = {'doc_id': doc['doc_id'], 'score': round(score, 6)}
                if explain:
                    row.update(original_score=round(original_score, 6),
                               expansion_score=round(expansion_score, 6),
                               weighted_expansion_score=round(expansion_score * expansion_weight, 6),
                               document_tokens=length, length_factor=round(length_factor, 6))
                rows.append(row)
        return sorted(rows, key=lambda d: (-d['score'], d['doc_id']))[:top_k]

def load_mappings(annotation_dir, *, corpus_id=None):
    """讀取 A～E 工作表裡的口語對照，整理成 {口語: [法律詞, ...]}。"""
    mappings = {}
    for role in 'ABCDE':
        path = Path(annotation_dir) / (role + '.csv')
        if not path.exists():
            continue
        for row in read_work(path):
            if row['kind'] != 'mapping' or (corpus_id is not None and row['corpus_id'] != corpus_id):
                continue
            colloquial = row['text'].strip()    # 口語，例如「網購」
            legal_term = row['target'].strip()  # 法律詞，例如「通訊交易」
            if not colloquial or not legal_term:
                continue
            targets = mappings.setdefault(colloquial, [])
            if legal_term not in targets:
                targets.append(legal_term)
    return mappings


class MappingExpansionBM25:
    """C 的改良版：先用口語對照表把法律詞補進查詢（W1 p.15 的 query expansion），再交給原本的 BM25 打分。"""
    backend = 'mapping_expansion_bm25'

    def __init__(self, documents, mappings, k1=1.5, b=0.75, *, baseline=None,
                 contextual_expansions=()):
        self.baseline = baseline if baseline is not None else BM25Baseline(documents, k1, b)
        self.mappings = mappings
        self.contextual_expansions = contextual_expansions

    def expand(self, query, domain=None):
        """找出查詢裡出現的口語詞，回傳要補進查詢的法律詞（不重複）。"""
        candidates = []
        for colloquial, legal_terms in self.mappings.items():
            if colloquial in query:
                candidates.extend(legal_terms)
        for rule in self.contextual_expansions:
            if domain and domain != rule['domain']:
                continue
            if (any(term in query for term in rule['context_terms'])
                    and any(term in query for term in rule['trigger_terms'])):
                candidates.extend(rule['added_terms'])
        return list(dict.fromkeys(term for term in candidates if term not in query))

    def search(self, query, top_k=5, domain=None):
        added_terms = self.expand(query, domain)
        expanded_query = ' '.join([query] + added_terms)
        return self.baseline.search(expanded_query, top_k, domain)
