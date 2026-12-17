"""카탈로그·허용된 실험 메모리 검색. 원본 대신 ID가 붙은 정의 단위로 읽는다."""
from __future__ import annotations

import argparse
from collections import Counter
import copy
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import uuid
from typing import Any, Mapping

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from framework import experience, memory
from framework.agents import ledger_tools
from framework.config import sha256_json

ACCESS_SCHEMA = "research_retrieval_access.v3"
EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
RERANKER_MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
MODEL_REVISIONS = {
    EMBEDDING_MODEL: "e8f8c211226b894fcb81acc59f3b34ba3efd5f42",
    RERANKER_MODEL: "1427fd652930e4ba29e8149678df786c240d8825",
}
ONNX_FILE = "onnx/model_quint8_avx2.onnx"


def access_manifest(catalog: Mapping[str, Any], entries=(), *, exclude_dates=(), before=None, current_run=None):
    # 적용 시점/날짜 필터는 검색 전에 적용한다. 검색 순위에도 Test가 관여하지 않는다.
    entries = list(entries)
    rows = memory.eligible_entries(entries, exclude_dates=set(exclude_dates), before=before)
    safe = [{key: row[key] for key in ("run", "unit", "hypothesis", "entry_expression",
                                      "parameters", "validation", "dates", "execution_context", "parent_unit",
                                      "experience", "currency", "validation_dates") if key in row}
            for row in rows]
    experience.project(safe, blocked_runs(entries, exclude_dates, before) | {current_run})
    return {"schema": ACCESS_SCHEMA, "catalog": dict(catalog), "entries": safe}


def blocked_runs(entries, exclude_dates, before):
    # 호출 하나가 여러 전략을 만들 수 있어 공통 작업 이력은 실행 단위로 제한한다.
    excluded = set(exclude_dates)
    return {row["run"] for row in entries if not (dates := memory._dates(row))
            or dates & excluded or (before is not None and max(dates) >= str(before))}


def write_access_manifest(path, access):
    from framework.agents.runtime import assert_no_test_artifact
    assert_no_test_artifact(access, where="검색 접근권")
    Path(path).write_text(json.dumps(access, ensure_ascii=False), encoding="utf-8")


def attach_trajectories(access, roots, *, allowed_book_dates=()):
    from framework.research_graph import trajectory_documents
    known = {doc['id'] for doc in documents(access)}
    traces = []
    allowed = set(map(str, allowed_book_dates))
    by_run = {}
    for row in access.get('entries', []):
        by_run.setdefault(row.get('run'), set()).update(memory._dates(row))
    for root in sorted({Path(root).resolve() for root in roots}):
        dates = allowed | by_run.get(root.name, set())
        traces.extend(trajectory_documents(root, allowed_document_ids=known, allowed_book_dates=dates))
    return {**access, 'trajectories': traces}


def compact_catalog(catalog):
    return {**catalog, "features": [
        {key: item[key] for key in ("name", "family", "observable_description", "unit") if key in item}
        for item in catalog.get("features", [])],
        "detail_lookup": "Use search_research and get_research_document for full definitions. "
        "Before using a feature, retrieve its observed range and threshold_policy. "
        "The overview is not a substitute for its definition."}


def documents(access):
    docs = []
    for kind, key, name in (("feature", "features", "name"), ("operator", "operators", "op")):
        for row in access.get("catalog", {}).get(key, []):
            identity = f"{kind}:{row[name]}"
            text = " ".join(str(row.get(k) or "") for k in
                            (name, "family", "observable_description", "aliases", "economic_interpretation", "doc", "tags"))
            docs.append({"id": identity, "kind": kind, "text": text, "definition": row})
    for row in access.get("entries", []):
        # 성과 크기가 아니라 가설의 관련성으로 검색한다. 결과 수치는 상세에만 포함한다.
        text = json.dumps(row.get("hypothesis") or {}, ensure_ascii=False) + " " + memory.expression_text(row.get("entry_expression"))
        if row.get("experience"):
            text += " " + experience.search_text(row)
        docs.append({"id": f"memory:{row['run']}/{row['unit']}", "kind": "memory",
                     "text": text, "definition": row})
    docs.extend(access.get('trajectories', []))
    ids = [doc["id"] for doc in docs]
    if len(set(ids)) != len(ids):
        raise ValueError("검색 문서 ID가 중복됐다")
    return docs


def tokens(text):
    numbers = {'한': '1', '두': '2', '세': '3', '네': '4', '다섯': '5',
               '여섯': '6', '일곱': '7', '여덟': '8', '아홉': '9', '열': '10'}
    text = re.sub(r'(?<![가-힣])(' + '|'.join(numbers) + r')(?=\s*(?:호가|단계|틱|초|분|개|칸))',
                  lambda match: numbers[match.group()], text)
    words = re.findall(r"[a-z0-9]+|[가-힣]+", text.lower())
    return words + [m.group() for m in re.finditer(r"[a-z][a-z0-9_]*_[a-z0-9_]+", text.lower())]


def _lookup_text(text):
    text = " ".join(str(text).casefold().split())
    original = text
    text = re.sub(r"^(?:현재\s*|current\s+)", "", text)
    text = re.sub(r"(?:가격|\s+price)$", "", text)
    return "".join((text or original).split())


def _identity_text(doc):
    row = doc["definition"]
    return " ".join([row.get("name", ""), row.get("observable_description", ""),
                     " ".join(row.get("aliases", []))])


