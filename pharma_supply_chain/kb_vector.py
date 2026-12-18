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
import inspect
import json
import math
import re
import unicodedata
import uuid

import frappe
from frappe.utils import cint

from pharma_supply_chain.inventory_availability import has_sellable_stock

EMBEDDING_DIM = 256
EMBEDDING_MODEL = "pharma-hashing-256-v1"
_CANDIDATE_SCAN_LIMIT = 1000
_MAX_QUERY_CHARS = 2000
_MAX_LIMIT = 20
RESTRICTED_ROLES = {"Pharma Pharmacist", "System Manager"}


def effective_access_level(chunk_access_level, document_access_level):
	"""Restricted wins: either level restricted means restricted (#113)."""
	if "Restricted" in {(chunk_access_level or ""), (document_access_level or "")}:
		return "Restricted"
	return "Internal"


def _bound_limit(limit):
	return min(max(cint(limit) or 5, 1), _MAX_LIMIT)


def _bound_query(query):
	text = str(query or "").strip()
	if not text:
		return ""
	return text[:_MAX_QUERY_CHARS]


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
				fields=[
					"name",
					"title",
					"status",
					"access_level",
					"version",
					"source_checksum",
					"item_code",
					"source_type",
				],
				limit=0,
			)
			or []
		)
		return {row.name: row for row in rows if (row.status or "") == "Approved"}

	def search(self, query, limit=5, roles=None):
		query = _bound_query(query)
		if not query:
			return []
		limit = _bound_limit(limit)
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
			effective_access = effective_access_level(chunk.access_level, document.access_level)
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
					"source_type": document.source_type,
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
		return results[:limit]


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
		timeout = min(max(cint(frappe.conf.get("kb_qdrant_timeout")) or 5, 1), 30)
		try:
			return QdrantClient(url=self.url, timeout=timeout)
		except TypeError:
			return QdrantClient(url=self.url)

	def embed(self, text):
		return self.embedder.embed(text)

	@staticmethod
	def point_id(chunk_name):
		return str(uuid.uuid5(uuid.NAMESPACE_URL, f"pharma-kb-chunk:{chunk_name}"))

	def _payload_filter(self, roles):
		"""Defense-in-depth Qdrant filter; MariaDB re-check stays authoritative."""
		try:
			from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue
		except Exception:
			return None
		conditions = [FieldCondition(key="status", match=MatchValue(value="Embedded"))]
		if not RESTRICTED_ROLES.intersection(roles or []):
			conditions.append(FieldCondition(key="access_level", match=MatchAny(any=["Internal"])))
		return Filter(must=conditions)

	def _query_points(self, client, query_vector, limit, qfilter):
		if hasattr(client, "query_points"):
			method = client.query_points
			params = inspect.signature(method).parameters
			kwargs = {"collection_name": self.collection, "query": query_vector, "limit": limit}
			if qfilter is not None and "query_filter" in params:
				kwargs["query_filter"] = qfilter
			response = method(**kwargs)
			return list(getattr(response, "points", []) or [])
		if hasattr(client, "search"):
			method = client.search
			params = inspect.signature(method).parameters
			kwargs = {
				"collection_name": self.collection,
				"query_vector": query_vector,
				"limit": limit,
			}
			if qfilter is not None:
				if "query_filter" in params:
					kwargs["query_filter"] = qfilter
				elif "filter" in params:
					kwargs["filter"] = qfilter
			return list(method(**kwargs) or [])
		return []

	def upsert_chunks(self, rows):
		"""Upsert Embedded chunks with effective-access payload (#113)."""
		rows = [row for row in rows or [] if row.get("name") and row.get("vector")]
		if not rows:
			return 0
		try:
			from qdrant_client.models import Distance, PointStruct, VectorParams
		except ImportError as exc:
			raise RuntimeError("qdrant-client is not installed.") from exc
		client = self._client()
		try:
			client.get_collection(self.collection)
		except Exception:
			client.create_collection(
				collection_name=self.collection,
				vectors_config=VectorParams(size=EMBEDDING_DIM, distance=Distance.COSINE),
			)
		points = [
			PointStruct(
				id=self.point_id(row["name"]),
				vector=row["vector"],
				payload={
					"chunk": row["name"],
					"document": row.get("document"),
					"item_code": row.get("item_code"),
					"chunk_index": cint(row.get("chunk_index")),
					"source_type": row.get("source_type"),
					"document_status": row.get("document_status"),
					"status": "Embedded",
					"access_level": effective_access_level(
						row.get("chunk_access_level"), row.get("document_access_level")
					),
					"chunk_access_level": row.get("chunk_access_level") or "Internal",
					"document_access_level": row.get("document_access_level") or "Internal",
					"version": cint(row.get("version")),
				},
			)
			for row in rows
		]
		client.upsert(collection_name=self.collection, points=points)
		return len(points)

	def delete_chunks(self, chunk_names):
		names = [name for name in chunk_names or [] if name]
		if not names:
			return 0
		client = self._client()
		ids = [self.point_id(name) for name in names]
		try:
			from qdrant_client.models import PointIdsList

			selector = PointIdsList(points=ids)
		except Exception:
			selector = ids
		client.delete(collection_name=self.collection, points_selector=selector)
		return len(ids)

	def search(self, query, limit=5, roles=None):
		# Payload filters are defense-in-depth only; approval and effective
		# access (document + chunk) are re-checked authoritatively in
		# MariaDB below, identical to the MariaDB adapter (#113).
		query = _bound_query(query)
		if not query:
			return []
		limit = _bound_limit(limit)
		roles = roles if roles is not None else frappe.get_roles()
		client = self._client()
		query_vector = self.embed(query)
		points = self._query_points(client, query_vector, limit * 4, self._payload_filter(roles))
		chunk_ids = []
		for point in points:
			payload = getattr(point, "payload", None) or {}
			chunk_id = payload.get("chunk")
			if chunk_id:
				chunk_ids.append((chunk_id, float(getattr(point, "score", 0.0) or 0.0)))
		if not chunk_ids:
			return []
		chunk_rows = (
			frappe.get_all(
				"Pharma Knowledge Chunk",
				filters={
					"name": ["in", [item[0] for item in chunk_ids]],
					"status": "Embedded",
				},
				fields=[
					"name",
					"document",
					"item_code",
					"chunk_index",
					"heading",
					"content",
					"access_level",
				],
				limit=0,
			)
			or []
		)
		chunks_by_id = {row.name: row for row in chunk_rows}
		allowed = self._approved_documents({row.document for row in chunk_rows})
		results = []
		for chunk_id, score in chunk_ids:
			row = chunks_by_id.get(chunk_id)
			if not row or row.document not in allowed:
				continue
			document = allowed[row.document]
			effective_access = effective_access_level(row.access_level, document.access_level)
			if not role_can_access(effective_access, roles):
				continue
			results.append(
				{
					"score": round(score, 4),
					"chunk_id": chunk_id,
					"document": row.document,
					"document_title": document.title,
					"source_type": document.source_type,
					"item_code": row.item_code or document.item_code,
					"chunk_index": cint(row.chunk_index),
					"heading": row.heading,
					"snippet": (row.content or "")[:500],
					"citation": {
						"document": row.document,
						"title": document.title,
						"chunk": chunk_id,
						"chunk_index": cint(row.chunk_index),
						"item_code": row.item_code or document.item_code,
						"version": cint(document.version),
						"sha256": document.source_checksum,
					},
				}
			)
		results.sort(key=_result_sort_key)
		return results[:limit]

	# Reuse the MariaDB approval lookup for defense-in-depth filtering.
	_approved_documents = MariaDBVectorAdapter._approved_documents


