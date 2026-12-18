"""AI-R6 Knowledge Base tests (#66 sync, #67 retrieval, #68 citations/governance).

Integration tests use synthetic ZZQA items/documents on a real site DB and
the offline hashing embedder — no external embedding/vector services.
"""

import math
from unittest import TestCase
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from pharma_supply_chain.evaluation import _prepare_rag_fn, ensure_synthetic_items, load_dataset
from pharma_supply_chain.kb_vector import (
	HashingEmbedder,
	MariaDBVectorAdapter,
	QdrantVectorAdapter,
	cosine_similarity,
	effective_access_level,
	get_vector_adapter,
)
from pharma_supply_chain.kb_vector import (
	search_knowledge as kb_search_knowledge,
)
from pharma_supply_chain.knowledge_base import (
	answer_with_citations,
	ingest_uploaded_document,
	process_document,
	reindex_document,
	retire_document,
	review_document,
	search_knowledge,
	sync_item_document,
)
from pharma_supply_chain.setup import install_custom_fields
from pharma_supply_chain.tests.intake_helpers import create_test_file

SALES_USER = "r6_sales_user@example.com"
PARA_CODE = "ZZQA-KB-PARA"
IBU_CODE = "ZZQA-KB-IBU"


def _force_item(code, name, ingredient, strength="", dosage_form="", storage="", disabled=0):
	values = {
		"item_name": name,
		"pharma_active_ingredient": ingredient,
		"pharma_strength": strength,
		"pharma_dosage_form": dosage_form,
		"pharma_storage_condition": storage,
		"pharma_manufacturer_name": "ZZQA Labs",
		"pharma_registration_number": f"REG-{code}",
		"stock_uom": "Viên",
		"is_stock_item": 1,
		"disabled": disabled,
	}
	if frappe.db.exists("Item", code):
		frappe.db.set_value("Item", code, values, update_modified=False)
		return
	item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
	frappe.get_doc({"doctype": "Item", "item_code": code, "item_group": item_group, **values}).insert(
		ignore_permissions=True
	)


def _sync_embed_approve(code):
	docname = sync_item_document(code)
	process_document(docname)
	review_document(docname, "Approved", "KB test fixture approved.")
	return docname


def _chunk_names(docname):
	return frappe.get_all(
		"Pharma Knowledge Chunk",
		filters={"document": docname},
		pluck="name",
		order_by="chunk_index asc",
		limit=0,
	)


class _FakePoint:
	def __init__(self, chunk_id, score=0.9):
		self.payload = {"chunk": chunk_id}
		self.score = score


class _FakeQdrantClient:
	def __init__(self, points):
		self.points = points
		self.query_filter = "unset"
		self.upserted = []
		self.deleted = []

	def query_points(self, collection_name=None, query=None, limit=None, query_filter=None):
		self.query_filter = query_filter

		class _Response:
			pass

		response = _Response()
		response.points = self.points[:limit]
		return response

	def get_collection(self, name):
		return {"name": name}

	def create_collection(self, **kwargs):
		raise AssertionError("collection should already exist in fake")

	def upsert(self, collection_name=None, points=None):
		self.upserted = list(points or [])

	def delete(self, collection_name=None, points_selector=None):
		self.deleted.append(points_selector)


class _RaisingAdapter:
	name = "qdrant"

	def search(self, query, limit=5, roles=None):
		raise RuntimeError("qdrant down")


