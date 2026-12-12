"""Interaction Finding workflow (#64) and grounded LLM summary (#65).

Findings are system-created snapshots of approved-rule evaluations over a
prescription scan. Their clinical content (pair, severity, recommendation,
evidence, source/version) is immutable once created; only the workflow
status, decision note and audit fields may move, under server-side role
rules. The LLM summary only explains data already present; citations are
validated against this scan's findings and an invalid summary is flagged
Rejected instead of being presented as authoritative.
"""

import hashlib
import json
import os
import time

import frappe
import requests
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, now_datetime

CONTENT_FIELDS = (
	"prescription_scan",
	"rule",
	"ingredient_a",
	"ingredient_b",
	"severity",
	"recommendation",
	"evidence_names",
	"source",
	"source_version",
)
TRANSITIONS = {
	"Open": {"Acknowledged", "Escalated"},
	"Acknowledged": {"Escalated", "Resolved"},
	"Escalated": {"Acknowledged", "Resolved"},
	"Resolved": set(),
}
PRIVILEGED_ROLES = ("Pharma Pharmacist", "System Manager")
SUMMARY_PROMPT_VERSION = "scan-summary-v1"


def _norm(value):
	return "" if value is None else str(value)


class PharmaInteractionFinding(Document):
	def autoname(self):
		key = f"{self.prescription_scan}|{self.rule}"
		self.name = "FIND-" + hashlib.sha256(key.encode()).hexdigest()[:24]

	def validate(self):
		before = self.get_doc_before_save()
		if not before:
			if (self.status or "Open") != "Open":
				frappe.throw(_("Finding phải bắt đầu ở trạng thái Open."))
			return
		for field in CONTENT_FIELDS:
			if _norm(self.get(field)) != _norm(before.get(field)):
				frappe.throw(
					_("Nội dung finding đã tạo là bất biến; chỉ được chuyển trạng thái kèm ghi chú.")
				)
		old_status = before.status or "Open"
		new_status = self.status or "Open"
		if new_status == old_status:
			return
		if new_status not in TRANSITIONS.get(old_status, set()):
			frappe.throw(_("Chuyển trạng thái finding không hợp lệ."))
		if not (self.acknowledgement_note or "").strip():
			frappe.throw(_("Chuyển trạng thái finding bắt buộc ghi chú quyết định."))
		self._require_transition_role(new_status)
		if new_status == "Acknowledged" and not self.acknowledged_by:
			self.acknowledged_by = frappe.session.user
			self.acknowledged_on = now_datetime()
		if new_status == "Resolved":
			self.resolved_by = frappe.session.user
			self.resolved_on = now_datetime()

	def _require_transition_role(self, target: str):
		roles = set(frappe.get_roles())
		privileged = bool(roles.intersection(PRIVILEGED_ROLES))
		if target in ("Escalated", "Resolved") and not privileged:
			frappe.throw(
				_("Chỉ Dược sĩ hoặc Quản trị hệ thống mới được Escalate/Resolve finding."),
				frappe.PermissionError,
			)
		if target == "Acknowledged":
			if self.severity in ("Major", "Contraindicated") and not privileged:
				frappe.throw(
					_("Finding Major/Chống chỉ định bắt buộc Dược sĩ xác nhận."),
					frappe.PermissionError,
				)
			if not privileged and "Sales User" not in roles:
				frappe.throw(_("Không có quyền xác nhận finding."), frappe.PermissionError)


def create_findings_for_scan(scan_name: str, findings: list[dict]) -> list[str]:
	"""Persist findings for a scan idempotently (one doc per scan + rule)."""
	names = []
	for finding in findings or []:
		doc = frappe.get_doc(
			{
				"doctype": "Pharma Interaction Finding",
				"prescription_scan": scan_name,
				"rule": finding.get("rule"),
				"ingredient_a": finding.get("ingredient_a"),
				"ingredient_b": finding.get("ingredient_b"),
				"severity": finding.get("severity"),
				"recommendation": finding.get("recommendation"),
				"evidence_names": json.dumps(
					[entry.get("name") for entry in finding.get("evidence") or []], ensure_ascii=False
				),
				"source": finding.get("source") or "",
				"source_version": finding.get("source_version") or "",
				"status": "Open",
			}
		)
		doc.autoname()
		if not frappe.db.exists(doc.doctype, doc.name):
			# System-created from governed rules during the scan flow; the
			# acting user may not hold Finding create permission.
			doc.insert(ignore_permissions=True)
		names.append(doc.name)
	return names


