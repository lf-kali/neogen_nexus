# neogen_nexus/neogen_nexus/api.py
"""
API pública da NeoGen Nexus.

REST: POST /api/method/neogen_nexus.neogen_nexus.api.registrar_movimento_estoque

Permissões: a API NÃO depende das permissões de Stock Entry / Stock
Reconciliation de quem chama. Ela faz a própria checagem (papéis por tipo de
movimento + regra da OS para o Técnico) e só então cria os documentos com
ignore_permissions. Por isso Vendedor e Técnico conseguem movimentar estoque
sem ganhar acesso ao Stock Entry no desk.
"""

import frappe
from frappe.utils import flt
from ogun.ogun.utils.permissions import (
	GESTOR,
	OS_DOCTYPE,
	STATUS_EM_ANDAMENTO,
	TECNICO,
	VENDEDOR,
	is_tecnico_only,
	os_has_permission,
)

from neogen_nexus.neogen_nexus.estoque import (
	MOVIMENTOS,
	atualizar_campos_do_item,
	atualizar_quantidade_no_item,
	criar_reconciliacao,
	opcoes_motivo,
	preencher_auditoria,
	saldo_no_armazem,
	stock_entry_type_por_purpose,
	taxa_de_referencia,
	tem_saldo_em_algum_armazem,
	validar_armazem,
)

SYSTEM_MANAGER = "System Manager"

# Papéis que podem fazer cada tipo de movimento (basta ter um deles).
# O formulário do Item recebe este mapa no onload para decidir quais botões
# mostrar, mas a checagem que vale é a daqui.
PAPEIS_POR_MOVIMENTO = {
	"saida": {GESTOR, SYSTEM_MANAGER, VENDEDOR, TECNICO},
	"entrada": {GESTOR, SYSTEM_MANAGER, VENDEDOR, TECNICO},
	"transferencia": {GESTOR, SYSTEM_MANAGER},
	"ajuste": {GESTOR, SYSTEM_MANAGER},
}


@frappe.whitelist(methods=["POST"])
def registrar_movimento_estoque(
	item_code: str,
	tipo: str,
	qty: float,
	motivo: str | None = None,
	observacoes: str | None = None,
	warehouse: str | None = None,
	warehouse_destino: str | None = None,
	ordem_servico: str | None = None,
) -> dict:
	"""
	Registra um movimento de estoque de um item e devolve o novo estado.

	tipo:
	- "saida"         -> Stock Entry (Material Issue). Exige motivo (motivo_saida).
	- "entrada"       -> Stock Entry (Material Receipt). Exige motivo (motivo_entrada).
	- "transferencia" -> Stock Entry (Material Transfer) de `warehouse` para
	                     `warehouse_destino`. Se a origem for o armazém de estoque
	                     do Item, o Item passa a apontar para o destino.
	- "ajuste"        -> Stock Reconciliation deixando o saldo igual a `qty`
	                     (contagem física; aceita 0).

	warehouse: armazém de origem (saída/transferência/ajuste) ou de destino
	(entrada). Em branco, usa o warehouse_estoque do Item.

	ordem_servico: OS ligada ao movimento (não vale para ajuste). Obrigatória
	quando quem chama é Técnico (sem ser Gestor/System Manager): a OS precisa
	estar "Em andamento" e atribuída a ele.

	Retorna {doctype, name, quantidade, warehouse_estoque, tem_saldo}, onde
	quantidade é o saldo do Item no seu armazém de estoque após o movimento.
	"""
	cfg = MOVIMENTOS.get(tipo)
	if not cfg:
		frappe.throw(f"Tipo de movimento inválido: '{tipo}'. Use: {', '.join(MOVIMENTOS)}.")

	_checar_papel(tipo)

	qty = flt(qty)
	if tipo == "ajuste":
		if qty < 0:
			frappe.throw("A quantidade contada não pode ser negativa.")
	elif qty <= 0:
		frappe.throw("A quantidade deve ser maior que zero.")

	item = _carregar_item(item_code)

	warehouse = warehouse or item.get("warehouse_estoque")
	if not warehouse:
		frappe.throw(
			f"Informe o armazém: o item '{item.name}' não tem armazém de estoque (warehouse_estoque)."
		)
	company = validar_armazem(warehouse)

	if cfg.campo_motivo:
		opcoes = opcoes_motivo(cfg.campo_motivo)
		if motivo not in opcoes:
			frappe.throw(f"Motivo inválido: '{motivo or ''}'. Opções: {', '.join(opcoes)}.")

	ordem_servico = _checar_ordem_servico(tipo, ordem_servico)

	if tipo == "ajuste":
		if saldo_no_armazem(item.name, warehouse).qty == qty:
			frappe.throw(f"O saldo em '{warehouse}' já é {qty:g}: não há o que ajustar.")
		doc = criar_reconciliacao(item, warehouse, qty, ignore_permissions=True, observacoes=observacoes)
	else:
		destino = None
		if tipo == "transferencia":
			destino = _checar_destino(warehouse, warehouse_destino, company)
		doc = _criar_stock_entry(
			item, tipo, cfg, qty, company, warehouse, destino, motivo, observacoes, ordem_servico
		)

	# Mantém o cadastro do Item coerente com o razão. A transferência que sai
	# do armazém de estoque do Item muda esse armazém para o destino.
	armazem_do_item = item.get("warehouse_estoque")
	if tipo == "transferencia" and warehouse == armazem_do_item:
		armazem_do_item = destino
		atualizar_campos_do_item(item.name, warehouse_estoque=destino)
	quantidade = atualizar_quantidade_no_item(item.name, armazem_do_item) if armazem_do_item else 0.0

	return {
		"doctype": doc.doctype,
		"name": doc.name,
		"warehouse_estoque": armazem_do_item,
		"quantidade": quantidade,
		"tem_saldo": tem_saldo_em_algum_armazem(item.name),
	}


