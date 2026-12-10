// neogen_nexus/public/js/item.js
// Botões "Registrar saída" e "Registrar entrada" no formulário do Item.
// As opções de motivo vêm dos Custom Fields do Stock Entry (fonte única),
// e a gravação é feita pela API reutilizável registrar_movimento_estoque.

const NX_METODO_MOVIMENTO = "neogen_nexus.neogen_nexus.api.registrar_movimento_estoque";

const NX_MOVIMENTOS = {
	"Material Issue": {
		botao: __("Registrar saída"),
		titulo: __("Registrar saída de estoque"),
		campo_motivo: "motivo_saida",
		confirmar: __("Registrar saída"),
	},
	"Material Receipt": {
		botao: __("Registrar entrada"),
		titulo: __("Registrar entrada de estoque"),
		campo_motivo: "motivo_entrada",
		confirmar: __("Registrar entrada"),
	},
};

frappe.ui.form.on("Item", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.is_stock_item || frm.doc.disabled) return;
		if (!frappe.model.can_create("Stock Entry")) return;

		Object.keys(NX_MOVIMENTOS).forEach((purpose) => {
			frm.add_custom_button(
				NX_MOVIMENTOS[purpose].botao,
				() => nx_abrir_dialogo_movimento(frm, purpose),
				__("Estoque")
			);
		});
	},
});

function nx_opcoes_motivo(fieldname) {
	const df = frappe.meta.get_docfield("Stock Entry", fieldname);
	return ((df && df.options) || "")
		.split("\n")
		.map((opcao) => opcao.trim())
		.filter(Boolean);
}

function nx_abrir_dialogo_movimento(frm, purpose) {
	const cfg = NX_MOVIMENTOS[purpose];

	frappe.model.with_doctype("Stock Entry", () => {
		const dialogo = new frappe.ui.Dialog({
			title: cfg.titulo,
			fields: [
				{
					fieldname: "qty",
					fieldtype: "Float",
					label: __("Quantidade"),
					reqd: 1,
				},
				{
					fieldname: "motivo",
					fieldtype: "Select",
					label: __("Motivo"),
					options: [""].concat(nx_opcoes_motivo(cfg.campo_motivo)),
					reqd: 1,
				},
				{
					fieldname: "observacoes",
					fieldtype: "Small Text",
					label: __("Observações"),
				},
				{
					fieldname: "warehouse",
					fieldtype: "Link",
					options: "Warehouse",
					label: __("Armazém"),
					default: frm.doc.warehouse_estoque,
					description: __("Em branco usa o armazém de estoque do item."),
					get_query: () => ({ filters: { is_group: 0 } }),
				},
			],
			primary_action_label: cfg.confirmar,
			primary_action(valores) {
				if (flt(valores.qty) <= 0) {
					frappe.msgprint(__("A quantidade deve ser maior que zero."));
					return;
				}

				frappe.call({
					method: NX_METODO_MOVIMENTO,
					type: "POST",
					args: {
						item_code: frm.doc.name,
						purpose: purpose,
						qty: valores.qty,
						motivo: valores.motivo,
						observacoes: valores.observacoes || "",
						warehouse: valores.warehouse || null,
					},
					freeze: true,
					freeze_message: __("Registrando movimentação..."),
					callback(r) {
						if (!r.message) return;
						dialogo.hide();
						frappe.show_alert({
							message: __("Movimentação registrada: {0}", [
								frappe.utils.get_form_link("Stock Entry", r.message, true),
							]),
							indicator: "green",
						});
						frm.reload_doc();
					},
				});
			},
		});

		dialogo.show();
	});
}