def _trajectory_passages(doc, by_id):
    row = doc['definition']
    context = f"{row['role']} {row['status']} "
    labels = {'get_book_episode': '호가 구간 상세 조회', 'find_book_episodes': '호가 구간 검색',
              'get_research_document': '문서 정의 단위 확인', 'search_research': '자료 검색',
              'get_research_relations': '관계 조회', 'find_related_experiments': '관련 실험 조회'}
    passages = []
    for i, step in enumerate(row['steps']):
        text = context + str(step.get('tool')) + ' ' + labels.get(step.get('tool'), '')
        text += ' ' + json.dumps({key: step[key] for key in ('arguments', 'error', 'partial_errors') if key in step}, ensure_ascii=False)
        if step.get('tool') == 'get_research_document' and not step.get('error'):
            for identity in step.get('document_ids', []):
                feature = by_id.get(identity)
                if feature and feature['kind'] == 'feature':
                    text += ' ' + _identity_text(feature) + ' unit ' + str(feature['definition'].get('unit', ''))
        if i+1 < len(row['steps']):
            following = row['steps'][i+1]
            text += ' 다음 단계 ' + str(following.get('tool')) + ' ' + labels.get(following.get('tool'), '')
            text += ' 오류 ' + str(following['error']) if following.get('error') else ' 오류 없는 응답'
        passages.append(text)
    passages.append(context + json.dumps(row['decision_summary'], ensure_ascii=False))
    return passages


class TextModel:
    """공식 ONNX 가중치를 CPU에서 실행한다. vision/torch 패키지는 필요 없다."""
    def __init__(self, name, cross=False):
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer
        if name not in MODEL_REVISIONS:
            raise ValueError("재현 가능한 revision이 등록되지 않은 검색 모델")
        revision = MODEL_REVISIONS[name]
        model_path = hf_hub_download(name, ONNX_FILE, revision=revision, local_files_only=True)
        tokenizer_path = hf_hub_download(name, "tokenizer.json", revision=revision, local_files_only=True)
        self.revision = revision
        self.tokenizer = Tokenizer.from_file(tokenizer_path)
        self.tokenizer.enable_truncation(max_length=512 if cross else 128)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        self.chunk_tokenizer = Tokenizer.from_str(self.tokenizer.to_str())
        self.chunk_tokenizer.no_truncation()
        self.chunk_tokenizer.no_padding()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(model_path, sess_options=options, providers=["CPUExecutionProvider"])

    def chunks(self, text):
        """원래 문자열을 보존하면서 128-token 입력 안에 들어가는 조각을 만든다."""
        offsets = [(a, b) for a, b in self.chunk_tokenizer.encode(text).offsets if b > a]
        if len(offsets) <= 126:
            return [text]
        result = []
        for start in range(0, len(offsets), 96):
            end = min(start + 112, len(offsets))
            result.append(text[offsets[start][0]:offsets[end-1][1]])
            if end == len(offsets):
                break
        return result

    def _batches(self, items):
        import numpy as np
        names = {item.name for item in self.session.get_inputs()}
        for start in range(0, len(items), 16):
            encoded = self.tokenizer.encode_batch(items[start:start + 16])
            values = {"input_ids": np.asarray([e.ids for e in encoded], dtype=np.int64),
                      "attention_mask": np.asarray([e.attention_mask for e in encoded], dtype=np.int64),
                      "token_type_ids": np.asarray([e.type_ids for e in encoded], dtype=np.int64)}
            yield self.session.run(None, {k: v for k, v in values.items() if k in names})[0], values["attention_mask"]

    def encode(self, texts, **kwargs):
        import numpy as np
        single = isinstance(texts, str)
        rows = []
        for hidden, mask in self._batches([texts] if single else texts):
            pooled = (hidden * mask[:, :, None]).sum(axis=1) / np.maximum(mask.sum(axis=1, keepdims=True), 1)
            pooled /= np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)
            rows.extend(pooled)
        result = np.asarray(rows, dtype=np.float32)
        return result[0] if single else result

    def predict(self, pairs, **kwargs):
        import numpy as np
        return np.concatenate([logits.reshape(-1) for logits, _ in self._batches(pairs)])


@lru_cache(maxsize=2)
def _model(name, cross=False):
    return TextModel(name, cross)


