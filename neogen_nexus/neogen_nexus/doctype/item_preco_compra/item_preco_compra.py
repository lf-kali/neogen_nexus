# Copyright (c) 2026, NeoGen and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class ItemPrecoCompra(Document):
	# Linha de preço do Item; o Item Price real é sincronizado por
	# neogen_nexus.neogen_nexus.item.on_update
	pass