class TestHashingEmbedder(TestCase):
	def test_deterministic_unit_vectors(self):
		embedder = HashingEmbedder()
		first = embedder.embed("Paracetamol 500mg Tablet")
		second = embedder.embed("Paracetamol 500mg Tablet")
		self.assertEqual(first, second)
		self.assertAlmostEqual(math.sqrt(sum(v * v for v in first)), 1.0, places=6)
		self.assertAlmostEqual(cosine_similarity(first, second), 1.0, places=6)
		self.assertAlmostEqual(
			cosine_similarity(embedder.embed("paracetamol"), embedder.embed("paracetamol paracetamol")),
			1.0,
			places=6,
		)

	def test_factory_defaults_to_mariadb_adapter(self):
		self.assertEqual(get_vector_adapter().name, "mariadb")

	def test_effective_access_restricted_wins(self):
		self.assertEqual(effective_access_level("Internal", "Restricted"), "Restricted")
		self.assertEqual(effective_access_level("Restricted", "Internal"), "Restricted")
		self.assertEqual(effective_access_level("Internal", "Internal"), "Internal")

	def test_search_knowledge_empty_and_outage_return_no_results(self):
		with patch("pharma_supply_chain.kb_vector.get_vector_adapter", return_value=_RaisingAdapter()):
			self.assertEqual(kb_search_knowledge(""), [])
			self.assertEqual(kb_search_knowledge("   "), [])
			self.assertEqual(kb_search_knowledge("paracetamol"), [])