class ResearchIndex:
    def __init__(self, access):
        self.access = access
        self.docs = documents(access)
        self.by_id = {doc["id"]: doc for doc in self.docs}
        self.counts = [Counter(tokens(doc["text"])) for doc in self.docs]
        self.df = Counter(t for row in self.counts for t in row)
        self.avglen = sum(map(lambda row: sum(row.values()), self.counts)) / max(1, len(self.docs))
        self.dense = None
        self.dense_attempted = False
        self.warnings = []
        self.dense_chunks = []
        self.chunk_identity = None
        self.graph_nodes = {}
        self.embedding_model = os.environ.get("FRAMEWORK_EMBEDDING_MODEL", EMBEDDING_MODEL)
        self.reranker_model = os.environ.get("FRAMEWORK_RERANKER_MODEL", RERANKER_MODEL)

    def _dense(self):
        if self.dense_attempted:
            return self.dense
        self.dense_attempted = True
        if not self.docs:
            return None
        try:
            import numpy as np
            from qdrant_client import QdrantClient, models
            model = _model(self.embedding_model)
            for i, doc in enumerate(self.docs):
                sections = [doc["text"]]
                if doc["kind"] == "feature":
                    row = doc["definition"]
                    sections = [_identity_text(doc)]
                    if row.get("economic_interpretation"):
                        sections.append(row["name"] + " " + row["economic_interpretation"])
                if doc["kind"] == "memory":
                    row = doc["definition"]
                    hypothesis = row.get("hypothesis") or {}
                    sections = ([f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in hypothesis.items()]
                                if isinstance(hypothesis, dict) else [str(hypothesis)])
                    sections.append("entry_expression: " + memory.expression_text(row.get("entry_expression")))
                    if extra := experience.search_text(row):
                        sections.append(extra)
                if doc["kind"] == "trajectory":
                    sections = _trajectory_passages(doc, self.by_id)
                for section_number, section in enumerate(sections):
                    for text in model.chunks(section) if hasattr(model, "chunks") else [section]:
                        label = ('identity' if section_number == 0 else 'interpretation') if doc['kind'] == 'feature' else str(section_number)
                        self.dense_chunks.append({"parent": i, "text": text, 'section': label})
            # 같은 글도 모델이 다르면 캐시를 분리한다. 원문도 캐시 키에 포함한다.
            identity = sha256_json({"model": self.embedding_model, "revision": model.revision,
                                    "chunking": "fields_token112_overlap16.v1",
                                    "texts": [chunk["text"] for chunk in self.dense_chunks]})
            self.chunk_identity = identity
            cache = Path(os.environ.get("FRAMEWORK_RETRIEVAL_CACHE", str(Path.home() / ".cache/tick-finance/retrieval")))
            cache.mkdir(parents=True, exist_ok=True)
            path = cache / f"{identity}.npy"
            if path.exists():
                vectors = np.load(path, allow_pickle=False)
            else:
                vectors = model.encode([chunk["text"] for chunk in self.dense_chunks], normalize_embeddings=True, show_progress_bar=False)
                from tempfile import NamedTemporaryFile
                with NamedTemporaryFile(dir=cache, suffix=".npy", delete=False) as handle:
                    temporary = Path(handle.name)
                    np.save(handle, vectors, allow_pickle=False)
                temporary.replace(path)
            client = QdrantClient(":memory:")
            client.create_collection("research", vectors_config=models.VectorParams(size=vectors.shape[1], distance=models.Distance.COSINE))
            client.upload_points("research", [models.PointStruct(id=i, vector=v.tolist(), payload={"kind": self.docs[chunk["parent"]]["kind"]})
                                               for i, (chunk, v) in enumerate(zip(self.dense_chunks, vectors))])
            self.dense = client
        except Exception as error:
            self.warnings.append(f"dense unavailable; BM25 fallback: {type(error).__name__}: {str(error)[:160]}")
        return self.dense

    def search(self, query, *, kind=None, limit=5, rerank=True):
        return self._search(query, kind=kind, limit=limit, rerank=rerank)

    def search_trace(self, query, *, kind=None, expected_ids=(), limit=10, rerank=True):
        """개발용 단계 진단. 기대 ID는 검색·점수 계산에 사용하지 않는다."""
        return self._search(query, kind=kind, limit=limit, rerank=rerank,
                            diagnostic=True, expected_ids=expected_ids)

    def _search(self, query, *, kind=None, limit=5, rerank=True, diagnostic=False, expected_ids=()):
        if not isinstance(query, str) or not query.strip() or len(query) > 2000:
            raise ValueError("query는 1~2000자여야 한다")
        if kind not in (None, "feature", "operator", "memory", "trajectory") or not 1 <= int(limit) <= 10:
            raise ValueError("kind 또는 limit(1~10)이 잘못됐다")
        started = time.monotonic()
        eligible = [i for i, doc in enumerate(self.docs) if kind is None or doc["kind"] == kind]
        query_tokens = set(tokens(query))
        scores = {}
        for i in eligible:
            row = self.counts[i]
            length = sum(row.values())
            scores[i] = sum(math.log(1 + (len(self.docs) - self.df[t] + .5) / (self.df[t] + .5))
                            * (row[t] * 2.2) / (row[t] + 1.2 * (.25 + .75 * length / max(1, self.avglen)))
                            for t in query_tokens if row[t])
        lexical_all = sorted((i for i in eligible if scores[i] > 0), key=lambda i: (-scores[i], self.docs[i]["id"]))
        lexical = lexical_all[:30]
        rankings = [lexical]
        matched_chunks = {}
        dense_all = []
        hits = []
        dense = self._dense() if eligible else None
        if dense is not None:
            from qdrant_client import models
            vector = _model(self.embedding_model).encode(query, normalize_embeddings=True).tolist()
            condition = models.Filter(must=[models.FieldCondition(key="kind", match=models.MatchValue(value=kind))]) if kind else None
            largest = max(Counter(chunk["parent"] for chunk in self.dense_chunks).values(), default=1)
            hits = dense.query_points("research", query=vector, query_filter=condition, limit=30*largest).points
            parents = []
            for hit in hits:
                chunk = self.dense_chunks[int(hit.id)]
                parent = chunk["parent"]
                if parent not in matched_chunks:
                    matched_chunks[parent] = chunk["text"]
                    parents.append(parent)
            rankings.append(parents[:30])
            if diagnostic:
                dense_all = dense.query_points('research', query=vector, query_filter=condition,
                                               limit=len(self.dense_chunks)).points
        fused = Counter()
        for ranking in rankings:
            for rank, i in enumerate(ranking, 1):
                fused[i] += 1 / (60 + rank)
        candidates = sorted(fused, key=lambda i: (-fused[i], self.docs[i]["id"]))[:30]
        rrf_candidates = list(candidates)
        rerank_scores = {}
        rerank_status = "not_requested"
        rerank_inputs = {}
        if rerank and candidates:
            try:
                for i in candidates:
                    doc = self.docs[i]
                    if doc['kind'] == 'feature':
                        rerank_inputs[i] = _identity_text(doc)
                    elif doc['kind'] == 'trajectory':
                        passages = _trajectory_passages(doc, self.by_id)
                        rerank_inputs[i] = max(passages, key=lambda text: len(query_tokens & set(tokens(text))))
                    else:
                        rerank_inputs[i] = doc['text']
                predicted = _model(self.reranker_model, True).predict([
                    (query, rerank_inputs[i]) for i in candidates], show_progress_bar=False)
                rerank_scores = {i: float(score) for i, score in zip(candidates, predicted)}
                candidates.sort(key=lambda i: (-rerank_scores[i], -fused[i], self.docs[i]["id"]))
                rerank_status = "cross_encoder"
            except Exception as error:
                rerank_status = "unavailable"
                warning = f"reranker unavailable; RRF retained: {type(error).__name__}: {str(error)[:160]}"
                if warning not in self.warnings:
                    self.warnings.append(warning)
        ranked_candidates = list(candidates)
        # 정본 ID·이름·관측 정의와 정확히 일치하면 근사 모델이 다른 뜻을 앞세우지 못한다.
        normalized = _lookup_text(query)
        exact = [i for i in eligible if normalized in (
            _lookup_text(self.docs[i]["id"]), _lookup_text(self.docs[i]["id"].split(":", 1)[1]),
            _lookup_text(self.docs[i]["definition"].get("observable_description") or ""),
            *[_lookup_text(alias) for alias in self.docs[i]["definition"].get("aliases", [])])]
        candidates = exact + [i for i in candidates if i not in exact]
        result = {"query": query, "kind": kind, "candidate_count": len(candidates),
                "mode": "hybrid" if dense is not None else "bm25", "reranker": rerank_status,
                "embedding_model": self.embedding_model, "reranker_model": self.reranker_model,
                "elapsed_seconds": round(time.monotonic() - started, 6), "warnings": list(self.warnings),
                "results": [{**self.docs[i], "matched_chunk": matched_chunks.get(i),
                             "fusion_score": fused[i], "rerank_score": rerank_scores.get(i)} for i in candidates[:int(limit)]]}
        if not diagnostic:
            return result
        def rank(items, value):
            return items.index(value)+1 if value in items else None
        dense_parents, dense_best = [], {}
        for position, hit in enumerate(dense_all, 1):
            chunk = self.dense_chunks[int(hit.id)]
            parent = chunk['parent']
            if parent not in dense_best:
                dense_parents.append(parent)
                dense_best[parent] = {'best_chunk_rank': position, 'score': float(hit.score), 'section': chunk['section']}
        by_id = {doc['id']: i for i, doc in enumerate(self.docs)}
        expected = []
        for identity in expected_ids:
            i = by_id.get(identity)
            allowed = i is not None
            matches_kind = allowed and i in eligible
            final_rank = rank(candidates, i)
            if not allowed:
                loss = 'out_of_snapshot'
            elif not matches_kind:
                loss = 'kind_mismatch'
            elif final_rank is not None and final_rank <= int(limit):
                loss = 'ok'
            elif i not in fused:
                loss = 'cut_at_dense_parent_cap' if i in dense_parents else 'not_in_any_list'
            elif i not in rrf_candidates:
                loss = 'cut_at_rrf'
            else:
                loss = 'rerank_below_limit'
            truncated = None
            if i in rerank_inputs and rerank_status == 'cross_encoder':
                tokenizer = getattr(_model(self.reranker_model, True), 'chunk_tokenizer', None)
                if tokenizer is not None:
                    truncated = len(tokenizer.encode(query, rerank_inputs[i]).ids) > 512
            expected.append({'id': identity, 'expected_allowed': allowed, 'expected_kind_match': matches_kind,
                'lexical': {'rank': rank(lexical, i), 'rank_uncapped': rank(lexical_all, i), 'score': scores.get(i)},
                'dense': {**dense_best.get(i, {}), 'parent_rank': rank(dense_parents, i),
                          'chunks_of_parent': sum(c['parent'] == i for c in self.dense_chunks)},
                'rrf': {'rank': rank(rrf_candidates, i), 'score': fused.get(i), 'in_candidates': i in rrf_candidates},
                'rerank': {'rank': rank(ranked_candidates, i), 'score': rerank_scores.get(i),
                           'input_source': 'identity' if allowed and self.docs[i]['kind'] == 'feature' else 'relevant_step' if allowed and self.docs[i]['kind'] == 'trajectory' else 'text_head',
                           'input_truncated': truncated},
                'exact': {'matched': i in exact}, 'final_rank': final_rank, 'first_loss_stage': loss})
        return {'result': result, 'expected': expected,
                'snapshot': {'access_sha256': sha256_json(self.access), 'chunk_identity': self.chunk_identity,
                             'documents': dict(Counter(d['kind'] for d in self.docs)), 'chunks': len(self.dense_chunks)},
                'config': configuration(), 'caps': {'lexical': 30, 'dense_parents': 30, 'rrf': 30, 'limit': int(limit)},
                'rrf_candidate_count': len(rrf_candidates)}

    def relations(self, document_id, *, limit=50, offset=0, direction="both"):
        if not 1 <= int(limit) <= 100 or int(offset) < 0 or direction not in ("both", "incoming", "outgoing"):
            raise ValueError("limit/offset/direction이 잘못됐다")
        edges = []
        for candidate in self.docs:
            row = candidate["definition"]
            if candidate['kind'] == 'trajectory':
                from framework.research_graph import trajectory_graph
                graph = trajectory_graph(candidate['id'], row)
                for node in graph['nodes']:
                    self.graph_nodes.setdefault(node['id'], node)
                edges.extend(graph['edges'])
            if candidate["kind"] == "feature":
                edges.extend({"source": candidate["id"], "relation": "depends_on", "target": f"data:{dependency}"}
                             for dependency in row.get("dependencies", []))
            if candidate["kind"] != "memory":
                continue
            edges.extend({"source": candidate["id"], "relation": "uses_feature", "target": f"feature:{name}"}
                         for name in sorted(_expression_features(row.get("entry_expression"))))
            context = row.get("execution_context") or {}
            if context.get("profile_sha256"):
                edges.append({"source": candidate["id"], "relation": "executed_with", "target": "execution:" + context["profile_sha256"]})
            parent = f"memory:{row['run']}/{row.get('parent_unit')}"
            if row.get("parent_unit") and parent in self.by_id:
                edges.append({"source": candidate["id"], "relation": "refined_from", "target": parent})
            exp = row.get("experience", {})
            edges.extend({"source": candidate["id"], "relation": "retrieved_for_refinement", "target": key}
                         for key in exp.get("retrieved_memory_ids", []) if key in self.by_id)
            for call in exp.get("calls", []):
                cid = "call:" + call["id"]
                self.graph_nodes[cid] = {"kind": "agent_call", "data": {**call, "run": row["run"]}}
                edges.append({"source": candidate["id"], "relation": "involved_call", "target": cid})
                for kind, names in (("model", [call["model"]]), ("tool", call["tools"])):
                    for name in names:
                        if name:
                            target = kind + ":" + name
                            self.graph_nodes[target] = {"kind": kind, "data": {"name": name}}
                            edges.append({"source": cid, "relation": "used_" + kind, "target": target})
                edges.extend({"source": cid, "relation": "consulted", "target": key}
                             for key in call["consulted"] if key in self.by_id)
        # 같은 구간을 여러 작업이 읽어도 관계는 하나다. 근거 이벤트는 모두 보존한다.
        unique = {}
        for edge in edges:
            key = tuple(edge[k] for k in ('source', 'relation', 'target'))
            item = unique.setdefault(key, {k: edge[k] for k in ('source', 'relation', 'target')})
            if edge.get('evidence_event'):
                item.setdefault('evidence_events', [])
                if edge['evidence_event'] not in item['evidence_events']:
                    item['evidence_events'].append(edge['evidence_event'])
        edges = list(unique.values())
        known = set(self.by_id) | {edge[key] for edge in edges for key in ("source", "target")}
        if document_id not in known:
            raise ValueError(f"접근권 안에 없는 관계 노드: {document_id}")
        matched = [edge for edge in edges if
                   (direction in ("both", "outgoing") and edge["source"] == document_id) or
                   (direction in ("both", "incoming") and edge["target"] == document_id)]
        matched.sort(key=lambda edge: (edge["source"], edge["relation"], edge["target"]))
        return {"id": document_id, "relations": matched[int(offset):int(offset)+int(limit)],
                "total": len(matched), "offset": int(offset), "limit": int(limit), "direction": direction,
                "boundary": "Recorded usage and calculation dependencies only; no causal market claims."}

    def related_experiments(self, feature_names, *, execution_context=None, outcome=None, limit=5, offset=0):
        if (not isinstance(feature_names, list) or not feature_names
                or any(not isinstance(name, str) or f"feature:{name}" not in self.by_id for name in feature_names)):
            raise ValueError("feature_names에는 접근 가능한 feature 이름이 필요하다")
        if outcome not in (None, "positive", "nonpositive") or not 1 <= int(limit) <= 10 or int(offset) < 0:
            raise ValueError("outcome/limit/offset이 잘못됐다")
        if execution_context is not None and (not isinstance(execution_context, dict) or not execution_context.get("profile_sha256")):
            raise ValueError("같은 실행 설정 조회에는 profile_sha256이 필요하다")
        results = []
        for doc in self.docs:
            if doc["kind"] != "memory":
                continue
            row = doc["definition"]
            if not set(feature_names) <= _expression_features(row.get("entry_expression")):
                continue
            actual = row.get("execution_context") or {}
            if execution_context is not None and any(actual.get(key) != value for key, value in execution_context.items()):
                continue
            positive = memory._total(row) > 0
            if outcome is not None and positive != (outcome == "positive"):
                continue
            results.append(doc)
        results.sort(key=lambda doc: doc["id"])
        return {"results": results[int(offset):int(offset) + int(limit)], "total": len(results),
                "offset": int(offset), "matched_features": feature_names,
                "execution_context": execution_context, "outcome": outcome,
                "boundary": "Validation outcomes only. Equal execution profiles do not imply equal dates or market conditions."}

    def get(self, document_id):
        if document_id not in self.by_id:
            # 관계 조회로 얻은 ID만 읽는다. ID를 경로로 해석하지 않는다.
            try:
                self.relations(document_id)
            except ValueError:
                pass
            node = self.graph_nodes.get(document_id)
            if node:
                return {'id': document_id, 'kind': node['kind'], 'definition': node['data']}
        if document_id not in self.by_id:
            raise ValueError(f"접근권 안에 없는 문서: {document_id}")
        return self.by_id[document_id]


