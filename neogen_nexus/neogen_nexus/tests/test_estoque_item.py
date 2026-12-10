# neogen_nexus/neogen_nexus/tests/test_estoque_item.py
"""
Testes de preço e estoque no Item e da API registrar_movimento_estoque.

Rodar:  bench --site <site de dev> run-tests --app neogen_nexus

Pré-requisitos do site: ERPNext com o setup wizard concluído (uma Company com
contas de estoque) e o Ogun migrado (papéis Gestor/Técnico/Vendedor e a
leitura de Item concedida a Técnico e Vendedor pelo after_migrate do Ogun).
Os registros de apoio (armazéns, listas de preço, usuários) são criados aqui
com nomes "NX Teste ..." e reaproveitados entre execuções.
"""

import unittest
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from neogen_nexus.neogen_nexus.api import registrar_movimento_estoque
from neogen_nexus.neogen_nexus.estoque import saldo_no_armazem

PL_COMPRA = "NX Teste Compra"
PL_VENDA = "NX Teste Venda"
PL_VENDA_2 = "NX Teste Venda 2"
PL_AVULSA = "NX Teste Avulsa"

USUARIO_VENDEDOR = "nx-vendedor@teste.local"
USUARIO_TECNICO = "nx-tecnico@teste.local"
USUARIO_TECNICO_2 = "nx-tecnico-2@teste.local"