class TestKnowledgeBaseFlow(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		install_custom_fields()
		_force_item(
			PARA_CODE,
			"ZZQA KB Paracetamol 500mg Tablet",
			"zzqa-kb-paracetamol",
			strength="500mg",
			dosage_form="Tablet",
			storage="Ambient",
		)
		_force_item(
			IBU_CODE,
			"ZZQA KB Ibuprofen 400mg Capsule",
			"zzqa-kb-ibuprofen",
			strength="400mg",
			dosage_form="Capsule",
			storage="Ambient",
		)
		_force_item("ZZQA-KB-VERSION", "ZZQA KB Version Drug 10mg", "zzqa-kb-version", strength="10mg")
		_force_item("ZZQA-KB-DISABLED", "ZZQA KB Disabled Drug 5mg", "zzqa-kb-disabled", strength="5mg")
		if not frappe.db.exists("User", SALES_USER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": SALES_USER,
					"first_name": "r6_sales_user",
					"send_welcome_email": 0,
					"roles": [{"role": "Sales User"}],
				}
			).insert(ignore_permissions=True)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.stock_patches = [
			patch("pharma_supply_chain.knowledge_base.has_sellable_stock", return_value=True),
			patch("pharma_supply_chain.kb_vector.has_sellable_stock", return_value=True),
		]
		for stock_patch in self.stock_patches:
			stock_patch.start()
			self.addCleanup(stock_patch.stop)

	def test_sync_is_idempotent_and_version_bumps_on_change(self):
		docname = sync_item_document("ZZQA-KB-VERSION")
		first_chunks = _chunk_names(docname)
		self.assertTrue(first_chunks)
		again = sync_item_document("ZZQA-KB-VERSION")
		self.assertEqual(again, docname)
		self.assertEqual(_chunk_names(docname), first_chunks)
		doc = frappe.get_doc("Pharma Knowledge Document", docname)
		self.assertEqual(doc.version, 1)

		frappe.db.set_value("Item", "ZZQA-KB-VERSION", "item_name", "ZZQA KB Version Drug Forte 10mg")
		try:
			sync_item_document("ZZQA-KB-VERSION")
			doc.reload()
			self.assertEqual(doc.version, 2)
			contents = " ".join(
				row.content
				for row in frappe.get_all(
					"Pharma Knowledge Chunk", filters={"document": docname}, fields=["content"]
				)
			)
			self.assertIn("Forte", contents)
		finally:
			frappe.db.set_value("Item", "ZZQA-KB-VERSION", "item_name", "ZZQA KB Version Drug 10mg")

	def test_embed_retrieval_top1_and_citation(self):
		docname = _sync_embed_approve(PARA_CODE)
		_sync_embed_approve(IBU_CODE)
		results = search_knowledge("ZZQA KB Paracetamol 500mg Tablet", limit=3)
		self.assertTrue(results)
		self.assertEqual(results[0]["item_code"], PARA_CODE)
		citation = results[0]["citation"]
		doc = frappe.get_doc("Pharma Knowledge Document", docname)
		self.assertEqual(citation["document"], docname)
		self.assertEqual(citation["sha256"], doc.source_checksum)
		self.assertEqual(citation["version"], doc.version)

		answer = answer_with_citations("ZZQA KB Paracetamol 500mg dùng như thế nào?")
		self.assertTrue(answer["supported"], answer)
		self.assertIn("Paracetamol", answer["answer"])
		self.assertTrue(answer["citations"])

		unknown = answer_with_citations("zzqqxx nonexistenttoken98765")
		self.assertFalse(unknown["supported"])
		self.assertIsNone(unknown["answer"])
		self.assertEqual(unknown["citations"], [])

	def test_restricted_document_hidden_from_sales_user(self):
		docname = _sync_embed_approve(PARA_CODE)
		frappe.db.set_value("Pharma Knowledge Document", docname, "access_level", "Restricted")
		try:
			frappe.set_user(SALES_USER)
			results = search_knowledge("ZZQA KB Paracetamol 500mg Tablet", limit=5)
			self.assertNotIn(PARA_CODE, [row["item_code"] for row in results])
		finally:
			frappe.set_user("Administrator")
			frappe.db.set_value("Pharma Knowledge Document", docname, "access_level", "Internal")
		results = search_knowledge("ZZQA KB Paracetamol 500mg Tablet", limit=5)
		self.assertEqual(results[0]["item_code"], PARA_CODE)

	def test_qdrant_and_mariadb_share_effective_access_policy(self):
		# Document Restricted + chunk Internal must hide the chunk from
		# non-pharmacist roles on BOTH backends (#113 regression).
		docname = _sync_embed_approve(PARA_CODE)
		chunk_id = frappe.db.get_value(
			"Pharma Knowledge Chunk",
			{"document": docname, "status": "Embedded"},
			"name",
			order_by="chunk_index asc",
		)
		self.assertEqual(
			frappe.db.get_value("Pharma Knowledge Chunk", chunk_id, "access_level") or "Internal",
			"Internal",
		)
		frappe.db.set_value("Pharma Knowledge Document", docname, "access_level", "Restricted")
		try:
			fake = _FakeQdrantClient([_FakePoint(chunk_id)])
			qdrant = QdrantVectorAdapter(url="http://fake-qdrant")
			qdrant._client = lambda: fake
			for roles, visible in (
				(["Sales User"], False),
				(["Pharma Pharmacist"], True),
				(["System Manager"], True),
			):
				qdrant_ids = [
					row["chunk_id"]
					for row in qdrant.search("ZZQA KB Paracetamol 500mg Tablet", limit=5, roles=roles)
				]
				mariadb_ids = [
					row["chunk_id"]
					for row in MariaDBVectorAdapter().search(
						"ZZQA KB Paracetamol 500mg Tablet", limit=5, roles=roles
					)
					if row["chunk_id"] == chunk_id
				]
				self.assertEqual(chunk_id in qdrant_ids, visible, roles)
				self.assertEqual(chunk_id in mariadb_ids, visible, roles)
		finally:
			frappe.db.set_value("Pharma Knowledge Document", docname, "access_level", "Internal")

	def test_qdrant_upsert_payload_uses_effective_access(self):
		# Stub qdrant_client.models so the payload contract is exercised
		# even where the real client library is not installed.
		import sys
		import types

		class _PointStruct:
			def __init__(self, id=None, vector=None, payload=None):
				self.id = id
				self.vector = vector
				self.payload = payload

		class _VectorParams:
			def __init__(self, size=None, distance=None):
				self.size = size
				self.distance = distance

		class _Distance:
			COSINE = "Cosine"

		models = types.ModuleType("qdrant_client.models")
		models.PointStruct = _PointStruct
		models.VectorParams = _VectorParams
		models.Distance = _Distance
		client_module = types.ModuleType("qdrant_client")
		client_module.models = models
		docname = _sync_embed_approve(PARA_CODE)
		chunk = frappe.get_doc(
			"Pharma Knowledge Chunk",
			frappe.db.get_value(
				"Pharma Knowledge Chunk",
				{"document": docname, "status": "Embedded"},
				"name",
				order_by="chunk_index asc",
			),
		)
		fake = _FakeQdrantClient([])
		qdrant = QdrantVectorAdapter(url="http://fake-qdrant")
		qdrant._client = lambda: fake
		with patch.dict(
			sys.modules,
			{"qdrant_client": client_module, "qdrant_client.models": models},
		):
			count = qdrant.upsert_chunks(
				[
					{
						"name": chunk.name,
						"document": docname,
						"item_code": PARA_CODE,
						"chunk_index": chunk.chunk_index,
						"chunk_access_level": "Internal",
						"document_access_level": "Restricted",
						"document_status": "Approved",
						"source_type": "Site Item",
						"version": 1,
						"vector": HashingEmbedder().embed(chunk.content or ""),
					}
				]
			)
		self.assertEqual(count, 1)
		point = fake.upserted[0]
		self.assertEqual(str(point.id), QdrantVectorAdapter.point_id(chunk.name))
		self.assertEqual(point.payload["chunk"], chunk.name)
		self.assertEqual(point.payload["status"], "Embedded")
		self.assertEqual(point.payload["access_level"], "Restricted")
		self.assertEqual(point.payload["document_status"], "Approved")

	def test_stale_chunk_and_retired_document_are_excluded(self):
		docname = _sync_embed_approve(PARA_CODE)
		chunk_id = frappe.db.get_value(
			"Pharma Knowledge Chunk",
			{"document": docname, "status": "Embedded"},
			"name",
			order_by="chunk_index asc",
		)
		frappe.db.set_value("Pharma Knowledge Chunk", chunk_id, "status", "Stale")
		try:
			results = search_knowledge("ZZQA KB Paracetamol 500mg Tablet", limit=5)
			self.assertNotIn(chunk_id, [row["chunk_id"] for row in results])
		finally:
			frappe.db.set_value("Pharma Knowledge Chunk", chunk_id, "status", "Embedded")

		ibu_doc = _sync_embed_approve(IBU_CODE)
		retire_document(ibu_doc, "test retire")
		results = search_knowledge("ZZQA KB Ibuprofen 400mg Capsule", limit=5)
		self.assertNotIn(IBU_CODE, [row["item_code"] for row in results])
		_sync_embed_approve(IBU_CODE)

	def test_disabled_item_retires_its_chunks(self):
		docname = _sync_embed_approve("ZZQA-KB-DISABLED")
		frappe.db.set_value("Item", "ZZQA-KB-DISABLED", "disabled", 1)
		try:
			sync_item_document("ZZQA-KB-DISABLED")
			doc = frappe.get_doc("Pharma Knowledge Document", docname)
			self.assertEqual(doc.status, "Retired")
			statuses = {
				row.status
				for row in frappe.get_all(
					"Pharma Knowledge Chunk", filters={"document": docname}, fields=["status"]
				)
			}
			self.assertEqual(statuses, {"Retired"})
		finally:
			frappe.db.set_value("Item", "ZZQA-KB-DISABLED", "disabled", 0)

	def test_out_of_stock_item_is_retired_and_reindexed_when_stock_returns(self):
		docname = _sync_embed_approve(PARA_CODE)
		with (
			patch("pharma_supply_chain.knowledge_base.has_sellable_stock", return_value=False),
			patch("pharma_supply_chain.kb_vector.has_sellable_stock", return_value=False),
		):
			self.assertNotIn(
				PARA_CODE,
				[
					row["item_code"]
					for row in search_knowledge("ZZQA KB Paracetamol 500mg Tablet", limit=5)
				],
			)
			self.assertEqual(sync_item_document(PARA_CODE), docname)
			self.assertEqual(
				frappe.db.get_value("Pharma Knowledge Document", docname, "status"), "Retired"
			)

		self.assertEqual(sync_item_document(PARA_CODE), docname)
		self.assertEqual(
			frappe.db.get_value("Pharma Knowledge Document", docname, "status"), "Chunked"
		)
		self.assertTrue(
			all(
				row.status == "Pending"
				for row in frappe.get_all(
					"Pharma Knowledge Chunk",
					filters={"document": docname},
					fields=["status"],
				)
			)
		)

	def test_stock_changes_enqueue_item_sync_after_commit(self):
		from pharma_supply_chain.knowledge_base import enqueue_stock_item_sync

		with patch("pharma_supply_chain.knowledge_base.frappe.enqueue") as enqueue:
			enqueue_stock_item_sync(frappe._dict(item_code=PARA_CODE))

		enqueue.assert_called_once_with(
			"pharma_supply_chain.knowledge_base.sync_item_document",
			queue="default",
			timeout=300,
			enqueue_after_commit=True,
			item_code=PARA_CODE,
		)

	def test_uploaded_document_governance_and_grounded_answer(self):
		file_doc = create_test_file(
			filename="zzqa_kb_note.txt",
			content="ZZQA KB note: bảo quản thuốc mẫu ở nhiệt độ phòng từ 15 đến 30 độ C.\n\nUống sau ăn với nhiều nước.".encode(),
		)
		ingested = ingest_uploaded_document(
			title="ZZQA KB Storage Note",
			file_name=file_doc.name,
			publisher="ZZQA Publisher",
			license="Internal use",
			access_level="Internal",
		)
		docname = ingested["name"]
		self.assertEqual(ingested["source_type"], "Uploaded Document")
		process_document(docname)
		results = search_knowledge("ZZQA KB bảo quản thuốc mẫu nhiệt độ phòng", limit=5)
		self.assertNotIn(docname, [row["document"] for row in results])

		with self.assertRaises(frappe.ValidationError):
			review_document(docname, "Approved", "")
		review_document(docname, "Approved", "Đã rà soát nội dung.")
		results = search_knowledge("ZZQA KB bảo quản thuốc mẫu nhiệt độ phòng", limit=5)
		self.assertIn(docname, [row["document"] for row in results])
		with patch("pharma_supply_chain.kb_vector.has_sellable_stock", return_value=False):
			results = search_knowledge("ZZQA KB bảo quản thuốc mẫu nhiệt độ phòng", limit=5)
			self.assertIn(docname, [row["document"] for row in results])

		answer = answer_with_citations("bảo quản thuốc mẫu ở nhiệt độ nào?")
		self.assertTrue(answer["supported"], answer)
		self.assertTrue(any(c["document"] == docname for c in answer["citations"]))

		doc = frappe.get_doc("Pharma Knowledge Document", docname)
		doc.title = "Changed after approval"
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

	def test_reindex_rebuilds_embeddings_from_content(self):
		docname = _sync_embed_approve(PARA_CODE)
		chunk_id = frappe.db.get_value(
			"Pharma Knowledge Chunk",
			{"document": docname, "status": "Embedded"},
			"name",
			order_by="chunk_index asc",
		)
		frappe.db.set_value("Pharma Knowledge Chunk", chunk_id, "embedding_json", None)
		reindex_document(docname)
		self.assertTrue(frappe.db.get_value("Pharma Knowledge Chunk", chunk_id, "embedding_json"))
		results = search_knowledge("ZZQA KB Paracetamol 500mg Tablet", limit=1)
		self.assertEqual(results[0]["item_code"], PARA_CODE)

	def test_golden_rag_cases_top1(self):
		dataset = load_dataset()
		codes = ensure_synthetic_items(dataset)
		rag_fn = _prepare_rag_fn(codes)
		self.assertIsNotNone(rag_fn)
		for case in dataset["cases"]:
			if case["category"] != "rag":
				continue
			self.assertEqual(
				rag_fn(case),
				case["expected_source_item_code"],
				f"{case['id']} top-1 mismatch",
			)
