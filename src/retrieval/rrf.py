"""Equal-weight reciprocal rank fusion of two fixed-depth rankings."""


class ReciprocalRankFusion:
    backend = 'rrf_bm25_e5'
    depth = 10
    offset = 60

    def __init__(self, expanded, semantic, versions):
        self.sources = (expanded, semantic)
        self.version = (f'v1-k{self.offset}-d{self.depth}-'
                        + '-'.join(versions[source.backend] for source in self.sources))

    def search(self, query, top_k, domain=None, *, rankings=None):
        rows = {}
        for source in self.sources:
            ranked = (source.search(query, self.depth, domain) if rankings is None
                      else rankings[source.backend])
            for rank, hit in enumerate(ranked[:self.depth], 1):
                key = hit['doc_id']
                row = rows.setdefault(key, dict(doc_id=key, score=0.0, source_ranks={}))
                row['score'] += 1 / (self.offset + rank)
                row['source_ranks'][source.backend] = rank
        # Stable ties retain BM25 order, then E5-only order.
        return sorted(rows.values(), key=lambda row: -row['score'])[:top_k]
