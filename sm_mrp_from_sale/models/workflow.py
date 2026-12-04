from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError
from odoo.tools import clean_context


class SaleOrder(models.Model):
    _inherit = "sale.order"

    sm_direct_production_ids = fields.One2many("mrp.production", "sm_source_sale_id", string="Direct Manufacturing Orders", readonly=True, groups="mrp.group_mrp_user")
    sm_direct_production_count = fields.Integer(string="Direct MO Count", compute="_compute_sm_direct_productions", groups="mrp.group_mrp_user")

    @api.depends("sm_direct_production_ids")
    def _compute_sm_direct_productions(self):
        for order in self:
            order.sm_direct_production_count = len(order.sm_direct_production_ids)

    def action_sm_view_manufacturing(self):
        self.ensure_one()
        self.check_access("read")
        productions = self.sm_direct_production_ids
        productions.check_access("read")
        return {"type": "ir.actions.act_window", "name": _("Manufacturing Orders"), "res_model": "mrp.production", "view_mode": "list,form", "domain": [("id", "in", productions.ids)], "context": {"create": False}}

    def action_sm_create_manufacturing(self):
        self.ensure_one()
        if not self.env.user.has_group("sales_team.group_sale_salesman") or not self.env.user.has_group("mrp.group_mrp_user"):
            raise AccessError(_("You need Sales and Manufacturing access to create manufacturing orders."))
        self.check_access("write")
        self.env.cr.execute("SELECT id FROM sale_order WHERE id = %s FOR UPDATE", [self.id])
        self.write({"write_date": fields.Datetime.now()})
        self.flush_recordset(["write_date"])
        self.invalidate_recordset()
        self.check_access("write")
        if self.company_id not in self.env.companies:
            raise AccessError(_("Select a sales order from your active companies."))
        if self.state == "cancel":
            raise UserError(_("Cancelled sales orders cannot create manufacturing orders."))
        goods = self.order_line.filtered(lambda line: not line.display_type and not line.is_downpayment and line.product_id.type == "consu" and line.product_uom_qty > 0)
        if not goods:
            raise UserError(_("Add at least one goods line with a positive quantity."))
        productions = self.env["mrp.production"].with_context(clean_context(self.env.context)).with_company(self.company_id)
        with self.env.cr.savepoint():
            for line in goods:
                if self.sm_direct_production_ids.filtered(lambda production: production.sm_source_sale_line_id == line):
                    continue
                bom = self.env["mrp.bom"].with_company(self.company_id)._bom_find(line.product_id, company_id=self.company_id.id, bom_type="normal")[line.product_id]
                unit = bom.product_uom_id if bom else line.product_id.uom_id
                quantity = line.product_uom_id._compute_quantity(line.product_uom_qty, unit)
                values = {"product_id": line.product_id.id, "product_qty": quantity, "product_uom_id": unit.id, "bom_id": bom.id, "company_id": self.company_id.id, "origin": self.name, "sm_source_sale_id": self.id, "sm_source_sale_line_id": line.id, "state": "draft"}
                productions.create(values)
        return self.action_sm_view_manufacturing()


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    sm_source_sale_id = fields.Many2one("sale.order", string="Source Sales Order", groups="sales_team.group_sale_salesman", readonly=True, copy=False, check_company=True, ondelete="set null")
    sm_source_sale_line_id = fields.Many2one("sale.order.line", string="Source Sales Line", groups="sales_team.group_sale_salesman", readonly=True, copy=False, check_company=True, ondelete="set null")
