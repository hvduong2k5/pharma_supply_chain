"""Knowledge Base sync, ingestion, embedding and grounded answers (AI-R6, #66-#68).

Site Item documents are snapshots of catalog data owned by this site;
uploaded documents are private files governed by metadata and review.
Sync is idempotent by SHA-256 checksum: unchanged sources keep their
chunks, changed sources rebuild chunks and return to Pending/Chunked
until re-embedded and (re-)approved. Disabled or out-of-stock Items
retire their chunks.
"""

import hashlib
import io
import json
import os

import frappe
from frappe import _
from frappe.utils import cint

from pharma_supply_chain.api.prescription_ai import _safe_site_file_path
from pharma_supply_chain.intake import bind_private_file_to_doc
from pharma_supply_chain.inventory_availability import has_sellable_stock
from pharma_supply_chain.kb_vector import get_vector_adapter, search_knowledge

REVIEW_ROLES = ("System Manager", "Pharma Pharmacist")
_CHUNK_MAX_CHARS = 800
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_MAX_PDF_PAGES = 20
_ANSWER_MIN_SCORE = 0.15
_ITEM_FIELDS = [
	"name",
	"item_name",
	"item_code",
	"disabled",
	"stock_uom",
	"modified",
	"pharma_active_ingredient",
	"pharma_strength",
	"pharma_dosage_form",
	"pharma_manufacturer_name",
	"pharma_registration_number",
	"pharma_storage_condition",
	"pharma_is_prescription_drug",
]


def _sha256_text(text):
	return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def build_item_document_text(item):
	"""Deterministic snapshot text for one Item (site data only)."""
	ingredients = []
	legacy = (item.get("pharma_active_ingredient") or "").strip()
	if legacy:
		ingredients.append(legacy)
	try:
		from pharma_supply_chain.clinical_data import get_item_ingredients

		for row in get_item_ingredients(item.get("item_code"), approved_only=True):
			name = (
				frappe.db.get_value("Pharma Active Ingredient", row.ingredient, "ingredient_name")
				or row.ingredient
			)
			label = f"{name} ({row.strength})" if row.get("strength") else str(name)
			if label not in ingredients:
				ingredients.append(label)
	except Exception:
		pass
	lines = [
		f"Item: {item.get('item_name') or item.get('item_code')} ({item.get('item_code')})",
		f"Active ingredient: {'; '.join(ingredients) if ingredients else '-'}",
		f"Strength: {(item.get('pharma_strength') or '-').strip() or '-'}",
		f"Dosage form: {(item.get('pharma_dosage_form') or '-').strip() or '-'}",
		f"Manufacturer: {(item.get('pharma_manufacturer_name') or '-').strip() or '-'}",
		f"Registration number: {(item.get('pharma_registration_number') or '-').strip() or '-'}",
		f"Storage condition: {(item.get('pharma_storage_condition') or '-').strip() or '-'}",
		f"Prescription drug (ETC): {'Yes' if cint(item.get('pharma_is_prescription_drug')) else 'No'}",
		f"Stock UOM: {item.get('stock_uom') or '-'}",
	]
	return "\n".join(str(line) for line in lines)


def _group_sections(sections):
	chunks = []
	current = ""
	for section in sections:
		text = (section or "").strip()
		if not text:
			continue
		if current and len(current) + 1 + len(text) > _CHUNK_MAX_CHARS:
			chunks.append(current)
			current = text
		else:
			current = f"{current}\n{text}" if current else text
		while len(current) > _CHUNK_MAX_CHARS:
			chunks.append(current[:_CHUNK_MAX_CHARS])
			current = current[_CHUNK_MAX_CHARS:]
	if current:
		chunks.append(current)
	return chunks


def _replace_chunks(document_name, sections, item_code, access_level):
	_delete_qdrant_points(
		frappe.get_all(
			"Pharma Knowledge Chunk",
			filters={"document": document_name},
			pluck="name",
			limit=0,
		)
		or []
	)
	frappe.db.delete("Pharma Knowledge Chunk", {"document": document_name})
	chunk_texts = _group_sections(sections)
	for index, content in enumerate(chunk_texts):
		frappe.get_doc(
			{
				"doctype": "Pharma Knowledge Chunk",
				"document": document_name,
				"item_code": item_code or None,
				"chunk_index": index + 1,
				"heading": content.splitlines()[0][:120] if content else "",
				"content": content,
				"access_level": access_level or "Internal",
				"status": "Pending",
			}
		).insert(ignore_permissions=True)
	return len(chunk_texts)


