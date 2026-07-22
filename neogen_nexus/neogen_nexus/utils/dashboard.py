# neogen_nexus/neogen_nexus/utils/dashboard.py

import frappe

@frappe.whitelist()
def taxa_conversao_orcamentos():
    total = frappe.db.count("Orcamento")
    aprovados = frappe.db.count("Orcamento", {"status": "Aprovado"})

    if not total:
        return 0

    taxa = (aprovados / total) * 100
    return round(taxa, 2)