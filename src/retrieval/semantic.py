"""Optional local multilingual E5 retrieval with a corpus-versioned passage index."""
import hashlib
import importlib.util
import os
import shutil
import tempfile
from functools import cached_property
from urllib.request import urlopen

MODEL_REPO = 'Xenova/multilingual-e5-small'
MODEL_REVISION = '761b726dd34fb83930e26aab4e9ac3899aa1fa78'
MODEL_FILES = {
    'tokenizer.json': '0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39',
    'onnx/model_quantized.onnx': 'f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193',
}
MODEL_DIR = 'data/raw/semantic'
INDEX_FILE = 'passages.npz'
INPUT_LIMIT = 512
PASSAGE_LENGTH = 360
PASSAGE_STRIDE = 288
BATCH_SIZE = 8
DIMENSIONS = 384


class SemanticUnavailable(RuntimeError):
    pass


def dependencies_available():
    return all(importlib.util.find_spec(name) for name in ('numpy', 'onnxruntime', 'tokenizers'))


def file_hash(path):
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def download_model(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for relative, expected in MODEL_FILES.items():
        target = directory / relative.rsplit('/', 1)[-1]
        if target.is_file() and file_hash(target) == expected:
            continue
        url = f'https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{relative}'
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
            staging = directory / os.path.basename(temp.name)
        try:
            with urlopen(url, timeout=60) as response, staging.open('wb') as output:
                shutil.copyfileobj(response, output)
            if file_hash(staging) != expected:
                raise ValueError(f'Model checksum differs: {relative}')
            staging.replace(target)
        finally:
            staging.unlink(missing_ok=True)


class E5Encoder:
    def __init__(self, directory):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.np = np
        self.tokenizer = Tokenizer.from_file(str(directory / 'tokenizer.json'))
        self.tokenizer.enable_truncation(max_length=INPUT_LIMIT)
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id('<pad>'), pad_token='<pad>')
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        self.session = ort.InferenceSession(
            str(directory / 'model_quantized.onnx'), sess_options=options, providers=['CPUExecutionProvider'])
        self.inputs = {item.name for item in self.session.get_inputs()}

    def encode(self, texts, prefix):
        np = self.np
        batch = self.tokenizer.encode_batch([prefix + text for text in texts])
        mask = np.asarray([encoding.attention_mask for encoding in batch], dtype=np.int64)
        values = {
            'input_ids': np.asarray([encoding.ids for encoding in batch], dtype=np.int64),
            'attention_mask': mask,
        }
        if 'token_type_ids' in self.inputs:
            values['token_type_ids'] = np.asarray([encoding.type_ids for encoding in batch], dtype=np.int64)
        hidden, = self.session.run(['last_hidden_state'], values)
        weights = mask[:, :, None].astype(hidden.dtype)
        pooled = (hidden * weights).sum(axis=1) / weights.sum(axis=1)
        return pooled / np.linalg.norm(pooled, axis=1, keepdims=True)


def passages(text):
    for start in range(0, len(text), PASSAGE_STRIDE):
        yield text[start:start + PASSAGE_LENGTH]
        if start + PASSAGE_LENGTH >= len(text):
            return


class SemanticE5:
    backend = 'multilingual_e5_small'
    version = 'v1-' + MODEL_REVISION[:12]

    def __init__(self, directory, documents, index_id):
        import numpy as np

        self.directory = directory
        self.documents = documents
        with np.load(directory / INDEX_FILE, allow_pickle=False) as archive:
            if str(archive['index_id']) != index_id or str(archive['version']) != self.version:
                raise ValueError('semantic cache uses another corpus or model version')
            if archive['doc_ids'].tolist() != [doc['doc_id'] for doc in documents]:
                raise ValueError('semantic cache document IDs do not match')
            self.offsets = archive['offsets']
            self.vectors = archive['vectors'].astype(np.float32, copy=False)
        if (self.vectors.ndim != 2 or self.vectors.shape[1] != DIMENSIONS
                or self.offsets.shape != (len(documents) + 1,)
                or self.offsets.dtype.kind not in 'iu'
                or self.offsets[0] != 0 or self.offsets[-1] != len(self.vectors)
                or np.any(np.diff(self.offsets) <= 0) or not np.isfinite(self.vectors).all()
                or not np.allclose(np.linalg.norm(self.vectors, axis=1), 1.0, atol=1e-4)):
            raise ValueError('invalid semantic index')
        self.np = np

    @cached_property
    def encoder(self):
        return E5Encoder(self.directory)

    def search(self, query, top_k=5, domain=None):
        try:
            vector = self.encoder.encode([query], 'query: ')[0]
        except Exception as error:
            raise SemanticUnavailable('語意模型無法讀取或執行，請重建本機語意索引。') from error
        similarities = self.vectors @ vector
        scores = self.np.maximum.reduceat(similarities, self.offsets[:-1])
        rows = [
            {'doc_id': doc['doc_id'], 'score': round(float(score), 6)}
            for doc, score in zip(self.documents, scores) if not domain or doc['domain'] == domain
        ]
        return sorted(rows, key=lambda row: (-row['score'], row['doc_id']))[:top_k]

    @classmethod
    def build(cls, directory, documents, index_id):
        import numpy as np

        encoder = E5Encoder(directory)
        texts, offsets = [], [0]
        for doc in documents:
            texts.extend(passages(doc['text']))
            offsets.append(len(texts))
        vectors = np.empty((len(texts), DIMENSIONS), dtype=np.float32)
        ordered = sorted(range(len(texts)), key=lambda index: len(texts[index]))
        for start in range(0, len(ordered), BATCH_SIZE):
            indices = ordered[start:start + BATCH_SIZE]
            vectors[indices] = encoder.encode([texts[i] for i in indices], 'passage: ')
        with tempfile.NamedTemporaryFile(dir=directory, suffix='.npz', delete=False) as temp:
            staging = directory / os.path.basename(temp.name)
        try:
            np.savez_compressed(staging, vectors=vectors, offsets=offsets, index_id=index_id,
                                version=cls.version, doc_ids=[doc['doc_id'] for doc in documents])
            staging.replace(directory / INDEX_FILE)
        finally:
            staging.unlink(missing_ok=True)
        return len(texts)