def _qdrant_adapter():
	adapter = get_vector_adapter()
	return adapter if adapter.name == "qdrant" else None


def _delete_qdrant_points(chunk_names):
	"""Best-effort Qdrant cleanup; MariaDB re-checks drop orphan points."""
	try:
		adapter = _qdrant_adapter()
		if adapter:
			adapter.delete_chunks(chunk_names)
	except Exception as exc:
		frappe.logger("pharma_kb").warning(
			"Qdrant point cleanup unavailable (error_type=%s)", type(exc).__name__
		)


def _set_chunks_status(document_name, status):
	names = frappe.get_all(
		"Pharma Knowledge Chunk", filters={"document": document_name}, pluck="name", limit=0
	)
	for chunk_name in names or []:
		frappe.db.set_value("Pharma Knowledge Chunk", chunk_name, "status", status)


def retire_document(document_name, reason=""):
	"""Retire a document and all its chunks (disabled source / governance)."""
	if not document_name or not frappe.db.exists("Pharma Knowledge Document", document_name):
		return False
	frappe.db.set_value(
		"Pharma Knowledge Document", document_name, {"status": "Retired", "sync_status": "Stale"}
	)
	_set_chunks_status(document_name, "Retired")
	_delete_qdrant_points(
		frappe.get_all(
			"Pharma Knowledge Chunk",
			filters={"document": document_name},
			pluck="name",
			limit=0,
		)
		or []
	)
	return True


def sync_item_document(item_code):
	"""Idempotently sync one in-stock Item into Knowledge Document + chunks (#66).

	Returns the document name when it exists or was previously indexed. Returns
	None for a missing Item or an unindexed Item with no sellable stock.
	Changed content rebuilds chunks and moves the document back to
	Chunked/Pending Sync (re-embedding and re-approval required).
	"""
	if not frappe.db.exists("Item", item_code):
		return None
	item = frappe.db.get_value("Item", item_code, _ITEM_FIELDS, as_dict=True)
	if not item:
		return None
	existing = frappe.db.get_value(
		"Pharma Knowledge Document",
		{"source_type": "Site Item", "item_code": item_code},
		"name",
	)
	if cint(item.get("disabled")):
		if existing:
			retire_document(existing, "source item disabled")
		return existing
	if not has_sellable_stock(item_code):
		if existing:
			retire_document(existing, "item has no sellable stock")
		return existing

	text = build_item_document_text(item)
	checksum = _sha256_text(text)
	sections = text.splitlines()
	if existing:
		doc = frappe.get_doc("Pharma Knowledge Document", existing)
		if doc.source_checksum == checksum and doc.status != "Retired":
			if doc.sync_status != "Synced" and frappe.db.count(
				"Pharma Knowledge Chunk", {"document": existing, "status": "Embedded"}
			):
				frappe.db.set_value("Pharma Knowledge Document", existing, "sync_status", "Synced")
			return existing
		access_level = doc.access_level or "Internal"
		_replace_chunks(doc.name, sections, item_code, access_level)
		doc.source_checksum = checksum
		doc.source_modified = item.get("modified")
		doc.version = cint(doc.version) + 1
		doc.sync_status = "Pending Sync"
		doc.status = "Chunked"
		doc.save(ignore_permissions=True)
		return doc.name

	doc = frappe.get_doc(
		{
			"doctype": "Pharma Knowledge Document",
			"title": f"{item.get('item_name') or item_code} ({item_code})",
			"source_type": "Site Item",
			"item_code": item_code,
			"source_checksum": checksum,
			"source_modified": item.get("modified"),
			"sync_status": "Pending Sync",
			"access_level": "Internal",
			"status": "Draft",
			"version": 1,
		}
	).insert(ignore_permissions=True)
	_replace_chunks(doc.name, sections, item_code, "Internal")
	doc.status = "Chunked"
	doc.save(ignore_permissions=True)
	return doc.name


def sync_all_items(limit=100):
	"""Reconcile a bounded batch of Items (idempotent). Returns counts."""
	bounded = min(max(cint(limit) or 100, 1), 1000)
	codes = frappe.get_all("Item", fields=["name"], limit=bounded, order_by="name asc", pluck="name")
	processed = 0
	for code in codes or []:
		if sync_item_document(code):
			processed += 1
	return {"processed": processed, "limit": bounded}


@frappe.whitelist(methods=["POST"])
def reconcile_knowledge_documents(limit: int = 100) -> dict:
	frappe.only_for(list(REVIEW_ROLES))
	return sync_all_items(limit=limit)


