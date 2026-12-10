# neogen_nexus/neogen_nexus/estoque.py
"""
Helpers de estoque compartilhados pelo hook do Item (item.py) e pela API
(api.py). Nada aqui é whitelisted nem checa papéis: quem chama decide.
"""

import frappe
from frappe.utils import flt

# Tipos de movimento aceitos pela API.
# - purpose: purpose do Stock Entry (o Stock Entry Type é achado por ele);
#   None = Stock Reconciliation.
# - campo_motivo: Custom Field do Stock Entry que guarda o motivo (se houver).
# - origem / destino: campo do armazém na linha do Stock Entry.
MOVIMENTOS = {
	"saida": frappe._dict(
		purpose="Material Issue", campo_motivo="motivo_saida", origem="s_warehouse", destino=None
	),
	"entrada": frappe._dict(
		purpose="Material Receipt", campo_motivo="motivo_entrada", origem=None, destino="t_warehouse"
	),
	"transferencia": frappe._dict(
		purpose="Material Transfer", campo_motivo=None, origem="s_warehouse", destino="t_warehouse"
	),
	"ajuste": frappe._dict(purpose=None, campo_motivo=None, origem=None, destino=None),
}


def opcoes_motivo(fieldname: str) -> list[str]:
	"""Opções válidas de motivo, lidas do próprio Custom Field (fonte única)."""
	df = frappe.get_meta("Stock Entry").get_field(fieldname)
	return [o.strip() for o in (df.options or "").split("\n") if o.strip()] if df else []


def stock_entry_type_por_purpose(purpose: str) -> str:
	"""
	Stock Entry Type pelo purpose, não pelo nome (o site pode ter renomeado ou
	traduzido os tipos). Prefere o tipo que tem o mesmo nome do purpose (o
	padrão do ERPNext) e evita os tipos "em trânsito" (add_to_transit).
	"""
	filtros = {"purpose": purpose}
	if frappe.get_meta("Stock Entry Type").has_field("add_to_transit"):
		filtros["add_to_transit"] = 0

	tipos = frappe.get_all("Stock Entry Type", filters=filtros, pluck="name", order_by="creation asc")
	if not tipos:
		frappe.throw(
			f"Nenhum Stock Entry Type com purpose '{purpose}' foi encontrado. "
			"Crie um em Estoque > Stock Entry Type."
		)
	return purpose if purpose in tipos else tipos[0]


def saldo_no_armazem(item_code: str, warehouse: str) -> frappe._dict:
	"""Quantidade e valorização atuais do item no armazém, pelo Bin (razão de estoque).
	Lê direto do banco, sem checar permissão: funciona para qualquer papel."""
	bin_ = frappe.db.get_value(
		"Bin",
		{"item_code": item_code, "warehouse": warehouse},
		["actual_qty", "valuation_rate"],
		as_dict=True,
	)
	if not bin_:
		return frappe._dict(qty=0.0, valuation_rate=0.0)
	return frappe._dict(qty=flt(bin_.actual_qty), valuation_rate=flt(bin_.valuation_rate))


def tem_saldo_em_algum_armazem(item_code: str) -> bool:
	return bool(frappe.db.exists("Bin", {"item_code": item_code, "actual_qty": ["!=", 0]}))


def taxa_de_referencia(item, warehouse: str | None = None) -> float:
	"""
	Custo usado para valorizar entradas/reconciliações quando o ERPNext não tem
	uma valorização própria: 1º preço de compra do Item > valorização atual no
	armazém > valuation_rate do cadastro do Item (legado). 0 se nada existir.
	"""
	for row in item.get("precos_compra") or []:
		if flt(row.price_list_rate) > 0:
			return flt(row.price_list_rate)

	if warehouse:
		atual = saldo_no_armazem(item.name, warehouse).valuation_rate
		if atual > 0:
			return atual

	return flt(item.get("valuation_rate"))


def validar_armazem(warehouse: str) -> str:
	"""Armazém existe, não é grupo nem está desativado. Devolve a empresa dele."""
	campos = ["company", "is_group"]
	if frappe.get_meta("Warehouse").has_field("disabled"):
		campos.append("disabled")

	dados = frappe.db.get_value("Warehouse", warehouse, campos, as_dict=True)
	if not dados:
		frappe.throw(f"Armazém '{warehouse}' não encontrado.")
	if dados.is_group:
		frappe.throw(f"O armazém '{warehouse}' é um grupo; escolha um armazém de verdade.")
	if dados.get("disabled"):
		frappe.throw(f"O armazém '{warehouse}' está desativado.")
	if not dados.company:
		frappe.throw(f"O armazém '{warehouse}' não tem empresa definida.")
	return dados.company


def preencher_auditoria(doc, observacoes: str | None = None) -> None:
	"""Grava quem registrou o movimento e as observações, se os campos existirem."""
	meta = frappe.get_meta(doc.doctype)
	if meta.has_field("registrado_por"):
		doc.registrado_por = frappe.session.user
	if observacoes and meta.has_field("observacoes"):
		doc.observacoes = observacoes


def criar_reconciliacao(
	item,
	warehouse: str,
	qty: float,
	abertura: bool = False,
	ignore_permissions: bool = False,
	observacoes: str | None = None,
):
	"""
	Cria e submete um Stock Reconciliation deixando o item com `qty` no armazém.

	abertura=True usa o purpose "Opening Stock" contra a conta de abertura
	temporária, se a empresa tiver uma; senão cai numa reconciliação comum
	(conta de ajuste de estoque da empresa).
	"""
	company = validar_armazem(warehouse)
	saldo = saldo_no_armazem(item.name, warehouse)

	sr = frappe.new_doc("Stock Reconciliation")
	sr.company = company
	sr.purpose = "Stock Reconciliation"

	if abertura:
		conta_abertura = frappe.db.get_value(
			"Account", {"company": company, "account_type": "Temporary", "is_group": 0}, "name"
		)
		if conta_abertura:
			sr.purpose = "Opening Stock"
			sr.expense_account = conta_abertura

	linha = {"item_code": item.name, "warehouse": warehouse, "qty": flt(qty)}
	if saldo.qty <= 0:
		# Sem estoque atual não há valorização para herdar: informa um custo.
		# Com estoque, deixa em branco e o ERPNext mantém a valorização atual.
		taxa = taxa_de_referencia(item, warehouse)
		if taxa:
			linha["valuation_rate"] = taxa
		else:
			linha["allow_zero_valuation_rate"] = 1
	sr.append("items", linha)
	preencher_auditoria(sr, observacoes)

	sr.flags.ignore_permissions = ignore_permissions
	sr.insert()
	sr.submit()
	return sr


def atualizar_campos_do_item(item_code: str, **valores) -> None:
	"""
	Grava campos do Item sem disparar os hooks dele (sem loop) e sem mudar o
	`modified` (o formulário aberto não fica "desatualizado").
	"""
	frappe.db.set_value("Item", item_code, valores, update_modified=False)


def atualizar_quantidade_no_item(item_code: str, warehouse: str) -> float:
	"""
	Mantém Item.quantidade igual ao razão depois de um movimento, se o
	armazém for o armazém de estoque do Item. Devolve o saldo do armazém.
	"""
	saldo = saldo_no_armazem(item_code, warehouse).qty
	item = frappe.db.get_value("Item", item_code, ["em_estoque", "warehouse_estoque"], as_dict=True)
	if item and item.em_estoque and item.warehouse_estoque == warehouse:
		atualizar_campos_do_item(item_code, quantidade=saldo)
	return saldo
