# neogen_nexus/neogen_nexus/utils/dashboard.py

import frappe

@frappe.whitelist()
def taxa_conversao_orcamentos(filters=None):
    """Método do Number Card custom: devolve o formato { value, fieldtype }."""
    total = frappe.db.count("Orcamento")
    aprovados = frappe.db.count("Orcamento", {"status": "Aprovado"})

    taxa = round((aprovados / total) * 100, 2) if total else 0

    return {
        "value": taxa,
        "fieldtype": "Percent",
        "route": ["List", "Orcamento"],
    }