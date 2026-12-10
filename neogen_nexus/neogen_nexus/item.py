# neogen_nexus/neogen_nexus/item.py
"""
doc_events do Item (registrados em neogen_nexus/hooks.py).

Modelo:
- Preços: cada linha de precos_compra / precos_venda vira um Item Price
  (upsert a cada save). Linha removida apaga o Item Price daquela lista.
  Falha aqui NÃO trava o save: vai para o Error Log e salvar de novo corrige.
- Estoque: o save do Item só mexe em estoque na CRIAÇÃO (after_insert),
  lançando a quantidade inicial. Se esse lançamento falhar, a exceção sobe e
  a transação inteira é desfeita: o Item não existe sem o estoque que diz ter.
  Depois disso, toda movimentação passa por
  neogen_nexus.neogen_nexus.api.registrar_movimento_estoque.
- Os campos nativos opening_stock / valuation_rate / standard_rate ficam
  ocultos (Property Setters) e bloqueados aqui, porque lançariam estoque e
  preço por fora das tabelas da NeoGen (lançamento em dobro).
- "Controlar estoque" (em_estoque) é o único checkbox de estoque: o nativo
  is_stock_item ("Maintain Stock") fica oculto e é sempre copiado dele.
"""

import frappe
from frappe.utils import flt

from neogen_nexus.neogen_nexus.api import PAPEIS_POR_MOVIMENTO
from neogen_nexus.neogen_nexus.estoque import (
	MOVIMENTOS,
	criar_reconciliacao,
	opcoes_motivo,
	saldo_no_armazem,
	tem_saldo_em_algum_armazem,
)

TABELAS_PRECO = (
	# (campo da tabela no Item, flag do Item Price)
	("precos_compra", "buying"),
	("precos_venda", "selling"),
)

CAMPOS_NATIVOS_BLOQUEADOS = {
	"opening_stock": "Estoque de abertura",
	"valuation_rate": "Taxa de valorização",
	"standard_rate": "Preço de venda padrão",
}


# ─── before_validate: um checkbox só para estoque ────────────────────────────


def before_validate(doc, method=None):
	"""
	Copia em_estoque para o nativo is_stock_item. Roda antes do validate do
	ERPNext, que então já enxerga o valor certo (e o cant_change dele não
	dispara com mensagem em inglês: o bloqueio abaixo vem antes).
	"""
	controla = 1 if doc.get("em_estoque") else 0

	if not controla and not doc.is_new():
		_bloquear_desligar_estoque_com_historico(doc)

	doc.is_stock_item = controla


def _bloquear_desligar_estoque_com_historico(doc):
	controlava = frappe.db.get_value("Item", doc.name, "is_stock_item")
	if not controlava:
		return

	# Mesma checagem que o ERPNext usa para travar is_stock_item (Item.cant_change):
	# notas, recebimentos, Stock Entries, reconciliações, pedidos, BOM etc.
	vinculado = doc._get_linked_submitted_documents(["is_stock_item"])
	if vinculado:
		frappe.throw(
			"Este item já tem movimentações de estoque registradas, então não é possível "
			"desmarcar 'Controlar estoque'. Exemplo de documento vinculado: "
			f"{frappe.get_desk_link(vinculado['doctype'], vinculado['docname'])}.",
			title="Item com histórico de estoque",
		)


# ─── validate ────────────────────────────────────────────────────────────────


def validate(doc, method=None):
	antes = None if doc.is_new() else doc.get_doc_before_save()

	_bloquear_campos_nativos(doc, antes)
	_validar_listas_de_preco(doc)

	if antes is None:
		if flt(doc.get("quantidade")) < 0:
			frappe.throw("A quantidade em estoque não pode ser negativa.")
		if not doc.get("em_estoque"):
			doc.quantidade = 0
	else:
		_validar_troca_de_armazem(doc, antes)
		_ignorar_mudanca_de_quantidade(doc, antes)


def _bloquear_campos_nativos(doc, antes):
	"""
	Bloqueia os campos nativos que criariam estoque/preço por fora das tabelas
	da NeoGen. Num Item já salvo, só bloqueia se o valor MUDOU: itens antigos
	com esses campos preenchidos continuam salvando.
	"""
	for campo, rotulo in CAMPOS_NATIVOS_BLOQUEADOS.items():
		valor = flt(doc.get(campo))
		if not valor:
			continue
		if antes is not None and flt(antes.get(campo)) == valor:
			continue
		frappe.throw(
			f"O campo nativo '{rotulo}' ({campo}) não é usado neste sistema. "
			"Estoque e preço são geridos pelas tabelas da NeoGen: use 'Preços de compra' / "
			"'Preços de venda' e 'Controlar estoque' + 'Quantidade em estoque'."
		)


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


def _validar_troca_de_armazem(doc, antes):
	if not antes.get("warehouse_estoque") or doc.get("warehouse_estoque") == antes.get("warehouse_estoque"):
		return
	if tem_saldo_em_algum_armazem(doc.name):
		frappe.throw(
			"Este item já tem saldo em estoque, então o armazém não pode ser trocado no cadastro. "
			"Use o botão 'Transferir' para mover o estoque para outro armazém."
		)


