"""Bounded offline-capable document OCR boundary. No catalog or clinical decisions."""

import io
import math
import re

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

PROMPT_VERSION = "ocr-review-2026.1"
DATA_VERSION = "ocr-schema-1"
MAX_PAGES = 20
MAX_ROWS = 200


def preprocess(data: bytes, mime: str) -> list[dict]:
	"""Keep PDF pages separate and their text layer; normalize image orientation."""
	if mime == "application/pdf":
		reader = PdfReader(io.BytesIO(data))
		if reader.is_encrypted or not 1 <= len(reader.pages) <= MAX_PAGES:
			raise ValueError("PDF encrypted or page limit exceeded")
		pages = []
		for number, page in enumerate(reader.pages, 1):
			writer = PdfWriter()
			writer.add_page(page)
			buf = io.BytesIO()
			writer.write(buf)
			pages.append(
				{
					"page": number,
					"bytes": buf.getvalue(),
					"mime": mime,
					"text_layer": (page.extract_text() or "")[:100000],
				}
			)
		return pages
	with Image.open(io.BytesIO(data)) as image:
		if image.width * image.height > 25000000:
			raise ValueError("Image pixel limit exceeded")
		image = ImageOps.exif_transpose(image).convert("RGB")
		image.thumbnail((2400, 2400))
		buf = io.BytesIO()
		image.save(buf, format="PNG")
	return [{"page": 1, "bytes": buf.getvalue(), "mime": "image/png", "text_layer": ""}]


def _validate_bbox(bbox):
	if bbox is None:
		return None
	if (
		not isinstance(bbox, list)
		or len(bbox) != 4
		or any(
			isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1
			for v in bbox
		)
		or bbox[0] >= bbox[2]
		or bbox[1] >= bbox[3]
	):
		raise ValueError("Invalid normalized bbox")
	return bbox


def _normalize_qty(value):
	"""Best-effort numeric quantity from OCR output.

	Gemini frequently returns quantities as strings ("20", "20 viên").
	Parseable positive numbers become floats; anything else stays None
	so the row is routed to human review instead of failing the scan.
	"""
	if isinstance(value, bool):
		return None
	if isinstance(value, (int, float)):
		return float(value) if math.isfinite(value) and value > 0 else None
	if isinstance(value, str):
		match = re.search(r"\d+(?:[.,]\d+)?", value)
		if not match:
			return None
		try:
			parsed = float(match.group(0).replace(",", "."))
		except ValueError:
			return None
		return parsed if parsed > 0 else None
	return None


def validate_result(result: dict, page: int) -> dict:
	"""Unknown/missing values stay null. Missing confidence never means certainty."""
	if not isinstance(result, dict) or not isinstance(result.get("items"), list):
		raise ValueError("Invalid OCR object/items")
	if not isinstance(result.get("raw_text", ""), str) or len(result.get("raw_text", "")) > 100000:
		raise ValueError("Invalid OCR text")

	patient_name = result.get("patient_name")
	if patient_name is not None and (not isinstance(patient_name, str) or len(patient_name) > 200):
		raise ValueError("Invalid OCR patient name")
	patient_name = patient_name.strip() or None if patient_name is not None else None
	patient_confidence = result.get("patient_name_confidence")
	if patient_confidence is not None and (
		isinstance(patient_confidence, bool)
		or not isinstance(patient_confidence, (int, float))
		or not math.isfinite(patient_confidence)
		or not 0 <= patient_confidence <= 1
	):
		raise ValueError("Invalid patient name confidence")
	patient_bbox = _validate_bbox(result.get("patient_name_bbox"))
	if len(result["items"]) > MAX_ROWS:
		raise ValueError("OCR row limit exceeded")

	rows = []
	for entry in result["items"]:
		if not isinstance(entry, dict):
			raise ValueError("Invalid OCR row")
		row = {"page": page}
		for key in ("extracted_drug_name", "dosage_instruction"):
			value = entry.get(key)
			limit = 140 if key == "extracted_drug_name" else 2000
			if value is not None and (not isinstance(value, str) or len(value) > limit):
				raise ValueError("Invalid OCR string")
			row[key] = value.strip() or None if value is not None else None
		row["qty"] = _normalize_qty(entry.get("qty"))
		confidence = entry.get("field_confidence") or {}
		if not isinstance(confidence, dict):
			raise ValueError("Invalid field confidence")
		row["field_confidence"] = {}
		for key in ("extracted_drug_name", "qty", "dosage_instruction"):
			value = confidence.get(key)
			if value is not None and (
				isinstance(value, bool)
				or not isinstance(value, (int, float))
				or not math.isfinite(value)
				or not 0 <= value <= 1
			):
				raise ValueError("Invalid confidence range")
			row["field_confidence"][key] = value
		row["bbox"] = _validate_bbox(entry.get("bbox"))
		row["needs_review"] = bool(entry.get("needs_review")) or any(
			row[key] is None or row["field_confidence"][key] is None or row["field_confidence"][key] < 0.7
			for key in ("extracted_drug_name", "qty", "dosage_instruction")
		)
		rows.append(row)
	return {
		"page": page,
		"raw_text": result.get("raw_text", ""),
		"patient_name": patient_name,
		"patient_name_confidence": patient_confidence,
		"patient_name_bbox": patient_bbox,
		"items": rows,
	}


def extract_document(data: bytes, mime: str, adapter) -> dict:
	pages = []
	for page in preprocess(data, mime):
		result = validate_result(adapter(page), page["page"])
		result["text_layer"] = page["text_layer"]
		pages.append(result)
	rows = [row for page in pages for row in page["items"]]
	if len(rows) > MAX_ROWS:
		raise ValueError("Document row limit exceeded")
	patient_pages = [page for page in pages if page.get("patient_name")]
	patient_page = (
		max(patient_pages, key=lambda page: page.get("patient_name_confidence") or 0) if patient_pages else {}
	)
	return {
		"pages": pages,
		"items": rows,
		"raw_text": "\n\n".join(page["raw_text"] for page in pages),
		"patient_name": patient_page.get("patient_name"),
		"patient_name_confidence": patient_page.get("patient_name_confidence"),
		"patient_name_page": patient_page.get("page") if patient_pages else None,
		"patient_name_bbox": patient_page.get("patient_name_bbox"),
	}