def _transition_finding(name: str, note: str, target: str):
	doc = frappe.get_doc("Pharma Interaction Finding", name)
	doc.status = target
	doc.acknowledgement_note = note
	doc.save()
	return doc.as_dict()


@frappe.whitelist(methods=["POST"])
def acknowledge_finding(finding: str, note: str):
	return _transition_finding(finding, note, "Acknowledged")


@frappe.whitelist(methods=["POST"])
def escalate_finding(finding: str, note: str):
	return _transition_finding(finding, note, "Escalated")


@frappe.whitelist(methods=["POST"])
def resolve_finding(finding: str, note: str):
	return _transition_finding(finding, note, "Resolved")


@frappe.whitelist()
def get_scan_findings(scan: str):
	doc = frappe.get_doc("Prescription Scan", scan)
	doc.check_permission("read")
	rows = frappe.get_all(
		"Pharma Interaction Finding",
		filters={"prescription_scan": scan},
		fields=[
			"name",
			"rule",
			"ingredient_a",
			"ingredient_b",
			"severity",
			"recommendation",
			"evidence_names",
			"source",
			"source_version",
			"status",
			"acknowledgement_note",
			"acknowledged_by",
			"acknowledged_on",
			"resolved_by",
			"resolved_on",
		],
		order_by="name asc",
	)
	for row in rows:
		row["ingredient_a_name"] = (
			frappe.db.get_value("Pharma Active Ingredient", row.ingredient_a, "ingredient_name")
			or row.ingredient_a
		)
		row["ingredient_b_name"] = (
			frappe.db.get_value("Pharma Active Ingredient", row.ingredient_b, "ingredient_name")
			or row.ingredient_b
		)
	return rows


def validate_scan_decision_gate(scan_name: str):
	"""Block scan-originated invoicing while Major+ findings are unacknowledged."""
	scan_doc = frappe.get_doc("Prescription Scan", scan_name)
	if cint(scan_doc.get("patient_name_needs_review")):
		frappe.throw(_("Tên bệnh nhân OCR cần dược sĩ xác nhận/sửa trước khi tạo hóa đơn."))
	blocking = frappe.get_all(
		"Pharma Interaction Finding",
		filters={
			"prescription_scan": scan_name,
			"status": ["in", ["Open", "Escalated"]],
			"severity": ["in", ["Major", "Contraindicated"]],
		},
		pluck="name",
	)
	if blocking:
		frappe.throw(
			_(
				"Còn finding tương tác Major/Chống chỉ định chưa được xác nhận: {0}. "
				"Dược sĩ cần Acknowledged/Resolved kèm ghi chú trước khi tạo hóa đơn."
			).format(", ".join(blocking))
		)


def _call_gemini_text(api_key: str, prompt: str, settings: dict) -> dict:
	from pharma_supply_chain.api.prescription_ai import _strip_json_fences

	model = settings.get("model") or "gemini-2.5-flash"
	timeout = settings.get("timeout_seconds") or 25
	max_attempts = max(1, int(settings.get("max_retries") or 3))
	url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
	payload = {
		"contents": [{"parts": [{"text": prompt}]}],
		"generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
	}
	resp = None
	for attempt in range(max_attempts):
		try:
			resp = requests.post(url, json=payload, headers={"x-goog-api-key": api_key}, timeout=timeout)
		except requests.RequestException:
			if attempt < max_attempts - 1:
				time.sleep(2**attempt)
				continue
			raise
		if resp.status_code in (429, 500, 502, 503):
			if attempt < max_attempts - 1:
				time.sleep(2**attempt)
				continue
			raise requests.HTTPError(f"Gemini API returned HTTP {resp.status_code}")
		resp.raise_for_status()
		break
	body = resp.json()
	candidates = body.get("candidates") or []
	if not candidates:
		raise ValueError("Empty Gemini candidates")
	raw_content = "".join(part.get("text", "") for part in candidates[0].get("content", {}).get("parts", []))
	parsed = json.loads(_strip_json_fences(raw_content))
	if not isinstance(parsed, dict):
		raise ValueError("Gemini summary is not a JSON object")
	return parsed


