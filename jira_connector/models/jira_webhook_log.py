from datetime import timedelta

from odoo import api, fields, models


class JiraWebhookLog(models.Model):
    _name = "jira.webhook.log"
    _description = "Jira Webhook Log"
    _order = "create_date desc, id desc"
    _rec_name = "issue_key"

    config_id = fields.Many2one(
        "jira.connector.config", string="Connector", required=True, ondelete="cascade", index=True
    )
    event = fields.Char(readonly=True)
    issue_key = fields.Char(readonly=True, index=True)
    state = fields.Selection(
        [("success", "Success"), ("ignored", "Ignored"), ("error", "Error")],
        required=True,
        readonly=True,
        index=True,
    )
    message = fields.Text(readonly=True)
    payload = fields.Text(readonly=True)
    task_id = fields.Many2one("project.task", readonly=True, ondelete="set null")

    @api.autovacuum
    def _gc_old_logs(self):
        """Keep the log table small: drop successful/ignored logs after 30 days."""
        limit_date = fields.Datetime.now() - timedelta(days=30)
        self.search([("create_date", "<", limit_date), ("state", "!=", "error")]).unlink()
