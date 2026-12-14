from odoo import api, fields, models


class JiraStageMapping(models.Model):
    _name = "jira.stage.mapping"
    _description = "Jira Status to Odoo Stage Mapping"
    _order = "sequence, id"

    sequence = fields.Integer(default=10)
    config_id = fields.Many2one("jira.connector.config", string="Connector", required=True, ondelete="cascade")
    project_id = fields.Many2one(related="config_id.project_id")
    jira_status = fields.Char(
        string="Jira Status",
        required=True,
        help="Status name as shown in Jira, e.g. 'In Progress'. Matching ignores case.",
    )
    stage_id = fields.Many2one(
        "project.task.type",
        string="Odoo Stage",
        required=True,
        ondelete="cascade",
        domain="[('project_ids', 'in', project_id)]",
    )

    _sql_constraints = [
        (
            "status_config_uniq",
            "unique(config_id, jira_status)",
            "Each Jira status can only be mapped once per connector.",
        ),
    ]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("jira_status"):
                vals["jira_status"] = vals["jira_status"].strip()
        return super().create(vals_list)

    def _find_stage(self, jira_status):
        """Return the Odoo stage mapped to ``jira_status`` (case-insensitive)."""
        wanted = (jira_status or "").strip().casefold()
        if not wanted:
            return self.env["project.task.type"]
        mapping = self.filtered(lambda m: m.jira_status.casefold() == wanted)[:1]
        return mapping.stage_id