def retire_document_for_item(item_code):
	existing = frappe.db.get_value(
		"Pharma Knowledge Document",
		{"source_type": "Site Item", "item_code": item_code},
		"name",
	)
	if existing:
		retire_document(existing, "source item deleted")


def enqueue_item_sync_from_doc(doc, method=None):
	"""Item doc_event hook (#66): enqueue sync without ever breaking Item saves."""
	if frappe.flags.in_install or frappe.flags.in_migrate:
		# Bulk catalog import/migration must not enqueue per-item jobs;
		# reconcile_knowledge_documents() catches up afterwards.
		return
	try:
		if method == "on_trash":
			frappe.enqueue(
				"pharma_supply_chain.knowledge_base.retire_document_for_item",
				queue="default",
				timeout=300,
				enqueue_after_commit=True,
				item_code=doc.name,
			)
		else:
			frappe.enqueue(
				"pharma_supply_chain.knowledge_base.sync_item_document",
				queue="default",
				timeout=300,
				enqueue_after_commit=True,
				item_code=doc.name,
			)
	except Exception:
		frappe.logger("pharma_kb").warning(
			"Knowledge sync enqueue failed for item %s", getattr(doc, "name", "?")
		)


def enqueue_stock_item_sync(doc, method=None):
	"""Refresh an Item snapshot after stock, reservation, or batch changes."""
	if frappe.flags.in_install or frappe.flags.in_migrate:
		return
	item_code = getattr(doc, "item_code", None) or getattr(doc, "item", None)
	if not item_code:
		return
	try:
		frappe.enqueue(
			"pharma_supply_chain.knowledge_base.sync_item_document",
			queue="default",
			timeout=300,
			enqueue_after_commit=True,
			item_code=item_code,
		)
	except Exception:
		frappe.logger("pharma_kb").warning(
			"Knowledge stock sync enqueue failed for item %s", item_code
		)


def embed_document(document_name):
	"""Embed Pending/Error chunks of one document; failures mark chunk Error."""
	adapter = get_vector_adapter()
	chunks = (
		frappe.get_all(
			"Pharma Knowledge Chunk",
			filters={"document": document_name, "status": ["in", ["Pending", "Error"]]},
			fields=["name", "content"],
			limit=0,
			order_by="chunk_index asc",
		)
		or []
	)
	embedded = 0
	errors = 0
	for chunk in chunks:
		try:
			vector = adapter.embed(chunk.content or "")
			frappe.db.set_value(
				"Pharma Knowledge Chunk",
				chunk.name,
				{
					"embedding_json": frappe.as_json(vector),
					"embedding_model": adapter.model_name,
					"status": "Embedded",
					"error_log": None,
				},
			)
			embedded += 1
		except Exception as exc:
			frappe.db.set_value(
				"Pharma Knowledge Chunk",
				chunk.name,
				{"status": "Error", "error_log": str(exc)[:500]},
			)
			errors += 1
	result = {"embedded": embedded, "errors": errors, "adapter": adapter.name}
	if adapter.name == "qdrant" and embedded:
		try:
			document = frappe.db.get_value(
				"Pharma Knowledge Document",
				document_name,
				["access_level", "status", "source_type", "version"],
				as_dict=True,
			)
			rows = []
			for chunk in (
				frappe.get_all(
					"Pharma Knowledge Chunk",
					filters={"document": document_name, "status": "Embedded"},
					fields=[
						"name",
						"document",
						"item_code",
						"chunk_index",
						"access_level",
						"embedding_json",
					],
					limit=0,
					order_by="chunk_index asc",
				)
				or []
			):
				try:
					vector = json.loads(chunk.embedding_json or "[]")
				except (TypeError, ValueError):
					continue
				rows.append(
					{
						"name": chunk.name,
						"document": chunk.document,
						"item_code": chunk.item_code,
						"chunk_index": chunk.chunk_index,
						"chunk_access_level": chunk.access_level,
						"document_access_level": document.access_level if document else None,
						"document_status": document.status if document else None,
						"source_type": document.source_type if document else None,
						"version": cint(document.version) if document else 0,
						"vector": vector,
					}
				)
			result["qdrant_upserted"] = adapter.upsert_chunks(rows)
		except Exception as exc:
			frappe.logger("pharma_kb").warning(
				"Qdrant upsert unavailable (error_type=%s)", type(exc).__name__
			)
			result["errors"] += 1
	return result