def _expression_features(expression):
    names = set()
    if isinstance(expression, dict):
        if expression.get("op") == "primitive" and expression.get("primitive_id"):
            names.add(str(expression["primitive_id"]))
        for value in expression.values():
            names.update(_expression_features(value))
    elif isinstance(expression, list):
        for value in expression:
            names.update(_expression_features(value))
    return names


class ConditionalLookup:
    """한 transport 인스턴스의 읽기 전용 오류 사례 조회. 모델·dispatch를 호출하지 않는다."""
    def __init__(self, index):
        self.index = index
        self.settings = index.access.get('conditional_lookup') or {}
        self.errors_by_tool = Counter()
        self.fired = set()
        self.returned = set()
        self.used = 0

    @staticmethod
    def trigger(event, error_count):
        if event.get('no_book_access') and event['tool'] in ('get_book_episode', 'find_book_episodes'):
            return None
        if event.get('error'):
            expected = event.get('error_type') in ('ValueError', 'TypeError', 'KeyError', 'OSError', 'FileNotFoundError')
            if not expected:
                return None
            if (event['tool'] == 'get_book_episode' and event.get('allowed_book_id')
                    and event.get('error_type') in ('ValueError', 'OSError', 'FileNotFoundError')):
                return 'book_observation_error'
            if error_count >= 2:
                return 'repeated_tool_error'
        if event['tool'] == 'find_book_episodes' and event.get('partial_errors') and event.get('result_count') == 0:
            return 'book_observation_error'
        return None

    def observe(self, event):
        self.returned.update(event.get('document_ids', []))
        if event.get('error'):
            self.errors_by_tool[event['tool']] += 1
        trigger = self.trigger(event, self.errors_by_tool[event['tool']])
        if trigger is None:
            return None, None
        started = time.monotonic()
        log = {'trigger': trigger, 'status': 'no_match', 'document_ids': [], 'matched_event_ids': [],
               'analysis_included': self.settings.get('include_analysis', True), 'candidate_count': 0,
               'hint_characters': 0, 'scan_complete': True}
        key = (event['tool'], trigger)
        hint = None
        try:
            if key in self.fired or self.used >= self.settings.get('max_lookups', 2):
                log['status'] = 'budget_exhausted'
                return None, log
            self.fired.add(key)
            self.used += 1  # no_match / failure도 조회 예산을 쓴다.
            timeout = float(self.settings.get('soft_timeout_seconds', .5))
            if event.get('remaining_seconds') is not None and event['remaining_seconds'] < timeout:
                log['status'] = 'budget_exhausted'
                return None, log
            deadline = started + max(0., timeout)
            args = event.get('arguments') if isinstance(event.get('arguments'), Mapping) else {}
            candidates = []
            trajectory_count = 0
            for doc in self.index.docs:
                if doc['kind'] != 'trajectory':
                    continue
                trajectory_count += 1
                steps = doc['definition']['steps']
                matches = []
                for i, step in enumerate(steps):
                    if time.monotonic() >= deadline:
                        log.update(status='budget_exhausted', scan_complete=False)
                        return None, log
                    if step.get('tool') != event['tool'] or not (step.get('error') or
                            trigger == 'book_observation_error' and step.get('partial_errors')):
                        continue
                    previous_args = step.get('arguments') if isinstance(step.get('arguments'), Mapping) else {}
                    later_success = any(s.get('tool') == event['tool'] and not s.get('error')
                                        and not s.get('partial_errors') for s in steps[i+1:])
                    score = (step.get('error') == event.get('error') and bool(event.get('error')),
                             len(set(previous_args) & set(args)), later_success)
                    matches.append((score, i))
                if matches:
                    score, position = max(matches, key=lambda item: (item[0], -item[1]))
                    candidates.append((score, doc['id'], position, doc))
            log['candidate_count'] = len(candidates)
            if not trajectory_count:
                log['status'] = 'no_trajectories'
                return None, log
            candidates.sort(key=lambda item: (tuple(-int(v) for v in item[0]), item[1]))
            fresh = [item for item in candidates if item[1] not in self.returned]
            if not fresh:
                log['status'] = 'already_returned' if candidates else 'no_match'
                return None, log
            cases = []
            for _, identity, position, doc in fresh[:max(0, int(self.settings.get('max_cases', 2)))]:
                row = doc['definition']
                step = row['steps'][position]
                fields = ('position', 'event_id', 'tool', 'arguments', 'error', 'partial_errors')
                case = {'id': identity, 'run': row['run'], 'role': row['role'],
                        'matched_step': {k: step[k] for k in fields if k in step},
                        'following_steps': [{k: s[k] for k in fields if k in s} for s in
                            row['steps'][position+1:position+1+max(0, int(self.settings.get('max_following_steps', 3)))]],
                        'source_sha256': row['source']['sha256'],
                        'compatibility': {'profile': 'unknown', 'tool_contract': 'unknown'}}
                # B/C는 같은 크기 기준으로 사례를 고른 뒤 metadata만 projection한다.
                analysis = row.get('analysis') or {}
                case['analysis'] = {k: analysis[k] for k in ('repeated_error_groups', 'later_same_tool_successes') if k in analysis}
                cases.append(case)
            hint = {'trigger': trigger, 'cases': cases, 'use': 'procedure_only',
                    'boundary': 'Past public tool steps, not proof of a correct answer. Current contracts may differ. Keep the requested goal and allowed data. Inspect the full trajectory before reusing a procedure.'}
            cap = max(0, int(self.settings.get('max_hint_characters', 2000)))
            size = lambda: len(json.dumps(hint, ensure_ascii=False))
            while len(cases) > 1 and size() > cap:
                cases.pop()
            if cases and size() > cap:
                cases[0]['following_steps'] = []
                cases[0].pop('analysis', None)
            if cases and size() > cap:
                cases[0]['matched_step'].pop('arguments', None)
                cases[0]['truncated'] = True
            if not cases or size() > cap:
                log['status'] = 'payload_too_large'
                return None, log
            if time.monotonic() >= deadline:
                log.update(status='budget_exhausted', scan_complete=False)
                return None, log
            if not self.settings.get('include_analysis', True):
                for case in cases:
                    case.pop('analysis', None)
            log['analysis_included'] = any('analysis' in case for case in cases)
            log.update(status='attached', document_ids=[case['id'] for case in cases],
                       matched_event_ids=[case['matched_step'].get('event_id') for case in cases], hint_characters=size())
            self.returned.update(log['document_ids'])
            return hint, log
        except Exception as error:
            log.update(status='failed', error_type=type(error).__name__)
            return None, log
        finally:
            log['elapsed_seconds'] = time.monotonic() - started


