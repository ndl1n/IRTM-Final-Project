"""Cosine TF-IDF using the same tokens and corpus as the BM25 baseline."""
import math
from collections import Counter

from src.retrieval.bm25 import tokenize


class TFIDFCosine:
    backend = 'character_bigram_tfidf_cosine'

    def __init__(self, documents):
        counts = [Counter(tokenize(doc['text'])) for doc in documents]
        df = Counter(term for count in counts for term in count)
        self.idf = {
            term: 1 + math.log((len(documents) + 1) / (frequency + 1))
            for term, frequency in df.items()
        }
        self.vectors = [
            (doc['doc_id'], doc['domain'], self._unit_vector(count))
            for doc, count in zip(documents, counts)
        ]

    def _unit_vector(self, counts):
        weights = {
            term: count * self.idf[term]
            for term, count in sorted(counts.items()) if term in self.idf
        }
        norm = math.sqrt(math.fsum(weight ** 2 for weight in weights.values()))
        return {term: weight / norm for term, weight in weights.items()}

    def search(self, query, top_k=5, domain=None):
        query_vector = self._unit_vector(Counter(tokenize(query)))
        if not query_vector:
            return []
        rows = []
        for doc_id, doc_domain, vector in self.vectors:
            if domain and domain != doc_domain:
                continue
            score = math.fsum(weight * vector.get(term, 0.0)
                              for term, weight in query_vector.items())
            if score > 0:
                rows.append((doc_id, score))
        rows.sort(key=lambda row: (-row[1], row[0]))
        return [{'doc_id': doc_id, 'score': round(score, 6)}
                for doc_id, score in rows[:top_k]]
