# neogen_nexus/neogen_nexus/api.py
"""
API pública da NeoGen Nexus.

REST: POST /api/method/neogen_nexus.neogen_nexus.api.registrar_movimento_estoque
"""

import frappe
from frappe.utils import flt

from neogen_nexus.neogen_nexus.estoque import (
	MOVIMENTOS,
	atualizar_quantidade_no_item,
	company_do_armazem,
	opcoes_motivo,
	taxa_de_referencia,
)


@frappe.whitelist(methods=["POST"])
def registrar_movimento_estoque(
	item_code: str,
	purpose: str,
	qty: float,
	motivo: str,
	observacoes: str = "",
	warehouse: str | None = None,
) -> str:
	"""
	Cria e submete um Stock Entry de saída ou entrada avulsa de um item.

	purpose deve ser "Material Issue" (saída) ou "Material Receipt" (entrada).
	Se warehouse não for informado, usa o warehouse_estoque do Item.
	Preenche motivo_saida ou motivo_entrada conforme o purpose.
	Retorna o nome do Stock Entry criado.

	Pensado para ser chamado pelo botão no Item e, no futuro, por outros
	DocTypes (Venda PDV, Venda Online, Compra) ou via REST. Usa as permissões
	de quem chama: precisa poder criar e submeter Stock Entry.
	"""
	movimento = MOVIMENTOS.get(purpose)
	if not movimento:
		frappe.throw(f"purpose inválido: '{purpose}'. Use 'Material Issue' ou 'Material Receipt'.")

	qty = flt(qty)
	if qty <= 0:
		frappe.throw("A quantidade deve ser maior que zero.")

	opcoes = opcoes_motivo(movimento.campo_motivo)
	if motivo not in opcoes:
		frappe.throw(f"Motivo inválido: '{motivo}'. Opções: {', '.join(opcoes)}.")

	if not frappe.db.exists("Item", item_code):
		frappe.throw(f"Item '{item_code}' não encontrado.")
	frappe.has_permission("Item", "read", item_code, throw=True)

	item = frappe.get_doc("Item", item_code)
	if not item.is_stock_item:
		frappe.throw(f"O item '{item_code}' não é um item de estoque.")

	warehouse = warehouse or item.get("warehouse_estoque")
	if not warehouse:
		frappe.throw(
			f"Informe o armazém: o item '{item_code}' não tem armazém de estoque padrão (warehouse_estoque)."
		)

	linha = {
		"item_code": item.name,
		"qty": qty,
		"transfer_qty": qty,
		"uom": item.stock_uom,
		"stock_uom": item.stock_uom,
		"conversion_factor": 1,
		movimento.campo_armazem: warehouse,
	}
	if purpose == "Material Receipt":
		taxa = taxa_de_referencia(item, warehouse)
		if taxa:
			linha["basic_rate"] = taxa
		else:
			linha["allow_zero_valuation_rate"] = 1

	stock_entry = frappe.new_doc("Stock Entry")
	stock_entry.stock_entry_type = purpose
	stock_entry.purpose = purpose
	stock_entry.company = company_do_armazem(warehouse)
	stock_entry.set(movimento.campo_motivo, motivo)
	stock_entry.observacoes = observacoes or ""
	stock_entry.append("items", linha)
	stock_entry.insert()
	stock_entry.submit()

	atualizar_quantidade_no_item(item.name, warehouse)
	return stock_entry.name