def project_response(name, value, include_analysis):
    if include_analysis:
        return value
    result = copy.deepcopy(value)
    rows = result.get('results', []) if name == 'search_research' else [result] if name == 'get_research_document' else []
    for row in rows:
        if row.get('kind') == 'trajectory' and isinstance(row.get('definition'), dict):
            row['definition'].pop('analysis', None)
    return result


def tool_identity():
    from framework.config import sha256_file
    directory = Path(__file__).resolve().parent
    files = [directory / name for name in ('retrieval.py', 'book_episodes.py', 'ledger_tools.py', 'models.py')]
    files.append(directory.parent / 'research_graph.py')
    files.append(directory.parent / 'experience.py')
    return {'tool_schema_sha256': sha256_json(TOOLS + ledger_tools.TOOLS),
            'tool_code_sha256': sha256_json({str(path.relative_to(directory.parent)): sha256_file(path) for path in files})}


def complete_tool(index, lookup, name, arguments, value, record, *, started, remaining_seconds=None):
    """두 transport의 선택적 힌트·projection·측정을 같은 결과에 적용한다."""
    record['result_count'] = len(value['results']) if isinstance(value.get('results'), list) else None
    if name in ledger_tools.NAMES and 'error' not in record:
        scope = index.access['ledger_access']
        record['ledger_scope'] = {
            'strategy_id': value['strategy_id'], 'population': value['population'],
            'currency': value['currency'], 'dates': scope['dates'],
            'ledger_sha256': scope['current']['ledger_sha256'],
            'contract_id': scope['current'].get('ledger_contract_id'),
        }
        if name == 'compare_strategy_fills':
            record['ledger_scope']['previous_sha256'] = scope['previous']['ledger_sha256']
            record['ledger_scope']['previous_strategy_id'] = value['previous_strategy_id']
        # 호출 종료 시 실제 인용된 행만 작업 일지에 남긴다.
        record['ledger_rows'] = value['results']
    rows = value.get('results', []) if name == 'search_research' else [value] if name == 'get_research_document' else []
    record['full_trajectory_ids'] = [row['id'] for row in rows if row.get('kind') == 'trajectory' and 'definition' in row]
    book = index.access.get('book_access')
    episode_id = arguments.get('episode_id') if isinstance(arguments, Mapping) else None
    allowed = isinstance(episode_id, str) and any(e['episode_id'] == episode_id.removeprefix('book_episode:') for e in (book or {}).get('episodes', []))
    record['allowed_book_id'] = allowed if name == 'get_book_episode' else None
    if lookup is not None:
        event = {**record, 'tool': name, 'arguments': arguments, 'no_book_access': not book,
                 'remaining_seconds': remaining_seconds}
        hint, log = lookup.observe(event)
        if log:
            record['auto_lookup'] = log
        if hint:
            value = {**value, 'related_trajectories': hint}
    include = (index.access.get('conditional_lookup') or {}).get('include_analysis', True)
    value = project_response(name, value, include)
    if name == 'get_research_document' and value.get('kind') == 'trajectory':
        record['trajectory'] = value['definition']
    record['response_elapsed_seconds'] = time.monotonic() - started
    return value