def process_document(document_name):
	"""(Re)chunk if needed and embed; document -> Embedded, sync -> Synced/Error."""
	doc = frappe.get_doc("Pharma Knowledge Document", document_name)
	if (doc.status or "") == "Retired":
		return {"document": document_name, "status": "Retired"}
	if doc.source_type == "Site Item" and doc.item_code:
		sync_item_document(doc.item_code)
		doc = frappe.get_doc("Pharma Knowledge Document", document_name)
		if (doc.status or "") == "Retired":
			return {"document": document_name, "status": "Retired"}
	result = embed_document(document_name)
	doc = frappe.get_doc("Pharma Knowledge Document", document_name)
	updates = {"sync_status": "Error" if result["errors"] else "Synced"}
	if (doc.status or "") in ("Draft", "Chunked", "Under Review"):
		updates["status"] = "Embedded"
		doc.status = "Embedded"
	doc.sync_status = updates["sync_status"]
	if "status" in updates:
		doc.save(ignore_permissions=True)
	else:
		frappe.db.set_value("Pharma Knowledge Document", document_name, updates)
	return {"document": document_name, **result, "status": doc.status}


def reindex_document(document_name):
	"""Rebuild embeddings from stored chunk content (index is disposable)."""
	frappe.db.sql(
		"UPDATE `tabPharma Knowledge Chunk` SET status='Pending', embedding_json=NULL,"
		" embedding_model=NULL, error_log=NULL WHERE document=%s AND status != 'Retired'",
		(document_name,),
	)
	return embed_document(document_name)


def retry_failed_chunks(limit=100):
	bounded = min(max(cint(limit) or 100, 1), 1000)
	docs = frappe.get_all(
		"Pharma Knowledge Chunk",
		filters={"status": "Error"},
		pluck="document",
		limit=bounded,
		order_by="creation asc",
	)
	seen = []
	for docname in docs or []:
		if docname not in seen:
			seen.append(docname)
	total = {"embedded": 0, "errors": 0}
	for docname in seen:
		result = embed_document(docname)
		total["embedded"] += result["embedded"]
		total["errors"] += result["errors"]
	return {"documents": len(seen), **total}


def review_document(document_name, decision, notes):
	"""Pharmacist review transition via Under Review (controller enforces gates)."""
	if decision not in ("Approved", "Rejected"):
		frappe.throw(_("Decision must be Approved or Rejected."))
	doc = frappe.get_doc("Pharma Knowledge Document", document_name)
	if (doc.status or "") not in ("Under Review", "Approved", "Rejected"):
		doc.status = "Under Review"
		doc.save(ignore_permissions=True)
	doc.status = decision
	doc.review_notes = notes or ""
	doc.save(ignore_permissions=True)
	return doc.name


@frappe.whitelist(methods=["POST"])
def approve_document(document_name: str, notes: str = "") -> dict:
	frappe.only_for(list(REVIEW_ROLES))
	review_document(document_name, "Approved", notes)
	return frappe.get_doc("Pharma Knowledge Document", document_name).as_dict()


@frappe.whitelist(methods=["POST"])
def approve_site_documents(limit: int = 100) -> dict:
	"""Approve Embedded Site Item documents in bulk (reviewer action)."""
	frappe.only_for(list(REVIEW_ROLES))
	bounded = min(max(cint(limit) or 100, 1), 1000)
	names = (
		frappe.get_all(
			"Pharma Knowledge Document",
			filters={"source_type": "Site Item", "status": "Embedded"},
			pluck="name",
			limit=bounded,
			order_by="creation asc",
		)
		or []
	)
	approved = 0
	for name in names:
		review_document(name, "Approved", "Site catalog sync approved.")
		approved += 1
	return {"approved": approved}


def extract_text_from_bytes(data, mime_type):
	if mime_type == "application/pdf":
		from pypdf import PdfReader

		reader = PdfReader(io.BytesIO(data))
		if reader.is_encrypted:
			frappe.throw(_("Encrypted PDFs cannot be ingested into the Knowledge Base."))
		if not 1 <= len(reader.pages) <= _MAX_PDF_PAGES:
			frappe.throw(_("PDF page limit exceeded for Knowledge Base ingestion."))
		pages = []
		for number, page in enumerate(reader.pages, start=1):
			pages.append(f"--- Page {number} ---\n{page.extract_text() or ''}")
		return "\n\n".join(pages)[:200000]
	try:
		return data.decode("utf-8")
	except UnicodeDecodeError:
		frappe.throw(_("Uploaded text must be UTF-8 encoded."))