def _save_summary(doc, status: str, summary: str, citations: list, model: str, trace: dict):
	from pharma_supply_chain.scan_review import save_internal

	doc.ai_summary = summary
	doc.ai_summary_citations = json.dumps(citations, ensure_ascii=False)
	doc.ai_summary_status = status
	doc.ai_summary_model = model
	doc.ai_summary_trace = json.dumps(trace, ensure_ascii=False, default=str)
	save_internal(doc)
	return {"status": status, "summary": summary, "citations": citations, "model": model}


@frappe.whitelist(methods=["POST"])
def generate_scan_summary(scan: str):
	"""Generate a grounded, citation-checked summary. Never a clinical conclusion."""
	frappe.only_for(["Pharma Pharmacist", "System Manager"])
	from pharma_supply_chain.api.prescription_ai import _get_gemini_settings, _sanitize_ai_error

	doc = frappe.get_doc("Prescription Scan", scan)
	doc.check_permission("write")
	settings = _get_gemini_settings()
	model = settings.get("model") or "gemini-2.5-flash"
	findings = frappe.get_all(
		"Pharma Interaction Finding",
		filters={"prescription_scan": scan},
		fields=[
			"name",
			"severity",
			"ingredient_a",
			"ingredient_b",
			"recommendation",
			"evidence_names",
			"source",
			"source_version",
			"status",
		],
		order_by="name asc",
	)
	trace = {
		"model": model,
		"prompt_version": SUMMARY_PROMPT_VERSION,
		"rule_versions": sorted({f.source_version for f in findings if f.source_version}),
		"finding_count": len(findings),
		"generated_by": frappe.session.user,
		"generated_on": str(now_datetime()),
	}
	api_key = frappe.conf.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY")
	if not api_key:
		return _save_summary(doc, "Unavailable", "", [], model, {**trace, "error": "no_api_key"})
	prompt = (
		"Bạn là trợ lý tóm tắt phiên quét đơn thuốc cho dược sĩ. Chỉ diễn giải dữ liệu đã cung cấp trong JSON bên dưới. "
		"Không đưa ra kết luận lâm sàng mới, không khuyên bán hay không bán, không tạo thêm tương tác ngoài danh sách finding. "
		"Mọi nhận định về tương tác phải trích dẫn mã finding tương ứng trong citations. "
		'Trả về DUY NHẤT JSON hợp lệ: {"summary": "...", "citations": ["FIND-..."]}. '
		"Dữ liệu: "
		+ json.dumps(
			{
				"interaction_status": doc.get("interaction_check_status"),
				"items": [
					{
						"extracted": row.get("extracted_drug_name"),
						"matched_item": row.get("matched_item"),
						"qty": row.get("qty"),
						"available_qty": row.get("available_qty"),
						"suggested_batch": row.get("suggested_batch"),
					}
					for row in doc.get("items") or []
				],
				"findings": [dict(f) for f in findings],
			},
			ensure_ascii=False,
			default=str,
		)
	)
	try:
		parsed = _call_gemini_text(api_key, prompt, settings)
	except Exception as exc:
		trace["error"] = _sanitize_ai_error(exc, api_key=api_key, doc=doc)
		return _save_summary(doc, "Rejected - invalid citation", "", [], model, trace)
	summary = parsed.get("summary")
	citations = parsed.get("citations")
	valid_names = {f.name for f in findings}
	if (
		not isinstance(summary, str)
		or not summary.strip()
		or len(summary) > 4000
		or not isinstance(citations, list)
		or any(not isinstance(c, str) or c not in valid_names for c in citations)
		or (findings and not citations)
	):
		trace["error"] = "citation_validation_failed"
		return _save_summary(
			doc,
			"Rejected - invalid citation",
			summary if isinstance(summary, str) else "",
			citations if isinstance(citations, list) else [],
			model,
			trace,
		)
	return _save_summary(doc, "Valid", summary.strip(), citations, model, trace)
