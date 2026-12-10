// neogen_nexus/public/js/item.js
// Botões de estoque no formulário do Item: Registrar saída, Registrar entrada,
// Transferir e Ajustar estoque. Todos chamam a mesma API
// (registrar_movimento_estoque). Os botões aparecem conforme os papéis do
// usuário, mas quem decide de verdade é a checagem do servidor.
//
// Do onload do Item (neogen_nexus/neogen_nexus/item.py) vêm:
// - __onload.nx_papeis_movimento: {tipo: [papéis]} (fonte: api.PAPEIS_POR_MOVIMENTO)
// - __onload.nx_motivos: {saida: [...], entrada: [...]} (fonte: Custom Fields do Stock Entry)
// - __onload.nx_tem_saldo: trava o armazém de estoque no cadastro

const NX_METODO_MOVIMENTO = "neogen_nexus.neogen_nexus.api.registrar_movimento_estoque";
const NX_PAPEIS_GESTAO = ["Gestor", "System Manager"];
const NX_PAPEL_TECNICO = "Técnico";
const NX_OS_DOCTYPE = "Ordem De Servico";

const NX_MOVIMENTOS = {
	saida: { botao: __("Registrar saída"), titulo: __("Registrar saída de estoque") },
	entrada: { botao: __("Registrar entrada"), titulo: __("Registrar entrada de estoque") },
	transferencia: { botao: __("Transferir"), titulo: __("Transferir estoque") },
	ajuste: { botao: __("Ajustar estoque"), titulo: __("Ajustar estoque (contagem física)") },
};

frappe.ui.form.on("Item", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.em_estoque || frm.doc.disabled) return;

		const papeis = (frm.doc.__onload || {}).nx_papeis_movimento || {};
		Object.keys(NX_MOVIMENTOS).forEach((tipo) => {
			if (!frappe.user.has_role(papeis[tipo] || [])) return;
			frm.add_custom_button(
				NX_MOVIMENTOS[tipo].botao,
				() => nx_abrir_dialogo_movimento(frm, tipo),
				__("Estoque")
			);
		});
	},
});

function nx_tecnico_sem_gestao() {
	return frappe.user.has_role(NX_PAPEL_TECNICO) && !frappe.user.has_role(NX_PAPEIS_GESTAO);
}

function nx_campos_do_dialogo(frm, tipo) {
	const onload = frm.doc.__onload || {};
	const armazem_atual = frm.doc.warehouse_estoque;
	const filtro_armazem = () => ({ filters: { is_group: 0 } });
	const observacoes = { fieldname: "observacoes", fieldtype: "Small Text", label: __("Observações") };

	if (tipo === "saida" || tipo === "entrada") {
		const tecnico = nx_tecnico_sem_gestao();
		return [
			{ fieldname: "qty", fieldtype: "Float", label: __("Quantidade"), reqd: 1 },
			{
				fieldname: "motivo",
				fieldtype: "Select",
				label: __("Motivo"),
				options: [""].concat((onload.nx_motivos || {})[tipo] || []),
				reqd: 1,
			},
			{
				fieldname: "ordem_servico",
				fieldtype: "Link",
				options: NX_OS_DOCTYPE,
				label: __("Ordem de Serviço"),
				reqd: tecnico ? 1 : 0,
				description: tecnico
					? __("Obrigatória para técnicos: uma OS Em andamento atribuída a você.")
					: "",
				get_query: () =>
					tecnico
						? { filters: { status: "Em andamento", tecnico_responsavel: frappe.session.user } }
						: {},
			},
			observacoes,
			{
				fieldname: "warehouse",
				fieldtype: "Link",
				options: "Warehouse",
				label: __("Armazém"),
				default: armazem_atual,
				description: __("Em branco usa o armazém de estoque do item."),
				get_query: filtro_armazem,
			},
		];
	}

	if (tipo === "transferencia") {
		return [
			{
				fieldname: "warehouse",
				fieldtype: "Link",
				options: "Warehouse",
				label: __("De (armazém atual)"),
				default: armazem_atual,
				read_only: 1,
			},
			{
				fieldname: "warehouse_destino",
				fieldtype: "Link",
				options: "Warehouse",
				label: __("Para"),
				reqd: 1,
				get_query: filtro_armazem,
			},
			{
				fieldname: "qty",
				fieldtype: "Float",
				label: __("Quantidade"),
				reqd: 1,
				default: frm.doc.quantidade,
				description: __("O item passa a usar o armazém de destino como armazém de estoque."),
			},
			observacoes,
		];
	}

	// ajuste
	return [
		{
			fieldname: "warehouse",
			fieldtype: "Link",
			options: "Warehouse",
			label: __("Armazém"),
			default: armazem_atual,
			read_only: 1,
		},
		{
			fieldname: "qty",
			fieldtype: "Float",
			label: __("Quantidade contada"),
			reqd: 1,
			default: frm.doc.quantidade,
			description: __("Saldo atual: {0}. O estoque passa a ser exatamente o valor informado.", [
				frm.doc.quantidade || 0,
			]),
		},
		observacoes,
	];
}

function nx_abrir_dialogo_movimento(frm, tipo) {
	const dialogo = new frappe.ui.Dialog({
		title: NX_MOVIMENTOS[tipo].titulo,
		fields: nx_campos_do_dialogo(frm, tipo),
		primary_action_label: NX_MOVIMENTOS[tipo].botao,
		primary_action(valores) {
			const qty = flt(valores.qty);
			if (tipo === "ajuste" ? qty < 0 : qty <= 0) {
				frappe.msgprint(
					tipo === "ajuste"
						? __("A quantidade contada não pode ser negativa.")
						: __("A quantidade deve ser maior que zero.")
				);
				return;
			}

			frappe.call({
				method: NX_METODO_MOVIMENTO,
				type: "POST",
				args: {
					item_code: frm.doc.name,
					tipo: tipo,
					qty: qty,
					motivo: valores.motivo || null,
					observacoes: valores.observacoes || null,
					warehouse: valores.warehouse || null,
					warehouse_destino: valores.warehouse_destino || null,
					ordem_servico: valores.ordem_servico || null,
				},
				freeze: true,
				freeze_message: __("Registrando movimentação..."),
				callback(r) {
					const res = r.message;
					if (!res) return;
					dialogo.hide();
					nx_aplicar_estado(frm, res);
					frappe.show_alert({
						message: __("Movimentação registrada: {0}", [
							frappe.utils.get_form_link(res.doctype, res.name, true),
						]),
						indicator: "green",
					});
				},
			});
		},
	});

	dialogo.show();
}

// Atualiza a tela com o que a API devolveu, sem marcar o formulário como
// alterado (os valores já estão gravados no banco).
function nx_aplicar_estado(frm, res) {
	frm.doc.quantidade = res.quantidade;
	frm.doc.warehouse_estoque = res.warehouse_estoque;
	frm.doc.__onload = Object.assign({}, frm.doc.__onload, { nx_tem_saldo: res.tem_saldo });
	frm.refresh_fields();
}
