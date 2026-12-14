from odoo import api, fields, models


class ProjectTask(models.Model):
    _inherit = "project.task"

    jira_config_id = fields.Many2one(
        "jira.connector.config",
        string="Jira Connector",
        readonly=True,
        copy=False,
        index=True,
        ondelete="set null",
    )
    jira_key = fields.Char(string="Jira Key", readonly=True, copy=False, index=True)
    jira_status = fields.Char(string="Jira Status", readonly=True, copy=False)
    jira_assignee = fields.Char(string="Jira Assignee", readonly=True, copy=False)
    jira_updated_at = fields.Datetime(string="Last Jira Update", readonly=True, copy=False)
    jira_url = fields.Char(string="Jira Link", compute="_compute_jira_url")

    _sql_constraints = [
        (
            "jira_key_config_uniq",
            "unique(jira_config_id, jira_key)",
            "This Jira issue is already linked to another task.",
        ),
    ]

    @api.depends("jira_key", "jira_config_id.jira_base_url")
    def _compute_jira_url(self):
        for task in self:
            base_url = task.jira_config_id.sudo().jira_base_url
            task.jira_url = f"{base_url}/browse/{task.jira_key}" if base_url and task.jira_key else False