class TestEstoqueItem(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")

		cls.company = frappe.defaults.get_global_default("company") or frappe.db.get_value(
			"Company", {}, "name"
		)
		if not cls.company:
			raise unittest.SkipTest("Site sem Company: conclua o setup wizard do ERPNext.")

		abbr = frappe.get_cached_value("Company", cls.company, "abbr")
		cls.moeda = frappe.get_cached_value("Company", cls.company, "default_currency")
		cls.armazem_a = _armazem("NX Teste A", cls.company, abbr)
		cls.armazem_b = _armazem("NX Teste B", cls.company, abbr)

		_price_list(PL_COMPRA, cls.moeda, buying=1)
		for nome in (PL_VENDA, PL_VENDA_2, PL_AVULSA):
			_price_list(nome, cls.moeda, selling=1)

		cls.item_group = _item_group("NX Teste")
		cls.uom = "Nos" if frappe.db.exists("UOM", "Nos") else _uom("NX Un")

		_usuario(USUARIO_VENDEDOR, ["Vendedor"])
		_usuario(USUARIO_TECNICO, ["Técnico"])
		_usuario(USUARIO_TECNICO_2, ["Técnico"])

	def tearDown(self):
		frappe.set_user("Administrator")

	# ─── helpers ─────────────────────────────────────────────────────────

	def novo_item(self, **campos):
		dados = {
			"doctype": "Item",
			"item_code": "NX-TESTE-" + frappe.generate_hash(length=8).upper(),
			"item_group": self.item_group,
			"stock_uom": self.uom,
			"precos_compra": [{"price_list": PL_COMPRA, "price_list_rate": 10}],
		}
		dados.update(campos)
		dados.setdefault("item_name", dados["item_code"])
		return frappe.get_doc(dados).insert()

	def item_com_estoque(self, qty=10):
		return self.novo_item(em_estoque=1, warehouse_estoque=self.armazem_a, quantidade=qty)

	def saldo(self, item_code, armazem=None):
		return saldo_no_armazem(item_code, armazem or self.armazem_a).qty

	def nova_os(self, tecnico, status="Em andamento"):
		item_servico = self.novo_item(precos_compra=[])
		os_doc = frappe.get_doc(
			{
				"doctype": "Ordem De Servico",
				"status": status,
				"tecnico_responsavel": tecnico,
				"itens": [{"item_code": item_servico.name, "qty": 1, "rate": 1}],
			}
		)
		# Campos de dispositivo/cliente não importam para estes testes.
		os_doc.flags.ignore_mandatory = True
		os_doc.flags.ignore_permissions = True
		return os_doc.insert()

	def contar_lancamentos(self, item_code):
		"""Documentos de estoque submetidos do item (reconciliação ou Stock Entry)."""
		return frappe.db.count(
			"Stock Ledger Entry", {"item_code": item_code, "is_cancelled": 0}
		)

	# ─── criação e edição do Item ────────────────────────────────────────

	def test_criacao_com_estoque_inicial_gera_lancamento(self):
		item = self.item_com_estoque(10)

		self.assertEqual(self.saldo(item.name), 10)
		self.assertEqual(self.contar_lancamentos(item.name), 1)

	def test_estoque_inicial_sem_conta_de_abertura_num_site_sem_lancamentos(self):
		# Num site sem nenhum lançamento, o ERPNext trata a reconciliação como
		# abertura e recusa a conta de ajuste. Sem conta de abertura, o estoque
		# inicial vira uma Entrada de Material (como o opening_stock nativo).
		with (
			patch("neogen_nexus.neogen_nexus.estoque._site_tem_lancamento_de_estoque", return_value=False),
			patch("neogen_nexus.neogen_nexus.estoque._conta_de_abertura", return_value=None),
		):
			item = self.item_com_estoque(7)

		self.assertEqual(self.saldo(item.name), 7)
		self.assertTrue(
			frappe.db.exists(
				"Stock Entry Detail", {"item_code": item.name, "docstatus": 1, "t_warehouse": self.armazem_a}
			)
		)
		self.assertFalse(frappe.db.exists("Stock Reconciliation Item", {"item_code": item.name}))

	def test_ajuste_num_site_sem_lancamentos_e_sem_conta_de_abertura(self):
		item = self.novo_item(em_estoque=1, warehouse_estoque=self.armazem_a, quantidade=0)
		with (
			patch("neogen_nexus.neogen_nexus.estoque._site_tem_lancamento_de_estoque", return_value=False),
			patch("neogen_nexus.neogen_nexus.estoque._conta_de_abertura", return_value=None),
		):
			res = registrar_movimento_estoque(item.name, "ajuste", 4)

		self.assertEqual(res["doctype"], "Stock Entry")
		self.assertEqual(self.saldo(item.name), 4)

	def test_falha_no_estoque_inicial_desfaz_o_item(self):
		codigo = "NX-TESTE-" + frappe.generate_hash(length=8).upper()
		frappe.db.savepoint("nx_teste_rollback")

		with patch(
			"neogen_nexus.neogen_nexus.item.criar_reconciliacao",
			side_effect=frappe.ValidationError("falha simulada no estoque"),
		):
			# A exceção precisa subir (não pode ser engolida pelo hook)...
			with self.assertRaises(frappe.ValidationError):
				self.novo_item(item_code=codigo, em_estoque=1, warehouse_estoque=self.armazem_a, quantidade=5)

		# ...para o Frappe desfazer a transação, como faz numa requisição.
		frappe.db.rollback(save_point="nx_teste_rollback")
		self.assertFalse(frappe.db.exists("Item", codigo))

	def test_editar_quantidade_depois_da_criacao_nao_lanca(self):
		item = self.item_com_estoque(10)
		antes = self.contar_lancamentos(item.name)

		item.reload()
		item.quantidade = 99
		item.save()

		self.assertEqual(self.contar_lancamentos(item.name), antes)
		self.assertEqual(self.saldo(item.name), 10)
		self.assertEqual(frappe.db.get_value("Item", item.name, "quantidade"), 10)

	def test_trocar_armazem_com_saldo_da_erro(self):
		item = self.item_com_estoque(3)
		item.reload()
		item.warehouse_estoque = self.armazem_b
		with self.assertRaisesRegex(frappe.ValidationError, "Transferir"):
			item.save()

	# ─── "Controlar estoque" manda no is_stock_item ──────────────────────

	def test_sem_controlar_estoque_o_item_nao_e_de_estoque(self):
		# O padrão do ERPNext é is_stock_item=1; em_estoque desligado vence.
		item = self.novo_item(is_stock_item=1)
		self.assertEqual(item.is_stock_item, 0)

	def test_controlar_estoque_liga_is_stock_item(self):
		item = self.novo_item(em_estoque=1, warehouse_estoque=self.armazem_a, quantidade=0)
		self.assertEqual(item.is_stock_item, 1)

	def test_desmarcar_controlar_estoque_sem_historico_desliga(self):
		item = self.novo_item(em_estoque=1, warehouse_estoque=self.armazem_a, quantidade=0)
		item.reload()
		item.em_estoque = 0
		item.save()
		self.assertEqual(frappe.db.get_value("Item", item.name, "is_stock_item"), 0)

	def test_desmarcar_controlar_estoque_com_historico_bloqueia(self):
		item = self.item_com_estoque(5)
		item.reload()
		item.em_estoque = 0
		with self.assertRaisesRegex(frappe.ValidationError, "Controlar estoque"):
			item.save()
		self.assertEqual(frappe.db.get_value("Item", item.name, "is_stock_item"), 1)

	def test_opening_stock_preenchido_da_erro(self):
		with self.assertRaisesRegex(frappe.ValidationError, "opening_stock"):
			self.novo_item(opening_stock=5)

	def test_item_legado_com_campo_nativo_continua_salvando(self):
		item = self.novo_item()
		frappe.db.set_value("Item", item.name, "valuation_rate", 7)
		item.reload()
		item.description = "editado"
		item.save()  # não pode dar erro: o valor não mudou neste save

	# ─── preços ──────────────────────────────────────────────────────────

	def test_remover_linha_de_preco_apaga_so_o_item_price_dela(self):
		item = self.novo_item(
			precos_venda=[
				{"price_list": PL_VENDA, "price_list_rate": 50},
				{"price_list": PL_VENDA_2, "price_list_rate": 60},
			]
		)
		# Item Price que o sync não gerencia (não está nas tabelas do Item).
		frappe.get_doc(
			{"doctype": "Item Price", "item_code": item.name, "price_list": PL_AVULSA, "price_list_rate": 70}
		).insert()

		item.reload()
		item.precos_venda = [r for r in item.precos_venda if r.price_list != PL_VENDA_2]
		item.save()

		def existe(price_list):
			return bool(frappe.db.exists("Item Price", {"item_code": item.name, "price_list": price_list}))

		self.assertFalse(existe(PL_VENDA_2))
		self.assertTrue(existe(PL_VENDA))
		self.assertTrue(existe(PL_COMPRA))
		self.assertTrue(existe(PL_AVULSA))

	# ─── API: cada tipo de movimento ─────────────────────────────────────

	def test_saida_baixa_o_bin(self):
		item = self.item_com_estoque(10)
		res = registrar_movimento_estoque(item.name, "saida", 3, motivo="Uso interno")

		self.assertEqual(res["doctype"], "Stock Entry")
		self.assertEqual(self.saldo(item.name), 7)
		self.assertEqual(res["quantidade"], 7)
		se = frappe.get_doc("Stock Entry", res["name"])
		self.assertEqual(se.docstatus, 1)
		self.assertEqual(se.purpose, "Material Issue")
		self.assertEqual(se.motivo_saida, "Uso interno")
		self.assertEqual(se.registrado_por, "Administrator")

	def test_entrada_aumenta_o_bin(self):
		item = self.item_com_estoque(10)
		res = registrar_movimento_estoque(item.name, "entrada", 5, motivo="Doação ou brinde")

		self.assertEqual(self.saldo(item.name), 15)
		self.assertEqual(res["quantidade"], 15)
		self.assertEqual(frappe.db.get_value("Stock Entry", res["name"], "purpose"), "Material Receipt")

	def test_transferencia_move_o_bin_e_o_armazem_do_item(self):
		item = self.item_com_estoque(10)
		res = registrar_movimento_estoque(item.name, "transferencia", 10, warehouse_destino=self.armazem_b)

		self.assertEqual(self.saldo(item.name, self.armazem_a), 0)
		self.assertEqual(self.saldo(item.name, self.armazem_b), 10)
		self.assertEqual(frappe.db.get_value("Item", item.name, "warehouse_estoque"), self.armazem_b)
		self.assertEqual(res["warehouse_estoque"], self.armazem_b)
		self.assertEqual(res["quantidade"], 10)

	def test_ajuste_deixa_o_bin_na_contagem(self):
		item = self.item_com_estoque(10)
		res = registrar_movimento_estoque(item.name, "ajuste", 4)

		self.assertEqual(res["doctype"], "Stock Reconciliation")
		self.assertEqual(self.saldo(item.name), 4)

		res = registrar_movimento_estoque(item.name, "ajuste", 0)  # ajuste aceita 0
		self.assertEqual(self.saldo(item.name), 0)

	def test_tipo_invalido_e_quantidade_zero_sao_rejeitados(self):
		item = self.item_com_estoque(10)
		with self.assertRaises(frappe.ValidationError):
			registrar_movimento_estoque(item.name, "Material Issue", 1, motivo="Uso interno")
		with self.assertRaises(frappe.ValidationError):
			registrar_movimento_estoque(item.name, "saida", 0, motivo="Uso interno")

	# ─── API: permissões ─────────────────────────────────────────────────

	def test_vendedor_pode_saida_mas_nao_ajuste(self):
		item = self.item_com_estoque(10)
		frappe.set_user(USUARIO_VENDEDOR)

		registrar_movimento_estoque(item.name, "saida", 1, motivo="Venda balcão")
		self.assertEqual(self.saldo(item.name), 9)

		with self.assertRaises(frappe.PermissionError):
			registrar_movimento_estoque(item.name, "ajuste", 5)

	def test_tecnico_sem_os_e_negado(self):
		item = self.item_com_estoque(10)
		frappe.set_user(USUARIO_TECNICO)

		with self.assertRaises(frappe.PermissionError):
			registrar_movimento_estoque(item.name, "saida", 1, motivo="Uso interno")

	def test_tecnico_com_os_dele_em_andamento_passa(self):
		item = self.item_com_estoque(10)
		os_doc = self.nova_os(USUARIO_TECNICO)
		frappe.set_user(USUARIO_TECNICO)

		res = registrar_movimento_estoque(
			item.name, "saida", 2, motivo="Uso interno", ordem_servico=os_doc.name
		)

		self.assertEqual(self.saldo(item.name), 8)
		self.assertEqual(frappe.db.get_value("Stock Entry", res["name"], "ordem_servico"), os_doc.name)
		self.assertEqual(frappe.db.get_value("Stock Entry", res["name"], "registrado_por"), USUARIO_TECNICO)

	def test_tecnico_com_os_de_outro_tecnico_e_negado(self):
		item = self.item_com_estoque(10)
		os_doc = self.nova_os(USUARIO_TECNICO_2)
		frappe.set_user(USUARIO_TECNICO)

		with self.assertRaises(frappe.PermissionError):
			registrar_movimento_estoque(
				item.name, "saida", 1, motivo="Uso interno", ordem_servico=os_doc.name
			)

	def test_tecnico_com_os_dele_fora_de_andamento_e_negado(self):
		item = self.item_com_estoque(10)
		os_doc = self.nova_os(USUARIO_TECNICO, status="Pendente")
		frappe.set_user(USUARIO_TECNICO)

		with self.assertRaises(frappe.PermissionError):
			registrar_movimento_estoque(
				item.name, "saida", 1, motivo="Uso interno", ordem_servico=os_doc.name
			)


# ─── registros de apoio (idempotentes) ───────────────────────────────────────


def _armazem(nome, company, abbr):
	name = f"{nome} - {abbr}"
	if not frappe.db.exists("Warehouse", name):
		frappe.get_doc({"doctype": "Warehouse", "warehouse_name": nome, "company": company}).insert(
			ignore_permissions=True
		)
	return name


def _price_list(nome, moeda, buying=0, selling=0):
	if not frappe.db.exists("Price List", nome):
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": nome,
				"currency": moeda,
				"buying": buying,
				"selling": selling,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)


def _item_group(nome):
	if not frappe.db.exists("Item Group", nome):
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": nome,
				"parent_item_group": _grupo_raiz(),
				"is_group": 0,
			}
		).insert(ignore_permissions=True)
	return nome


def _grupo_raiz():
	"""O nome do grupo raiz depende do idioma do setup ("All Item Groups", "Todos os Grupos"...)."""
	return frappe.db.get_value(
		"Item Group", {"is_group": 1, "parent_item_group": ("in", ("", None))}, "name"
	) or frappe.db.get_value("Item Group", {"is_group": 1}, "name", order_by="lft asc")


def _uom(nome):
	if not frappe.db.exists("UOM", nome):
		frappe.get_doc({"doctype": "UOM", "uom_name": nome}).insert(ignore_permissions=True)
	return nome


def _usuario(email, papeis):
	if frappe.db.exists("User", email):
		return
	frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": email.split("@")[0],
			"send_welcome_email": 0,
			"roles": [{"role": papel} for papel in papeis],
		}
	).insert(ignore_permissions=True)