# ─── checagens ───────────────────────────────────────────────────────────────


def _checar_papel(tipo: str) -> None:
	permitidos = PAPEIS_POR_MOVIMENTO[tipo]
	if not permitidos.intersection(frappe.get_roles()):
		frappe.throw(
			f"Você não tem permissão para registrar '{tipo}' de estoque. "
			f"Papéis permitidos: {', '.join(sorted(permitidos))}.",
			frappe.PermissionError,
		)


def _carregar_item(item_code: str):
	if not item_code or not frappe.db.exists("Item", item_code):
		frappe.throw(f"Item '{item_code}' não encontrado.")
	frappe.has_permission("Item", "read", item_code, throw=True)

	item = frappe.get_doc("Item", item_code)
	if not item.get("em_estoque"):
		frappe.throw(f"O item '{item_code}' não controla estoque. Marque 'Controlar estoque' no cadastro.")
	if item.get("disabled"):
		frappe.throw(f"O item '{item_code}' está desativado.")
	return item


def _checar_ordem_servico(tipo: str, ordem_servico: str | None) -> str | None:
	"""
	Técnico (sem papel superior) só movimenta estoque ligado a uma OS dele.
	A regra "Em andamento + atribuída a ele" é a mesma das permissões de linha
	do Ogun (os_has_permission), reaproveitada aqui.
	"""
	tecnico = is_tecnico_only()

	if tipo == "ajuste":
		if ordem_servico:
			frappe.throw("Ajuste de estoque não é ligado a Ordem de Serviço.")
		return None

	if not ordem_servico:
		if tecnico:
			frappe.throw(
				"Técnicos só podem movimentar estoque informando a Ordem de Serviço "
				f'("{STATUS_EM_ANDAMENTO}" e atribuída a você).',
				frappe.PermissionError,
			)
		return None

	if not frappe.db.exists(OS_DOCTYPE, ordem_servico):
		frappe.throw(f"Ordem de Serviço '{ordem_servico}' não encontrada.")

	if tecnico and not os_has_permission(frappe._dict(name=ordem_servico), "write"):
		frappe.throw(
			f"A Ordem de Serviço '{ordem_servico}' não está \"{STATUS_EM_ANDAMENTO}\" "
			"ou não está atribuída a você.",
			frappe.PermissionError,
		)
	return ordem_servico


def _checar_destino(origem: str, destino: str | None, company: str) -> str:
	if not destino:
		frappe.throw("Informe o armazém de destino da transferência.")
	if destino == origem:
		frappe.throw("O armazém de destino precisa ser diferente do de origem.")
	if validar_armazem(destino) != company:
		frappe.throw("Origem e destino precisam ser armazéns da mesma empresa.")
	return destino


# ─── criação ─────────────────────────────────────────────────────────────────


def _criar_stock_entry(item, tipo, cfg, qty, company, warehouse, destino, motivo, observacoes, ordem_servico):
	se = frappe.new_doc("Stock Entry")
	se.stock_entry_type = stock_entry_type_por_purpose(cfg.purpose)
	se.purpose = cfg.purpose
	se.company = company
	if cfg.campo_motivo:
		se.set(cfg.campo_motivo, motivo)
	if ordem_servico:
		se.ordem_servico = ordem_servico
	preencher_auditoria(se, observacoes)

	linha = {
		"item_code": item.name,
		"qty": qty,
		"transfer_qty": qty,
		"uom": item.stock_uom,
		"stock_uom": item.stock_uom,
		"conversion_factor": 1,
	}
	if cfg.origem:
		linha[cfg.origem] = warehouse
	if cfg.destino:
		linha[cfg.destino] = destino if tipo == "transferencia" else warehouse
	if tipo == "entrada":
		taxa = taxa_de_referencia(item, warehouse)
		if taxa:
			linha["basic_rate"] = taxa
		else:
			linha["allow_zero_valuation_rate"] = 1
	se.append("items", linha)

	se.flags.ignore_permissions = True
	se.insert()
	se.submit()
	return se