@frappe.whitelist(methods=["POST"])
def ingest_uploaded_document(
	title: str,
	file_name: str,
	publisher: str = "",
	license: str = "",
	access_level: str = "Internal",
) -> dict:
	"""Ingest a private PDF/TXT/MD upload as a governed Draft document (#68)."""
	frappe.has_permission("Pharma Knowledge Document", "create", throw=True)
	if access_level not in ("Internal", "Restricted"):
		frappe.throw(_("Invalid access level."))
	file_doc = frappe.get_doc("File", file_name)
	if not cint(file_doc.is_private):
		frappe.throw(_("Knowledge Base uploads must be private files."))
	if not (file_doc.file_url or "").startswith("/private/files/"):
		frappe.throw(_("Knowledge Base uploads must live in the site private files."))
	path = _safe_site_file_path(
		frappe.get_site_path("private", "files"), file_doc.file_url[len("/private/files/") :]
	)
	if not path or not os.path.isfile(path):
		frappe.throw(_("Uploaded file path is outside the site private files."))
	with open(path, "rb") as handle:  # nosemgrep: frappe-security-file-traversal
		data = handle.read(_MAX_UPLOAD_BYTES + 1)
	if len(data) > _MAX_UPLOAD_BYTES:
		frappe.throw(_("Uploaded file exceeds the Knowledge Base size limit."))
	extension = (file_doc.file_name or "").rsplit(".", 1)[-1].casefold()
	mime_by_ext = {"pdf": "application/pdf", "txt": "text/plain", "md": "text/markdown"}
	if extension not in mime_by_ext:
		frappe.throw(_("Only PDF, TXT and MD uploads are accepted."))
	if extension == "pdf" and not data.startswith(b"%PDF"):
		frappe.throw(_("File content does not look like a PDF."))
	mime_type = mime_by_ext[extension]
	text = extract_text_from_bytes(data, mime_type)
	if not (text or "").strip():
		frappe.throw(_("No extractable text found in the uploaded file."))
	sections = [part for part in text.split("\n\n") if part.strip()]
	doc = frappe.get_doc(
		{
			"doctype": "Pharma Knowledge Document",
			"title": (title or "").strip() or file_doc.file_name,
			"source_type": "Uploaded Document",
			"attached_file": file_doc.name,
			"mime_type": mime_type,
			"source_checksum": hashlib.sha256(data).hexdigest(),
			"access_level": access_level,
			"publisher": (publisher or "").strip() or None,
			"license": (license or "").strip() or None,
			"status": "Draft",
			"version": 1,
		}
	).insert(ignore_permissions=True)
	bind_private_file_to_doc(file_doc.name, "Pharma Knowledge Document", doc.name, "attached_file")
	_replace_chunks(doc.name, sections, None, access_level)
	doc.status = "Chunked"
	doc.save(ignore_permissions=True)
	return doc.as_dict()


@frappe.whitelist()
def test_knowledge_retrieval(query: str, limit: int = 5) -> list:
	"""Desk retrieval test panel data: Approved chunks only, access-filtered (#67)."""
	if not frappe.session.user or frappe.session.user == "Guest":
		frappe.throw(_("Vui lòng đăng nhập để sử dụng hệ thống."), frappe.AuthenticationError)
	frappe.has_permission("Item", "read", throw=True)
	return search_knowledge(query, limit=min(max(cint(limit) or 5, 1), 20))


@frappe.whitelist(methods=["POST"])
def answer_with_citations(question: str, limit: int = 5) -> dict:
	"""Grounded extractive answer from retrieved chunks only (#68).

	No retrieved support -> no answer and no citations (never fabricated).
	"""
	if not frappe.session.user or frappe.session.user == "Guest":
		frappe.throw(_("Vui lòng đăng nhập để sử dụng hệ thống."), frappe.AuthenticationError)
	frappe.has_permission("Item", "read", throw=True)
	results = search_knowledge(question, limit=min(max(cint(limit) or 5, 1), 20))
	if not results or results[0]["score"] < _ANSWER_MIN_SCORE:
		return {
			"supported": False,
			"answer": None,
			"citations": [],
			"message": "Không tìm thấy tài liệu phù hợp trong Knowledge Base.",
		}
	answer = "\n\n".join(result["snippet"] for result in results[:3])
	return {
		"supported": True,
		"answer": answer,
		"citations": [result["citation"] for result in results],
		"message": "",
	}
