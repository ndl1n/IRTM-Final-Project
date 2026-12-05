"""One-parameter BM25 controls shared by the research API and evaluation."""

SETTINGS = {
    'expansion': (0, .25, .5, .75, 1, 1.25, 1.5, 2),
    'length': (0, .25, .5, .75, 1),
}


def reference_value(baseline, experiment):
    return 1 if experiment == 'expansion' else baseline.b


def rank_variant(service, query, experiment, value, top_k=10, *, explain=False):
    baseline = service.retriever
    if experiment == 'expansion':
        terms = service.expanded_retriever.expand(query)
        return baseline.search(query, top_k, added_terms=terms, expansion_weight=value,
                               explain=explain)
    if experiment == 'length':
        return baseline.search(query, top_k, b=value, explain=explain)
    raise ValueError('unknown BM25 experiment')
