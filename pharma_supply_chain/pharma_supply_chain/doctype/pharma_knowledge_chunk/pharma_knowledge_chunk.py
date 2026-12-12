import hashlib

from frappe.model.document import Document


class PharmaKnowledgeChunk(Document):
	def validate(self):
		self.content = self.content or ""
		if self.content:
			self.content_hash = hashlib.sha256(self.content.encode("utf-8")).hexdigest()