def get_vector_adapter():
	backend = (frappe.conf.get("kb_vector_backend") or "mariadb").strip().lower()
	if backend == "qdrant":
		try:
			import qdrant_client

			if not frappe.conf.get("kb_qdrant_url"):
				raise RuntimeError("kb_qdrant_url is not configured")
			return QdrantVectorAdapter()
		except Exception:
			frappe.logger("pharma_kb").warning(
				"Qdrant backend requested but unavailable; falling back to MariaDB adapter."
			)
	return MariaDBVectorAdapter()


def search_knowledge(query, limit=5, roles=None):
	"""Search Approved, Embedded, access-permitted chunks (never stale/retired).

	Bounded and fail-safe (#113): empty/over-long queries and backend
	outages return no results instead of breaking deterministic flows.
	The query text itself is never logged.
	"""
	query = _bound_query(query)
	if not query:
		return []
	try:
		limit = _bound_limit(limit)
		results = get_vector_adapter().search(
			query, limit=min(limit * 4, _MAX_LIMIT), roles=roles
		)
		filtered = []
		for result in results:
			if result.get("source_type") == "Site Item":
				try:
					if not has_sellable_stock(result.get("item_code")):
						continue
				except Exception as exc:
					frappe.logger("pharma_kb").warning(
						"Knowledge stock check unavailable (error_type=%s)", type(exc).__name__
					)
					continue
			filtered.append(result)
			if len(filtered) >= limit:
				break
		return filtered
	except Exception as exc:
		frappe.logger("pharma_kb").warning(
			"Knowledge retrieval unavailable (error_type=%s)", type(exc).__name__
		)
		return []