TOOLS = [
    {"name": "search_research", "description": "Search allowed catalog definitions, past experiments or public Agent trajectories. limit is 1 through 10 (maximum 10). Cite returned IDs; relevance is not proof. No Test results are available.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "kind": {"type": "string", "enum": ["feature", "operator", "memory", "trajectory"]}, "limit": {"type": "integer", "minimum": 1, "maximum": 10}}, "required": ["query"], "additionalProperties": False}},
    {"name": "get_research_document", "description": "Get an exact document ID or graph node returned by relations, including full definitions, task steps, observed book windows or source provenance. IDs are never interpreted as filesystem paths.",
     "inputSchema": {"type": "object", "properties": {"document_id": {"type": "string"}}, "required": ["document_id"], "additionalProperties": False}},
]
TOOLS.extend([
    {"name": "get_research_relations", "description": "Follow recorded uses_feature, depends_on, executed_with, refined_from relations, including data: and execution: endpoints returned by earlier calls. Use offset/limit for pages. These are not causal market assertions.",
     "inputSchema": {"type": "object", "properties": {"document_id": {"type": "string"},
         "limit": {"type": "integer", "minimum": 1, "maximum": 100}, "offset": {"type": "integer", "minimum": 0},
         "direction": {"type": "string", "enum": ["both", "incoming", "outgoing"]}}, "required": ["document_id"], "additionalProperties": False}},
    {"name": "find_related_experiments", "description": "Find experiments using ALL named features, optionally with exactly matching known execution settings and positive/nonpositive validation outcomes. Missing execution settings never count as a match.",
     "inputSchema": {"type": "object", "properties": {
         "feature_names": {"type": "array", "items": {"type": "string"}, "minItems": 1},
         "execution_context": {"type": "object", "properties": {"profile_id": {"type": "string"}, "profile_sha256": {"type": "string"}}, "required": ["profile_sha256"], "additionalProperties": False},
         "outcome": {"type": "string", "enum": ["positive", "nonpositive"]},
         "limit": {"type": "integer", "minimum": 1, "maximum": 10}, "offset": {"type": "integer", "minimum": 0}},
         "required": ["feature_names"], "additionalProperties": False}},
])

TOOLS.extend([
    {"name": "find_book_episodes", "description": "Find allowed sampled Discovery book episodes by observed pre-decision imbalance change and separate diagnostic outcome. Optional reference_episode_id ranks other cases by numerical imbalance/spread change shapes, never by outcome. limit is 1 through 8 (maximum 8), not 10. Empty results do not imply no matching market episodes exist.",
     "inputSchema": {"type": "object", "properties": {
         "imbalance_direction": {"type": "string", "enum": ["increasing", "decreasing"]},
         "outcome": {"type": "string", "enum": ["positive", "nonpositive", "unfilled"]},
         "reference_episode_id": {"type": "string"},
         "limit": {"type": "integer", "minimum": 1, "maximum": 8}}, "additionalProperties": False}},
    {"name": "get_book_episode", "description": "Inspect one allowed episode's chronological pre-decision quote windows, sampled five-level book, raw source reference and separate Discovery outcome. Pass the episode_id field or the full book_episode:<ID> reference returned by search. Depth reductions do not prove cancellations or executions.",
     "inputSchema": {"type": "object", "properties": {"episode_id": {"type": "string"}}, "required": ["episode_id"], "additionalProperties": False}},
])

TOOLS.append({
    "name": "find_experiences",
    "description": "Filter prior frozen strategies by exact IDs, all features, changes, Validation outcome and parent delta. Model and tool must match the same call. Summary covers all matches, not just this page.",
    "inputSchema": {"type": "object", "properties": {
        **{key: {"type": "string"} for key in ("run", "strategy", "role", "model", "tool", "profile_sha256")},
        "feature_names": {"type": "array", "items": {"type": "string"}},
        "changed_field": {"type": "string", "enum": list(experience.CHANGE_FIELDS)},
        "outcome": {"type": "string", "enum": ["positive", "negative", "flat"]},
        "comparison": {"type": "string", "enum": ["improved", "worsened", "unchanged"]},
        "limit": {"type": "integer", "minimum": 1, "maximum": 10},
        "offset": {"type": "integer", "minimum": 0}}, "additionalProperties": False}})

for _tool in TOOLS + ledger_tools.TOOLS:
    _tool["annotations"] = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}


