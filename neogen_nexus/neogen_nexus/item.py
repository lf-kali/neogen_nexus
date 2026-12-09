# neogen_nexus/neogen_nexus/item.py
"""
doc_events do Item (registrados em neogen_nexus/hooks.py).

- precos_compra / precos_venda  -> upsert de Item Price (buying / selling)
- em_estoque + quantidade       -> Stock Reconciliation (abertura ou ajuste)

Tratamento de erro (trade-off):
- Preços NÃO travam o salvamento: a falha é registrada no Error Log e o
  usuário vê um aviso. O upsert é idempotente e roda a cada save, então salvar
  de novo corrige.
- Estoque TRAVA por padrão (ESTOQUE_TRAVA_SALVAMENTO). Se a reconciliação
  falhasse em silêncio, o Item ficaria salvo dizendo "quantidade = X" sem o
  lançamento no razão, e a próxima edição compararia com esse valor errado.
  Mude para False para só registrar o erro e seguir.
"""

import frappe
from frappe.utils import flt

from neogen_nexus.neogen_nexus.estoque import (
	company_do_armazem,
	saldo_no_armazem,
	taxa_de_referencia,
)

ESTOQUE_TRAVA_SALVAMENTO = True

TABELAS_PRECO = (
	# (campo da tabela no Item, flag do Item Price)
	("precos_compra", "buying"),
	("precos_venda", "selling"),
)


# ─── validate ────────────────────────────────────────────────────────────────


def validate(doc, method=None):
	_validar_listas_de_preco(doc)

	if doc.get("em_estoque"):
		# Stock Reconciliation / Stock Entry só aceitam itens de estoque
		doc.is_stock_item = 1
		if flt(doc.get("quantidade")) < 0:
			frappe.throw("A quantidade em estoque não pode ser negativa.")


def _validar_listas_de_preco(doc):
	"""Cada lista de preço aparece no máximo uma vez (nas duas tabelas juntas),
	senão duas linhas disputariam o mesmo Item Price."""
	vistas = {}
	for tabela, _flag in TABELAS_PRECO:
		for row in doc.get(tabela) or []:
			if not row.price_list:
				continue
			if row.price_list in vistas:
				frappe.throw(
					f"A lista de preço '{row.price_list}' aparece mais de uma vez "
					f"(linhas {vistas[row.price_list]} e {tabela} #{row.idx})."
				)
			vistas[row.price_list] = f"{tabela} #{row.idx}"


# ─── on_update ───────────────────────────────────────────────────────────────


def on_update(doc, method=None):
	_sincronizar_precos(doc)
	_sincronizar_estoque(doc)


def _sincronizar_precos(doc):
	try:
		frappe.db.savepoint("nx_item_precos")
		for tabela, flag in TABELAS_PRECO:
			for row in doc.get(tabela) or []:
				if row.price_list:
					_upsert_item_price(doc.name, row.price_list, flt(row.price_list_rate), flag)
	except Exception:
		frappe.db.rollback(save_point="nx_item_precos")
		_descartar_ultima_mensagem()
		frappe.log_error(
			title=f"NeoGen Nexus: falha ao sincronizar preços do item {doc.name}",
			reference_doctype="Item",
			reference_name=doc.name,
		)
		frappe.msgprint(
			"O item foi salvo, mas os preços não foram sincronizados com as listas de preço. "
			"Detalhes no Error Log; salvar de novo tenta outra vez.",
			indicator="orange",
			alert=True,
		)


def _upsert_item_price(item_code, price_list, rate, flag):
	"""Casa por item_code + price_list. Respeita as permissões do usuário."""
	nome = frappe.db.get_value(
		"Item Price", {"item_code": item_code, "price_list": price_list}, "name", order_by="creation asc"
	)
	if nome:
		item_price = frappe.get_doc("Item Price", nome)
		if flt(item_price.price_list_rate) == rate and item_price.get(flag):
			return
		item_price.price_list_rate = rate
		item_price.set(flag, 1)
		item_price.save()
	else:
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": price_list,
				"price_list_rate": rate,
				flag: 1,
			}
		).insert()


def _sincronizar_estoque(doc):
	if not doc.get("em_estoque") or not doc.get("warehouse_estoque"):
		return

	novo = bool(doc.flags.in_insert)  # no on_update de um insert
	if not novo:
		antes = doc.get_doc_before_save()
		if antes and flt(antes.get("quantidade")) == flt(doc.quantidade) and antes.get("em_estoque"):
			return  # quantidade não mudou

	saldo = saldo_no_armazem(doc.name, doc.warehouse_estoque)
	if flt(doc.quantidade) == saldo.qty:
		return  # razão já está nessa quantidade (ex.: campo atualizado pelo onload)
	if novo and not flt(doc.quantidade):
		return  # item novo sem estoque inicial: nada a lançar

	try:
		_criar_reconciliacao(doc, abertura=novo, saldo=saldo)
	except Exception:
		if ESTOQUE_TRAVA_SALVAMENTO:
			raise
		_descartar_ultima_mensagem()
		frappe.log_error(
			title=f"NeoGen Nexus: falha ao lançar estoque do item {doc.name}",
			reference_doctype="Item",
			reference_name=doc.name,
		)
		frappe.msgprint(
			"O item foi salvo, mas a quantidade em estoque NÃO foi lançada. Detalhes no Error Log.",
			indicator="red",
			alert=True,
		)


def _criar_reconciliacao(doc, abertura, saldo):
	warehouse = doc.warehouse_estoque
	company = company_do_armazem(warehouse)

	sr = frappe.new_doc("Stock Reconciliation")
	sr.company = company
	sr.purpose = "Stock Reconciliation"

	if abertura:
		# Saldo de abertura vai contra a conta de abertura temporária (exigência
		# do ERPNext para purpose "Opening Stock"). Sem essa conta na empresa,
		# cai numa reconciliação comum contra a conta de ajuste de estoque.
		conta_abertura = frappe.db.get_value(
			"Account", {"company": company, "account_type": "Temporary", "is_group": 0}, "name"
		)
		if conta_abertura:
			sr.purpose = "Opening Stock"
			sr.expense_account = conta_abertura

	linha = {"item_code": doc.name, "warehouse": warehouse, "qty": flt(doc.quantidade)}
	if saldo.qty <= 0:
		# Sem estoque atual não há valorização para herdar: informa um custo.
		# Com estoque, deixa em branco e o ERPNext mantém a valorização atual.
		taxa = taxa_de_referencia(doc, warehouse)
		if taxa:
			linha["valuation_rate"] = taxa
		else:
			linha["allow_zero_valuation_rate"] = 1
	sr.append("items", linha)

	sr.insert()
	sr.submit()
	frappe.msgprint(
		f"Estoque lançado: {frappe.utils.get_link_to_form('Stock Reconciliation', sr.name)}",
		indicator="green",
		alert=True,
	)


# ─── onload ──────────────────────────────────────────────────────────────────


def onload(doc, method=None):
	"""Mostra no formulário a quantidade real do razão, não a última digitada:
	vendas, compras e Stock Entries mudam o saldo sem passar pelo Item."""
	if doc.get("em_estoque") and doc.get("warehouse_estoque"):
		doc.quantidade = saldo_no_armazem(doc.name, doc.warehouse_estoque).qty


def _descartar_ultima_mensagem():
	"""Um frappe.throw capturado ainda deixaria o diálogo de erro na tela."""
	if hasattr(frappe, "clear_last_message"):
		frappe.clear_last_message()
