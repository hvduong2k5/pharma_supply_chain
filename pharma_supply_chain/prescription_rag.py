"""RAG suggestions for prescription review.

RAG output is retrieval evidence for pharmacist review. It never assigns a
matched Item and never creates a clinical interaction finding.
"""

from itertools import combinations

import frappe

RAG_MIN_SCORE = 0.15


def _search(query, limit=10):
	from pharma_supply_chain.kb_vector import search_knowledge

	return search_knowledge(query, limit=limit)


def get_drug_suggestions(term, candidates=None, selected_code=None, limit=5):
	"""Merge catalog matches with retrieved Site Item records, without auto-selecting."""
	from pharma_supply_chain.api import prescription_ai as ai

	result_by_code = {}
	for candidate in candidates or []:
		code = (candidate.get("item_code") or "").strip()
		if not code:
			continue
		value = dict(candidate)
		value.update({"source": "AI", "source_label": "AI · đối chiếu danh mục"})
		result_by_code[code] = value

	try:
		for hit in _search((term or "").strip(), limit=min(max(int(limit or 5) * 3, 5), 20)):
			if float(hit.get("score") or 0) < RAG_MIN_SCORE:
				continue
			code = (hit.get("item_code") or "").strip()
			if not code:
				continue
			document = frappe.db.get_value(
				"Pharma Knowledge Document",
				hit.get("document"),
				["source_type", "item_code"],
				as_dict=True,
			)
			if not document or document.source_type != "Site Item" or document.item_code != code:
				continue
			item = ai._fetch_item_row(code)
			if not item or not ai._is_sellable_row(item):
				continue
			value = result_by_code.get(code) or ai._candidate_dict(
				item, int(float(hit.get("score") or 0) * 100), "rag", []
			)
			was_ai_match = value.get("source") in ("AI", "AI+RAG")
			value.update(
				{
					"source": "AI+RAG" if was_ai_match else "RAG",
					"source_label": "Đối chiếu AI + RAG" if was_ai_match else "Tìm thấy trong RAG",
					"rag_score": round(float(hit.get("score") or 0), 4),
					"rag_excerpt": (hit.get("snippet") or "")[:360],
					"citation": hit.get("citation") or {},
				}
			)
			result_by_code[code] = value
	except Exception:
		frappe.logger("pharma_prescription_rag").warning(
			"RAG catalog suggestions unavailable during prescription review", exc_info=True
		)

	if selected_code and selected_code not in result_by_code:
		item = ai._fetch_item_row(selected_code)
		if item and ai._is_sellable_row(item):
			result_by_code[selected_code] = ai._candidate_dict(
				item, 100, "selected", ["Thuốc đang được dược sĩ chọn"]
			)
			result_by_code[selected_code].update({"source": "Manual", "source_label": "Đang được chọn"})

	return list(result_by_code.values())[: max(1, min(int(limit or 5) * 2, 20))]


def interaction_reference_html(item_codes, limit_per_pair=2):
	"""Render cited RAG passages for mapped pairs; these are not findings."""
	items = []
	seen_codes = set()
	for code in item_codes or []:
		code = (code or "").strip()
		if not code or code in seen_codes:
			continue
		seen_codes.add(code)
		item = frappe.db.get_value(
			"Item",
			code,
			["item_name", "pharma_active_ingredient", "pharma_strength"],
			as_dict=True,
		)
		if not item:
			continue
		ingredient = (item.pharma_active_ingredient or "").strip()
		label = ingredient or item.item_name or code
		if item.pharma_strength:
			label = f"{label} {item.pharma_strength}".strip()
		items.append((code, label))

	pairs = list(combinations(items, 2))[:10]
	if not pairs:
		return ""

	blocks = []
	for (_code_a, label_a), (_code_b, label_b) in pairs:
		query = (
			f"Tương tác thuốc giữa {label_a} và {label_b}; chống chỉ định, "
			"cảnh báo phối hợp, thận trọng và cách xử trí."
		)
		references = []
		try:
			for hit in _search(query, limit=20):
				if float(hit.get("score") or 0) < RAG_MIN_SCORE:
					continue
				source_type = frappe.db.get_value(
					"Pharma Knowledge Document", hit.get("document"), "source_type"
				)
				# Site Item snapshots describe products, not interaction evidence.
				if not source_type or source_type == "Site Item":
					continue
				references.append(hit)
				if len(references) >= limit_per_pair:
					break
		except Exception:
			frappe.logger("pharma_prescription_rag").warning(
				"RAG interaction retrieval unavailable", exc_info=True
			)

		escaped_pair = frappe.utils.escape_html(f"{label_a} + {label_b}")
		if references:
			passages = []
			for hit in references:
				citation = hit.get("citation") or {}
				title = frappe.utils.escape_html(citation.get("title") or "Tài liệu đã duyệt")
				chunk = frappe.utils.escape_html(str(citation.get("chunk_index") or ""))
				snippet = frappe.utils.escape_html(hit.get("snippet") or "")
				passages.append(f"<li><strong>{title}</strong> (đoạn {chunk})<div>{snippet}</div></li>")
			blocks.append(
				f"<li><strong>{escaped_pair}</strong>: có đoạn trích RAG liên quan, "
				"cần Dược sĩ đối chiếu nguồn và đánh giá; hệ thống chưa xác nhận tương tác."
				f"<ul>{''.join(passages)}</ul></li>"
			)
		else:
			blocks.append(
				f"<li><strong>{escaped_pair}</strong>: không tìm thấy đoạn trích RAG đủ liên quan. "
				"Điều này không chứng minh phối hợp thuốc an toàn.</li>"
			)

	return (
		'<section style="margin-top:8px;padding:12px;border-left:4px solid #7c3aed;'
		'background:#f5f3ff;color:#4c1d95;border-radius:4px;">'
		"<strong>Thông tin tham khảo từ RAG — chưa phải kết luận tương tác</strong>"
		"<div style='font-size:12px;margin:4px 0 8px;'>"
		"Chỉ hiển thị trích dẫn từ tài liệu đã duyệt. Cảnh báo chính thức vẫn do bộ quy tắc "
		"tương tác đã duyệt quyết định; Dược sĩ cần rà soát trước khi xác minh.</div>"
		f"<ul style='margin:0 0 0 18px;'>{''.join(blocks)}</ul></section>"
	)