def available_tools(access):
    scope = access.get("ledger_access")
    if not scope:
        return TOOLS
    return TOOLS + [t for t in ledger_tools.TOOLS
                    if t["name"] != "compare_strategy_fills" or scope.get("previous")]


def dispatch(index, name, arguments):
    if name == "find_experiences":
        return experience.search(index.access.get("entries", []), **arguments)
    if name in ledger_tools.NAMES:
        scope = index.access.get("ledger_access")
        if not scope:
            raise ValueError("이 호출에는 허용된 Discovery 장부가 없다")
        if not hasattr(index, "ledger"):
            index.ledger = ledger_tools.Ledger(scope, index.access.get("book_access", {}).get("episodes", []))
        return index.ledger.query(name, arguments)
    if name in ("find_book_episodes", "get_book_episode"):
        from framework.agents import book_episodes
        access = index.access.get("book_access")
        if not access:
            raise ValueError("이 호출에는 허용된 Discovery 호가 구간이 없다")
        return (book_episodes.find(access, **arguments) if name == "find_book_episodes"
                else book_episodes.observe(access, **arguments))
    if name == "search_research":
        return index.search(**arguments)
    if name == "get_research_document":
        return index.get(**arguments)
    if name == "get_research_relations":
        return index.relations(**arguments)
    if name == "find_related_experiments":
        return index.related_experiments(**arguments)
    raise ValueError(f"모르는 tool: {name}")


