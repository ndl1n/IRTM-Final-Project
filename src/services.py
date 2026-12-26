"""Composition root: replace module constructors HERE, keep transport/UI contracts stable."""
import hashlib
import json
from functools import cached_property
from pathlib import Path
from zipfile import BadZipFile
from src.corpus.validation import load_corpus
from src.phrase_mining.candidates import mine
from src.phrase_mining.pat_tree import PATTreeIndex
from src.phrase_mining.profile import nearby_phrases, phrase_profile
from src.retrieval.rrf import ReciprocalRankFusion
from src.retrieval.bm25 import BM25Baseline, MappingExpansionBM25, load_mappings, tokenize
from src.retrieval.bm25_experiments import SETTINGS, rank_variant, reference_value
from src.retrieval.recommender import suggest
from src.retrieval.semantic import MODEL_DIR, MODEL_FILES, SemanticE5, SemanticUnavailable, dependencies_available
from src.retrieval.snippets import search_excerpt
from src.retrieval.tfidf import TFIDFCosine
from src.relation_mining.relations import context, filter_excerpts, related_terms, relation_preview

ROOT = Path(__file__).resolve().parents[1]

class ServiceError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)

class LawExploreService:
    def __init__(self, root=ROOT):
        self.root = root
        self.config = json.loads((root/'config/project.json').read_text(encoding='utf-8'))
        self.corpus_id = self.config['corpus_id']
        path = root/self.config['corpus_path']
        self.documents = load_corpus(path, self.corpus_id)
        canonical_bytes = path.read_bytes().replace(b'\r\n', b'\n')
        self.index_id = 'starter-' + hashlib.sha256(canonical_bytes).hexdigest()[:12]
        self.by_id = {d['doc_id']: d for d in self.documents}
        self.phrases = json.loads((root/self.config['phrase_path']).read_text(encoding='utf-8'))
        self.phrase_index = PATTreeIndex(self.documents)
        self.retriever = BM25Baseline(self.documents)
        mappings = load_mappings(root/'data/annotations', corpus_id=self.corpus_id)
        retrieval_config = root/'config/retrieval.json'
        contextual_expansions = (
            json.loads(retrieval_config.read_text(encoding='utf-8'))['contextual_expansions']
            if retrieval_config.exists() else []
        )
        self.expanded_retriever = MappingExpansionBM25(
            self.documents, mappings, baseline=self.retriever,
            contextual_expansions=contextual_expansions)
        tfidf = TFIDFCosine(self.documents)
        self.search_methods = {
            retriever.backend: retriever
            for retriever in (self.retriever, self.expanded_retriever, tfidf)
        }
        # Corpus identity is shared. Expansion rules can change on the same corpus.
        expansion_inputs = json.dumps([mappings, contextual_expansions], ensure_ascii=False)
        rule_hash = hashlib.sha256(expansion_inputs.encode('utf-8')).hexdigest()[:12]
        self.method_versions = dict.fromkeys(self.search_methods, 'v1')
        self.method_versions[self.expanded_retriever.backend] = 'v1-' + rule_hash
        semantic_dir = root / MODEL_DIR
        self.semantic_status = '尚未安裝本機語意模型。'
        if dependencies_available() and all((semantic_dir / file.rsplit('/', 1)[-1]).is_file()
                                           for file in MODEL_FILES):
            try:
                semantic = SemanticE5(semantic_dir, self.documents, self.index_id)
            except (OSError, ValueError, KeyError, ImportError, EOFError, BadZipFile):
                self.semantic_status = '本機語意索引需要重建。'
            else:
                self.search_methods[semantic.backend] = semantic
                self.method_versions[semantic.backend] = semantic.version
                fusion = ReciprocalRankFusion(self.expanded_retriever, semantic, self.method_versions)
                self.search_methods[fusion.backend] = fusion
                self.method_versions[fusion.backend] = fusion.version
                self.semantic_status = None
        self.domain_counts = {}
        for doc in self.documents:
            domain = doc['domain']
            self.domain_counts[domain] = self.domain_counts.get(domain, 0) + 1

    def check_corpus(self, corpus_id):
        if corpus_id != self.corpus_id:
            raise ServiceError(404, 'unknown_corpus', '找不到這個語料版本；不可混用 Benchmark ID。')

    def validate_term(self, value):
        if not isinstance(value, str) or not value.strip() or len(value) > 200:
            raise ServiceError(400, 'invalid_query', '請輸入 1～200 字的查詢。')
        return value.strip()

    def metadata(self):
        return {'corpus_id': self.corpus_id, 'index_id': self.index_id,
                'document_count': len(self.documents),
                'law_count': len({d['law_id'] for d in self.documents
                                  if d.get('document_type', 'article') == 'article'}),
                'domains': sorted(self.domain_counts), 'search_backend': self.retriever.backend,
                'search_methods': list(self.search_methods),
                'method_versions': self.method_versions,
                'semantic_status': self.semantic_status,
                'phrase_backend': self.phrase_index.backend, 'seed_phrases': self.phrases,
                'status': 'starter', 'source_status': 'official_snapshot_effectivity_pending_review',
                'logging_enabled': self.config['logging_enabled'],
                'domain_counts': self.domain_counts}

    def document(self, doc_id):
        if doc_id not in self.by_id:
            raise ServiceError(404, 'unknown_document', '找不到這筆法條。')
        return self.by_id[doc_id]

    def search_method(self, method=None, *, expand=False):
        if method is not None and expand:
            raise ServiceError(400, 'conflicting_search_options', '請擇一指定 method 或 expand=1。')
        if method is None:
            return self.expanded_retriever if expand else self.retriever
        if method in (SemanticE5.backend, ReciprocalRankFusion.backend) and self.semantic_status:
            raise ServiceError(503, 'semantic_unavailable', self.semantic_status)
        if not isinstance(method, str) or method not in self.search_methods:
            raise ServiceError(400, 'invalid_method', '未知的檢索方法。')
        return self.search_methods[method]

    def search(self, query, top_k=5, domain=None, *, expand=False, method=None,
               refinement_terms=(), _rankings=None):
        query = self.validate_term(query)
        if type(top_k) is not int or not 1 <= top_k <= 20:
            raise ServiceError(400, 'invalid_top_k', 'top_k 必須是 1～20 的整數。')
        if domain and domain not in self.domain_counts:
            raise ServiceError(400, 'invalid_domain', '未知的領域。')
        if (not isinstance(refinement_terms, (list, tuple)) or len(refinement_terms) > 8
                or any(not isinstance(term, str) or not 1 <= len(term.strip()) <= 40
                       for term in refinement_terms)):
            raise ServiceError(400, 'invalid_refinement_terms', '最多加入 8 個詞組，每個限 1～40 字。')
        terms = list(dict.fromkeys(term.strip() for term in refinement_terms
                                   if term.strip() not in query))
        effective_query = ' '.join([query, *terms])
        retriever = self.search_method(method, expand=expand)
        fusion = isinstance(retriever, ReciprocalRankFusion)
        added_terms = (self.expanded_retriever.expand(effective_query, domain)
                       if fusion or retriever is self.expanded_retriever else [])
        try:
            import re
            ref = re.fullmatch(r'民法第?(\d+)(?:[-之](\d+))?條?(?:之(\d+))?', re.sub(r'\s+', '', effective_query))
            if ref:
                number, suffix, after = ref.groups()
                key = 'moj_B0000001_' + number + ('-' + (suffix or after) if suffix or after else '')
                doc = self.by_id.get(key)
                ranked = ([dict(doc_id=key, score=1.0)] if doc and not (suffix and after)
                          and (not domain or domain == doc['domain']) else [])
            elif fusion:
                ranked = retriever.search(effective_query, top_k, domain, rankings=_rankings)
            elif _rankings is not None and method in (self.expanded_retriever.backend, SemanticE5.backend):
                depth = max(top_k, ReciprocalRankFusion.depth)
                _rankings[method] = retriever.search(effective_query, depth, domain)
                ranked = _rankings[method][:top_k]
            else:
                ranked = retriever.search(effective_query, top_k, domain)
        except SemanticUnavailable as error:
            raise ServiceError(503, 'semantic_unavailable', str(error)) from error
        documents = [self.by_id[r['doc_id']] for r in ranked]
        known_phrases = [term for term in self.phrases if term in effective_query]
        phrase_candidates = list(dict.fromkeys([*terms, *added_terms, *known_phrases]))
        lexical_terms = sorted(
            {term for term in tokenize(effective_query) if len(term) >= 2 and term in self.retriever.df},
            key=lambda term: (self.retriever.df[term], -len(term), term),
        )
        results = []
        for rank, (row, doc) in enumerate(zip(ranked, documents), 1):
            matched = [phrase for phrase in phrase_candidates if phrase in doc['text']]
            highlight_terms = matched or [term for term in lexical_terms if term in doc['text']][:3]
            results.append(dict(doc_id=doc['doc_id'], rank=rank, score=row['score'],
                                law_name=doc['law_name'], article_no=doc['article_no'], domain=doc['domain'],
                                source_url=doc['source_url'], matched_phrases=matched,
                                effective_status=doc['effective_status'],
                                **search_excerpt(doc['text'], highlight_terms)))
            if 'source_ranks' in row:
                results[-1]['source_ranks'] = row['source_ranks']
        return {'query': query, 'corpus_id': self.corpus_id, 'index_id': self.index_id,
                'method': retriever.backend, 'method_version': self.method_versions[retriever.backend],
                'exact_reference': bool(ref), 'refinement_terms': terms, 'expanded_terms': added_terms, 'results': results,
                'suggestions': suggest(effective_query, documents, self.phrases)}

    def compare_search(self, query, top_k=5, domain=None, *, refinement_terms=()):
        methods = []
        semantic_status = self.semantic_status
        rankings = {} if ReciprocalRankFusion.backend in self.search_methods else None
        for method in self.search_methods:
            if method == ReciprocalRankFusion.backend and semantic_status:
                continue
            try:
                methods.append(self.search(query, top_k, domain, method=method,
                                           refinement_terms=refinement_terms, _rankings=rankings))
            except ServiceError as error:
                if error.code != 'semantic_unavailable':
                    raise
                semantic_status = error.message
        return {'query': methods[0]['query'], 'corpus_id': self.corpus_id,
                'index_id': self.index_id, 'top_k': top_k, 'domain_filter': domain,
                'refinement_terms': methods[0]['refinement_terms'],
                'semantic_status': semantic_status,
                'methods': methods}

    def compare_bm25_experiment(self, query, experiment, value):
        query = self.validate_term(query)
        if experiment not in SETTINGS or value not in SETTINGS[experiment]:
            raise ServiceError(400, 'invalid_experiment', '請選擇有效的 BM25 實驗及參數。')
        baseline = self.retriever
        reference = reference_value(baseline, experiment)
        before = rank_variant(self, query, experiment, reference, len(self.documents), explain=True)
        after = before if value == reference else rank_variant(
            self, query, experiment, value, len(self.documents), explain=True)
        left = {row['doc_id']: {'rank': i, **row} for i, row in enumerate(before, 1)}
        right = {row['doc_id']: {'rank': i, **row} for i, row in enumerate(after, 1)}
        ids = dict.fromkeys(row['doc_id'] for row in before[:10] + after[:10])
        rows = [{
            **{key: self.by_id[doc_id][key] for key in ('doc_id', 'law_name', 'article_no', 'domain')},
            'reference': left.get(doc_id), 'variant': right.get(doc_id),
        } for doc_id in ids]
        return {
            'query': query, 'experiment': experiment, 'value': value, 'reference_value': reference,
            'corpus_id': self.corpus_id, 'index_id': self.index_id, 'top_k': 10,
            'k1': baseline.k1, 'b': baseline.b, 'average_document_tokens': baseline.avgdl,
            'added_terms': self.expanded_retriever.expand(query) if experiment == 'expansion' else [],
            'documents': rows,
        }

    @cached_property
    def phrase_scores(self):
        return {row['phrase']: row['score'] for row in mine(self.documents, self.phrase_index)}

    def phrase(self, term, *, include_evidence=False, profile=False):
        term = self.validate_term(term)
        result = self.phrase_index.lookup(term)
        for match in result['documents']:
            doc = self.by_id[match['doc_id']]
            match.update(law_name=doc['law_name'], article_no=doc['article_no'], source_url=doc['source_url'])
            match['contexts'] = [context(doc['text'], p['start'], p['end']) for p in match['positions'][:3]]
            if profile:
                match.update(domain=doc['domain'], document_type=doc.get('document_type', 'article'))
        result.update(corpus_id=self.corpus_id, index_id=self.index_id,
                      related_terms=related_terms(
                          term, self.phrase_index, self.phrases, limit=7 if profile else 5,
                          include_evidence=include_evidence, documents=self.documents))
        if profile:
            result.update(phrase_profile(result, self.phrase_index, self.by_id,
                                         len(self.domain_counts), self.phrase_scores))
            result['documents'].sort(key=lambda match: (-match['tf'], match['doc_id']))
            result['nearby_phrases'] = [] if result['df'] else nearby_phrases(
                term, self.phrase_index, [*self.phrases, *self.phrase_scores],
                self.expanded_retriever.expand(term))
        return result

    def phrase_filter(self, terms):
        terms = list(dict.fromkeys(self.validate_term(term) for term in terms))
        if not terms:
            raise ServiceError(400, 'missing_terms', '請至少選擇一個詞組。')
        matched = [doc for doc in self.documents if all(t in doc['text'] for t in terms)]
        candidates = []
        for phrase in self.phrases:
            if phrase not in terms:
                count = sum(phrase in doc['text'] for doc in matched)
                if count:
                    candidates.append({'phrase': phrase, 'cooccurrence_df': count})
        candidates.sort(key=lambda row: (-row['cooccurrence_df'], row['phrase']))
        documents = [dict(doc_id=d['doc_id'], law_name=d['law_name'], article_no=d['article_no'],
                          source_url=d['source_url'], excerpts=filter_excerpts(d['text'], terms))
                     for d in matched]
        return {'terms': terms, 'documents': documents, 'candidates': candidates}

    def phrase_relation(self, term, candidate):
        term = self.validate_term(term)
        candidate = self.validate_term(candidate)
        rows = related_terms(
            term, self.phrase_index, [candidate],
            include_evidence=True, documents=self.documents)
        preview = (relation_preview(rows[0]['cooccurrence_doc_ids'], self.by_id, term, candidate)
                   if rows else None)
        return {'corpus_id': self.corpus_id, 'index_id': self.index_id,
                'related_terms': rows, 'preview': preview}
