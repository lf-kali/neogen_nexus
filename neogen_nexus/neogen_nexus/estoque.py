# neogen_nexus/neogen_nexus/estoque.py
"""
Helpers de estoque compartilhados pelo hook do Item (item.py) e pela API
(api.py). Nada aqui é whitelisted.
"""

import frappe
from frappe.utils import flt

# purpose do Stock Entry -> campo de motivo e lado do armazém na linha do item.
# Os tipos de Stock Entry padrão do ERPNext têm o mesmo nome do purpose.
MOVIMENTOS = {
	"Material Issue": frappe._dict(campo_motivo="motivo_saida", campo_armazem="s_warehouse"),
	"Material Receipt": frappe._dict(campo_motivo="motivo_entrada", campo_armazem="t_warehouse"),
}


def opcoes_motivo(fieldname: str) -> list[str]:
	"""Opções válidas de motivo, lidas do próprio Custom Field (fonte única)."""
	df = frappe.get_meta("Stock Entry").get_field(fieldname)
	return [o.strip() for o in (df.options or "").split("\n") if o.strip()] if df else []


def saldo_no_armazem(item_code: str, warehouse: str) -> frappe._dict:
	"""Quantidade e valorização atuais do item no armazém, pelo Bin (razão de estoque)."""
	bin_ = frappe.db.get_value(
		"Bin",
		{"item_code": item_code, "warehouse": warehouse},
		["actual_qty", "valuation_rate"],
		as_dict=True,
	)
	return frappe._dict(qty=flt(bin_.actual_qty), valuation_rate=flt(bin_.valuation_rate)) if bin_ else frappe._dict(qty=0.0, valuation_rate=0.0)


def taxa_de_referencia(item, warehouse: str | None = None) -> float:
	"""
	Custo usado para valorizar entradas/reconciliações quando o ERPNext não tem
	uma valorização própria: 1º preço de compra do Item > valorização atual no
	armazém > valuation_rate do cadastro do Item. 0 se nada existir.
	"""
	for row in item.get("precos_compra") or []:
		if flt(row.price_list_rate) > 0:
			return flt(row.price_list_rate)

	if warehouse:
		atual = saldo_no_armazem(item.name, warehouse).valuation_rate
		if atual > 0:
			return atual

	return flt(item.get("valuation_rate"))


def company_do_armazem(warehouse: str) -> str:
	company = frappe.get_cached_value("Warehouse", warehouse, "company")
	if not company:
		frappe.throw(f"Armazém '{warehouse}' não encontrado ou sem empresa definida.")
	return company


def atualizar_quantidade_no_item(item_code: str, warehouse: str) -> None:
	"""
	Mantém o campo Item.quantidade igual ao razão de estoque depois de um
	movimento. db.set_value não dispara os hooks do Item (sem loop) nem muda
	o `modified`.
	"""
	item = frappe.db.get_value("Item", item_code, ["em_estoque", "warehouse_estoque"], as_dict=True)
	if item and item.em_estoque and item.warehouse_estoque == warehouse:
		frappe.db.set_value(
			"Item", item_code, "quantidade", saldo_no_armazem(item_code, warehouse).qty, update_modified=False
		)