def serve(access, call_log=None):
    index = ResearchIndex(access)
    lookup = ConditionalLookup(index) if (access.get('conditional_lookup') or {}).get('enabled') else None
    instance_id = uuid.uuid4().hex
    for line in sys.stdin:
        request = None
        try:
            request = json.loads(line)
            method = request.get("method")
            if method == "initialize":
                result = {"protocolVersion": request.get("params", {}).get("protocolVersion", "2025-03-26"), "capabilities": {"tools": {}}, "serverInfo": {"name": "research-retrieval", "version": "1.0"}}
            elif method == "tools/list":
                result = {"tools": available_tools(access)}
            elif method == "tools/call":
                params = request.get("params") or {}
                started = time.monotonic()
                try:
                    value = dispatch(index, params["name"], params.get("arguments") or {})
                    record = {"tool": params["name"], "arguments": params.get("arguments") or {}, "elapsed_seconds": time.monotonic() - started,
                              "document_ids": [row["id"] for row in value.get("results", [])] or ([value["id"]] if "id" in value else []),
                              "mode": value.get("mode"), "reranker": value.get("reranker"), "warnings": value.get("warnings", []),
                              "partial_errors": value.get("errors", [])}
                    if params["name"] == "get_book_episode":
                        record["book_episode"] = value
                except Exception as error:
                    value = {'error': str(error)}
                    record = {"tool": params.get("name"), "arguments": params.get("arguments"), "error": str(error),
                              'error_type': type(error).__name__, "elapsed_seconds": time.monotonic() - started}
                record['mcp_instance_id'] = instance_id
                value = complete_tool(index, lookup, params.get('name'), record.get('arguments'), value, record, started=started)
                if 'error' in record:
                    result = {'isError': True, 'content': [{'type': 'text', 'text': record['error']}]}
                    if value.get('related_trajectories'):
                        result['content'].append({'type': 'text', 'text': json.dumps({'related_trajectories': value['related_trajectories']}, ensure_ascii=False)})
                else:
                    result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}], "structuredContent": value}
                if call_log:
                    with Path(call_log).open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            elif method == "ping":
                result = {}
            else:
                continue
            if "id" in request:
                print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}, ensure_ascii=False), flush=True)
        except Exception as error:
            if isinstance(request, dict) and "id" in request:
                print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "error": {"code": -32602, "message": str(error)}}), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--access-manifest", type=Path)
    parser.add_argument("--prepare-models", action="store_true")
    parser.add_argument("--call-log", type=Path)
    args = parser.parse_args()
    if args.prepare_models:
        from huggingface_hub import hf_hub_download
        for model, revision in MODEL_REVISIONS.items():
            for filename in (ONNX_FILE, "tokenizer.json"):
                hf_hub_download(model, filename, revision=revision)
        print(json.dumps(configuration(), ensure_ascii=False))
        return
    if args.access_manifest is None:
        parser.error("--access-manifest 또는 --prepare-models가 필요하다")
    access = json.loads(args.access_manifest.read_text())
    if access.get("schema") != ACCESS_SCHEMA:
        raise ValueError("검색 접근권 형식이 다르다")
    serve(access, args.call_log)


def configuration():
    """실행 동일성에 포함하는 검색 설정. GPU/외부 서비스 설정은 사용하지 않는다."""
    return {"schema": ACCESS_SCHEMA,
            "embedding_model": os.environ.get("FRAMEWORK_EMBEDDING_MODEL", EMBEDDING_MODEL),
            "reranker_model": os.environ.get("FRAMEWORK_RERANKER_MODEL", RERANKER_MODEL),
            "candidate_limit": 30, "fusion": "rrf_60", "device": "cpu",
            "chunking": "fields_token112_overlap16.v1",
            "representation": "feature_identity_and_trajectory_steps.v2",
            "conditional_lookup": "structural_error_cases.v1",
            "model_revisions": MODEL_REVISIONS, "onnx_file": ONNX_FILE}


PROMPT_INSTRUCTIONS = """
# Research retrieval tools
You have read-only search_research and get_research_document tools over this call's snapshot.
Use get_research_relations to inspect dependencies and experiment links.
If this call has allowed book episodes, use find_book_episodes and get_book_episode to compare
chronological pre-decision book flows. They expose sampled Discovery cases only. Keep observed
quote changes separate from diagnostic outcomes and interpretations. Never infer cancellations
or executed order flow from book depth changes alone.
Use find_related_experiments to compare cases sharing features and known execution settings.
Use find_experiences for exact filters across runs. Distinguish positive Validation results
from improvements over the parent. Inspect memory IDs with get_research_document and trace
calls with get_research_relations. A returned reference does not establish influence or causality.
Search kind=trajectory for prior tool errors and recovery steps when relevant; inspect the full
returned trajectory before reusing its procedure. A completed task is not proof its answer was correct.
Its analysis reports repeated identical errors and later same-tool successes. Inspect the actual
arguments and results before reusing a later successful call; do not copy a failed call as a procedure.
Follow get_research_relations from a trajectory to its call, ordered steps, returned documents,
allowed observed book windows and source references. Use reference_episode_id to compare numerical
book-flow shapes within the sampled allowed cases, not text similarity or profitability.
Equal execution profiles do not imply equal dates, symbols, or market conditions.
Explain your final decision briefly with evidence IDs, alternatives and uncertainty; do not output private chain-of-thought.
Before composing an expression, search for relevant features, then get complete definitions for
features you use. Check observed ranges, units, dependencies and threshold_policy in those definitions.
The compact catalog keeps all feature names visible; search is not a restriction on which you may use.
If past experiments are available, search kind=memory with your specific hypothesis, and inspect
both relevant successes and failures. Cite exact returned document IDs in your rationale or mechanism.
Do not invent IDs. Retrieved validation outcomes are development evidence, never proof of OOS validity.
If a search is empty, try a different query or use exact feature:<name> lookup. Tool errors may be corrected;
never claim a definition or experiment was retrieved when it was not.
"""


if __name__ == "__main__":
    main()
