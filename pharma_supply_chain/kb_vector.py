"""Vector adapters and retrieval for the Knowledge Base (AI-R6.2, #67).

Provider abstraction with two backends:

- ``MariaDBVectorAdapter`` (default): embeddings are stored as JSON in
  ``Pharma Knowledge Chunk.embedding_json`` and searched in Python with
  cosine similarity. The index is fully rebuildable from MariaDB chunk
  content (``knowledge_base.reindex_document``).
- ``QdrantVectorAdapter``: used only when ``kb_vector_backend = "qdrant"``
  in site config *and* ``qdrant-client`` is installed; otherwise the
  factory falls back to MariaDB with a logged warning.

Retrieval only ever returns chunks that are Embedded, belong to an
Approved document, are not stale/retired, and pass the caller's access
level (Restricted requires Pharma Pharmacist / System Manager).
"""

import hashlib
import json
import math
import re
import unicodedata

import frappe
from frappe.utils import cint

EMBEDDING_DIM = 256
EMBEDDING_MODEL = "pharma-hashing-256-v1"
_CANDIDATE_SCAN_LIMIT = 1000
RESTRICTED_ROLES = {"Pharma Pharmacist", "System Manager"}


def tokenize(text):
	normalized = unicodedata.normalize("NFKD", str(text or ""))
	normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
	normalized = normalized.replace("đ", "d").replace("Đ", "D").casefold()
	return re.findall(r"[a-z0-9]+", normalized)


class HashingEmbedder:
	"""Deterministic offline embedder: signed token hashing + L2 normalization."""

	model_name = EMBEDDING_MODEL
	dim = EMBEDDING_DIM

	def embed(self, text):
		vector = [0.0] * self.dim
		for token in tokenize(text):
			digest = hashlib.md5(token.encode("utf-8")).digest()
			index = int.from_bytes(digest[:4], "little") % self.dim
			sign = 1.0 if digest[4] % 2 == 0 else -1.0
			vector[index] += sign
		norm = math.sqrt(sum(value * value for value in vector))
		if norm == 0:
			return vector
		return [value / norm for value in vector]

	def embed_batch(self, texts):
		return [self.embed(text) for text in texts]


def cosine_similarity(left, right):
	if not left or not right or len(left) != len(right):
		return 0.0
	dot = sum(a * b for a, b in zip(left, right, strict=True))
	left_norm = math.sqrt(sum(a * a for a in left))
	right_norm = math.sqrt(sum(b * b for b in right))
	if left_norm == 0 or right_norm == 0:
		return 0.0
	return dot / (left_norm * right_norm)


def role_can_access(access_level, roles):
	if (access_level or "Internal") == "Restricted":
		return bool(RESTRICTED_ROLES.intersection(roles or []))
	return True


def _result_sort_key(row):
	# Stable sort keeps creation order for tied scores (candidates are
	# loaded in creation order), avoiding random chunk-name tie-breaks.
	return (-row["score"],)


class MariaDBVectorAdapter:
	"""Default backend: vectors in MariaDB chunk rows, cosine search in Python."""

	name = "mariadb"
	model_name = EMBEDDING_MODEL

	def __init__(self):
		self.embedder = HashingEmbedder()

	def embed(self, text):
		return self.embedder.embed(text)

	def _approved_documents(self, docnames):
		if not docnames:
			return {}
		rows = (
			frappe.get_all(
				"Pharma Knowledge Document",
				filters={"name": ["in", sorted(docnames)]},
				fields=["name", "title", "status", "access_level", "version", "source_checksum", "item_code"],
				limit=0,
			)
			or []
		)
		return {row.name: row for row in rows if (row.status or "") == "Approved"}

	def search(self, query, limit=5, roles=None):
		roles = roles if roles is not None else frappe.get_roles()
		query_vector = self.embed(query)
		chunks = (
			frappe.get_all(
				"Pharma Knowledge Chunk",
				filters={"status": "Embedded"},
				fields=[
					"name",
					"document",
					"item_code",
					"chunk_index",
					"heading",
					"content",
					"access_level",
					"embedding_json",
				],
				limit=_CANDIDATE_SCAN_LIMIT,
				order_by="creation asc",
			)
			or []
		)
		documents = self._approved_documents({row.document for row in chunks})
		results = []
		for chunk in chunks:
			document = documents.get(chunk.document)
			if not document:
				continue
			effective_access = (
				"Restricted"
				if "Restricted" in {(chunk.access_level or ""), (document.access_level or "")}
				else "Internal"
			)
			if not role_can_access(effective_access, roles):
				continue
			try:
				vector = json.loads(chunk.embedding_json or "[]")
			except (TypeError, ValueError):
				continue
			score = cosine_similarity(query_vector, vector)
			results.append(
				{
					"score": round(score, 4),
					"chunk_id": chunk.name,
					"document": chunk.document,
					"document_title": document.title,
					"item_code": chunk.item_code or document.item_code,
					"chunk_index": cint(chunk.chunk_index),
					"heading": chunk.heading,
					"snippet": (chunk.content or "")[:500],
					"citation": {
						"document": chunk.document,
						"title": document.title,
						"chunk": chunk.name,
						"chunk_index": cint(chunk.chunk_index),
						"item_code": chunk.item_code or document.item_code,
						"version": cint(document.version),
						"sha256": document.source_checksum,
					},
				}
			)
		results.sort(key=_result_sort_key)
		return results[: max(cint(limit) or 5, 1)]


