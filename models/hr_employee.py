from odoo import models, fields

class HREmployee(models.Model):
    _inherit = 'hr.employee'

    analytic_line_ids = fields.One2many(
        'account.analytic.line', 
        'employee_id', 
        string='Timesheets'
    )