def _ignorar_mudanca_de_quantidade(doc, antes):
	"""
	Depois da criação, `quantidade` é só leitura: o valor que vale é o do razão
	(Bin). Qualquer valor enviado é descartado (não rejeitado, porque o
	formulário reenvia o valor que o onload mostrou, que pode diferir do que
	está gravado no banco).
	"""
	if doc.get("em_estoque") and doc.get("warehouse_estoque"):
		real = saldo_no_armazem(doc.name, doc.warehouse_estoque).qty
	else:
		real = flt(antes.get("quantidade"))

	enviado = flt(doc.get("quantidade"))
	if enviado not in (real, flt(antes.get("quantidade"))):
		frappe.msgprint(
			"A quantidade em estoque não é alterada pelo cadastro do item e foi ignorada. "
			"Use os botões de estoque (entrada, saída, transferir ou ajustar).",
			indicator="orange",
			alert=True,
		)
	doc.quantidade = real


# ─── after_insert: estoque inicial ───────────────────────────────────────────


def after_insert(doc, method=None):
	"""
	Lança o estoque inicial. Sem try/except de propósito: se falhar, a
	exceção sobe e o Frappe desfaz a transação, inclusive o próprio Item.
	Usa as permissões de quem está criando o Item.
	"""
	if not doc.get("em_estoque") or not doc.get("warehouse_estoque"):
		return
	if flt(doc.get("quantidade")) <= 0:
		return

	sr = criar_reconciliacao(
		doc,
		doc.warehouse_estoque,
		flt(doc.quantidade),
		abertura=True,
		observacoes="Estoque inicial lançado na criação do item.",
	)
	frappe.msgprint(
		f"Estoque inicial lançado: {frappe.utils.get_link_to_form(sr.doctype, sr.name)}",
		indicator="green",
		alert=True,
	)


# ─── on_update: preços ───────────────────────────────────────────────────────


def on_update(doc, method=None):
	_sincronizar_precos(doc)


def _sincronizar_precos(doc):
	try:
		frappe.db.savepoint("nx_item_precos")

		atuais = set()
		for tabela, flag in TABELAS_PRECO:
			for row in doc.get(tabela) or []:
				if row.price_list:
					_upsert_item_price(doc.name, row.price_list, flt(row.price_list_rate), flag)
					atuais.add(row.price_list)

		# Só apaga Item Price de listas que ESTAVAM nas tabelas antes deste
		# save (o sync gerenciava). Item Price de outras listas nunca é tocado.
		antes = None if doc.flags.in_insert else doc.get_doc_before_save()
		if antes:
			anteriores = {
				row.price_list
				for tabela, _flag in TABELAS_PRECO
				for row in antes.get(tabela) or []
				if row.price_list
			}
			for price_list in anteriores - atuais:
				_apagar_item_price(doc.name, price_list)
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


def _filtros_item_price(item_code, price_list):
	"""
	Item Price "genérico" do item na lista, que é o que o sync gerencia.
	Preços específicos de cliente, fornecedor ou lote ficam de fora.
	"""
	filtros = {"item_code": item_code, "price_list": price_list}
	meta = frappe.get_meta("Item Price")
	for campo in ("customer", "supplier", "batch_no"):
		if meta.has_field(campo):
			filtros[campo] = ("is", "not set")
	return filtros


def _upsert_item_price(item_code, price_list, rate, flag):
	"""Casa por item_code + price_list. Respeita as permissões do usuário."""
	nome = frappe.db.get_value(
		"Item Price", _filtros_item_price(item_code, price_list), "name", order_by="creation asc"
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


def _apagar_item_price(item_code, price_list):
	for nome in frappe.get_all(
		"Item Price", filters=_filtros_item_price(item_code, price_list), pluck="name"
	):
		frappe.delete_doc("Item Price", nome)


# ─── onload ──────────────────────────────────────────────────────────────────


def onload(doc, method=None):
	"""
	- Mostra a quantidade real do razão (Bin), não a última gravada: vendas,
	  compras e Stock Entries mudam o saldo sem passar pelo Item. A leitura do
	  Bin é direta no banco, então funciona para qualquer papel que abra o Item.
	- Manda para o formulário o que os botões de estoque precisam: se o item
	  tem saldo (trava o armazém), papéis por movimento e opções de motivo.
	"""
	if doc.get("em_estoque") and doc.get("warehouse_estoque"):
		doc.quantidade = saldo_no_armazem(doc.name, doc.warehouse_estoque).qty

	doc.set_onload("nx_tem_saldo", tem_saldo_em_algum_armazem(doc.name))
	doc.set_onload(
		"nx_papeis_movimento", {tipo: sorted(papeis) for tipo, papeis in PAPEIS_POR_MOVIMENTO.items()}
	)
	doc.set_onload(
		"nx_motivos",
		{tipo: opcoes_motivo(cfg.campo_motivo) for tipo, cfg in MOVIMENTOS.items() if cfg.campo_motivo},
	)


def _descartar_ultima_mensagem():
	"""Um frappe.throw capturado ainda deixaria o diálogo de erro na tela."""
	if hasattr(frappe, "clear_last_message"):
		frappe.clear_last_message()