class QdrantVectorAdapter:
	"""Optional Qdrant backend; requires qdrant-client + kb_qdrant_url config."""

	name = "qdrant"
	model_name = EMBEDDING_MODEL

	def __init__(self, url=None, collection="pharma_knowledge_chunks"):
		self.url = url or frappe.conf.get("kb_qdrant_url")
		self.collection = collection
		self.embedder = HashingEmbedder()

	def _client(self):
		try:
			from qdrant_client import QdrantClient
		except ImportError as exc:
			raise RuntimeError(
				"qdrant-client is not installed; install it or use the MariaDB adapter."
			) from exc
		if not self.url:
			raise RuntimeError("kb_qdrant_url is not configured for the Qdrant adapter.")
		return QdrantClient(url=self.url)

	def embed(self, text):
		return self.embedder.embed(text)

	def search(self, query, limit=5, roles=None):
		# Point shape is validated by the qdrant-client library at runtime;
		# payload access/status filters are re-checked in MariaDB below by
		# re-resolving document approval (defense in depth).
		client = self._client()
		query_vector = self.embed(query)
		points = []
		if hasattr(client, "query_points"):
			response = client.query_points(
				collection_name=self.collection,
				query=query_vector,
				limit=max(cint(limit) or 5, 1) * 4,
			)
			points = list(getattr(response, "points", []) or [])
		elif hasattr(client, "search"):
			points = list(
				client.search(
					collection_name=self.collection,
					query_vector=query_vector,
					limit=max(cint(limit) or 5, 1) * 4,
				)
				or []
			)
		roles = roles if roles is not None else frappe.get_roles()
		chunk_ids = []
		for point in points:
			payload = getattr(point, "payload", None) or {}
			chunk_id = payload.get("chunk")
			if chunk_id:
				chunk_ids.append((chunk_id, float(getattr(point, "score", 0.0) or 0.0)))
		if not chunk_ids:
			return []
		documents = self._approved_documents(
			{
				row.name
				for row in (
					frappe.get_all(
						"Pharma Knowledge Chunk",
						filters={"name": ["in", [item[0] for item in chunk_ids]]},
						fields=["document"],
						limit=0,
					)
					or []
				)
			}
		)
		allowed = self._approved_documents(set(documents))
		results = []
		for chunk_id, score in chunk_ids:
			rows = (
				frappe.get_all(
					"Pharma Knowledge Chunk",
					filters={"name": chunk_id, "status": "Embedded"},
					fields=[
						"name",
						"document",
						"item_code",
						"chunk_index",
						"heading",
						"content",
						"access_level",
					],
					limit=1,
				)
				or []
			)
			if not rows or rows[0].document not in allowed:
				continue
			if not role_can_access(rows[0].access_level, roles):
				continue
			document = allowed[rows[0].document]
			results.append(
				{
					"score": round(score, 4),
					"chunk_id": chunk_id,
					"document": rows[0].document,
					"document_title": document.title,
					"item_code": rows[0].item_code or document.item_code,
					"chunk_index": cint(rows[0].chunk_index),
					"heading": rows[0].heading,
					"snippet": (rows[0].content or "")[:500],
					"citation": {
						"document": rows[0].document,
						"title": document.title,
						"chunk": chunk_id,
						"chunk_index": cint(rows[0].chunk_index),
						"item_code": rows[0].item_code or document.item_code,
						"version": cint(document.version),
						"sha256": document.source_checksum,
					},
				}
			)
		results.sort(key=_result_sort_key)
		return results[: max(cint(limit) or 5, 1)]

	# Reuse the MariaDB approval lookup for defense-in-depth filtering.
	_approved_documents = MariaDBVectorAdapter._approved_documents


def get_vector_adapter():
	backend = (frappe.conf.get("kb_vector_backend") or "mariadb").strip().lower()
	if backend == "qdrant":
		try:
			import qdrant_client

			return QdrantVectorAdapter()
		except Exception:
			frappe.logger("pharma_kb").warning(
				"Qdrant backend requested but qdrant-client unavailable; falling back to MariaDB adapter."
			)
	return MariaDBVectorAdapter()


def search_knowledge(query, limit=5, roles=None):
	"""Search Approved, Embedded, access-permitted chunks (never stale/retired)."""
	return get_vector_adapter().search(query, limit=limit, roles=roles)
