import json
import logging
import re
import secrets
from datetime import timezone

from dateutil import parser as date_parser
from markupsafe import Markup

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import plaintext2html

_logger = logging.getLogger(__name__)

# Jira customer values often carry a technical suffix, e.g. "ACME SARL-02".
CUSTOMER_SUFFIX_RE = re.compile(r"[\s-]+\d+$")
HIGH_PRIORITIES = {"highest", "high", "critical", "blocker"}


class JiraConnectorConfig(models.Model):
    _name = "jira.connector.config"
    _description = "Jira Connector Configuration"
    _inherit = ["mail.thread"]
    _order = "name"

    name = fields.Char(required=True, tracking=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    jira_base_url = fields.Char(
        string="Jira Site URL",
        required=True,
        tracking=True,
        help="Your Jira Cloud site, e.g. https://my-company.atlassian.net",
    )
    jira_project_key = fields.Char(
        string="Jira Project Key",
        required=True,
        tracking=True,
        help="Only issues of this Jira project (e.g. MAIN) are synchronized.",
    )
    project_id = fields.Many2one(
        "project.project",
        string="Odoo Project",
        required=True,
        ondelete="restrict",
        tracking=True,
        help="Tasks created from Jira issues are placed in this project.",
    )
    webhook_token = fields.Char(
        copy=False,
        readonly=True,
        default=lambda self: self._generate_token(),
        groups="base.group_system",
        help="Secret part of the webhook URL. Regenerate it if the URL leaked.",
    )
    webhook_url = fields.Char(string="Webhook URL", compute="_compute_webhook_url", groups="base.group_system")
    stage_mapping_ids = fields.One2many("jira.stage.mapping", "config_id", string="Status Mapping", copy=True)
    customer_field = fields.Char(
        string="Customer Field",
        help="Technical id of the Jira custom field holding the customer name, "
        "e.g. customfield_10050. Leave empty to ignore customers.",
    )
    create_missing_customers = fields.Boolean(
        default=True,
        help="Create a company contact when no Odoo contact matches the Jira customer.",
    )
    sync_user_id = fields.Many2one(
        "res.users",
        string="Sync User",
        required=True,
        default=lambda self: self.env.ref("base.user_root"),
        help="Changes made by the connector are recorded in the chatter under this user.",
    )
    archive_on_delete = fields.Boolean(
        string="Archive Deleted Issues",
        default=True,
        help="When an issue is deleted in Jira, archive the task instead of deleting it.",
    )
    log_ids = fields.One2many("jira.webhook.log", "config_id", string="Webhook Logs")
    log_count = fields.Integer(compute="_compute_counts")
    task_count = fields.Integer(compute="_compute_counts")

    _sql_constraints = [
        (
            "project_key_company_uniq",
            "unique(jira_project_key, company_id)",
            "A Jira project can only be connected once per company.",
        ),
        ("webhook_token_uniq", "unique(webhook_token)", "Webhook token must be unique."),
    ]

    # ------------------------------------------------------------------
    # Compute / constraints
    # ------------------------------------------------------------------
    @api.model
    def _generate_token(self):
        return secrets.token_urlsafe(24)

    @api.depends("webhook_token")
    def _compute_webhook_url(self):
        base_url = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "")
        for config in self:
            config.webhook_url = f"{base_url}/jira/webhook/{config.webhook_token}" if config.webhook_token else False

    def _compute_counts(self):
        Task = self.env["project.task"].with_context(active_test=False)
        task_data = Task._read_group([("jira_config_id", "in", self.ids)], ["jira_config_id"], ["__count"])
        tasks = {config.id: count for config, count in task_data}
        log_data = self.env["jira.webhook.log"]._read_group([("config_id", "in", self.ids)], ["config_id"], ["__count"])
        logs = {config.id: count for config, count in log_data}
        for config in self:
            config.task_count = tasks.get(config.id, 0)
            config.log_count = logs.get(config.id, 0)

    @api.constrains("jira_base_url")
    def _check_jira_base_url(self):
        for config in self:
            if not re.match(r"^https?://", config.jira_base_url or ""):
                raise ValidationError(_("The Jira site URL must start with http:// or https://"))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._normalize_vals(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._normalize_vals(vals)
        return super().write(vals)

    @api.model
    def _normalize_vals(self, vals):
        if vals.get("jira_base_url"):
            vals["jira_base_url"] = vals["jira_base_url"].strip().rstrip("/")
        if vals.get("jira_project_key"):
            vals["jira_project_key"] = vals["jira_project_key"].strip().upper()

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_regenerate_token(self):
        for config in self:
            config.webhook_token = self._generate_token()
            config.message_post(body=_("Webhook token regenerated. Update the URL in Jira."))

    def action_view_tasks(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("project.action_view_all_task")
        action.update(
            domain=[("jira_config_id", "=", self.id)],
            context={"active_test": False, "default_project_id": self.project_id.id},
        )
        return action

    def action_view_logs(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("jira_connector.action_jira_webhook_log")
        action["domain"] = [("config_id", "=", self.id)]
        return action

    # ------------------------------------------------------------------
    # Webhook processing
    # ------------------------------------------------------------------
    @api.model
    def _get_by_token(self, token):
        if not token:
            return self.browse()
        return self.sudo().search([("webhook_token", "=", token)], limit=1)

    def _handle_webhook(self, payload):
        """Process a webhook payload and log the outcome.

        Processing runs in a savepoint so that a failing event is rolled back
        while its error log is still committed.

        :return: the created ``jira.webhook.log`` record
        """
        self.ensure_one()
        issue = payload.get("issue") or {}
        log_vals = {
            "config_id": self.id,
            "event": payload.get("webhookEvent") or "unknown",
            "issue_key": issue.get("key"),
            "payload": json.dumps(payload, indent=2, ensure_ascii=False)[:50000],
        }
        try:
            with self.env.cr.savepoint():
                state, message, task = self._process_event(payload)
            log_vals.update(state=state, message=message, task_id=task.id)
        except (UserError, ValidationError) as error:
            _logger.warning("Jira webhook rejected for %s: %s", log_vals["issue_key"], error)
            log_vals.update(state="error", message=str(error))
        except Exception as error:  # noqa: BLE001 - every failure must be logged
            _logger.exception("Jira webhook processing failed for %s", log_vals["issue_key"])
            log_vals.update(state="error", message=str(error))
        return self.env["jira.webhook.log"].sudo().create(log_vals)

    def _process_event(self, payload):
        """Dispatch a Jira webhook payload.

        :return: tuple (state, message, task)
        """
        self.ensure_one()
        Task = self.env["project.task"]
        event = payload.get("webhookEvent") or ""
        issue = payload.get("issue") or {}
        key = issue.get("key")
        if not key:
            raise ValidationError(_("The payload does not contain an issue key."))
        if not key.upper().startswith(f"{self.jira_project_key}-"):
            return "ignored", _("Issue %s does not belong to project %s.", key, self.jira_project_key), Task

        if event == "jira:issue_deleted":
            return self._delete_issue(key)
        if event in ("jira:issue_created", "jira:issue_updated"):
            return self._upsert_issue(issue)
        return "ignored", _("Event %s is not handled.", event or "?"), Task

    def _find_task(self, key):
        return (
            self.env["project.task"]
            .with_context(active_test=False)
            .search([("jira_config_id", "=", self.id), ("jira_key", "=", key)], limit=1)
        )

    def _upsert_issue(self, issue):
        """Create or update the task matching ``issue``.

        Created and updated events both carry the full issue, so the same code
        handles both. This makes the sync independent of the order in which
        Jira delivers events (e.g. an "updated" arriving before "created").
        """
        key = issue["key"]
        task = self._find_task(key)
        vals = self._prepare_task_values(issue)

        incoming = vals.get("jira_updated_at")
        if task and incoming and task.jira_updated_at and incoming < task.jira_updated_at:
            return "ignored", _("Stale event for %s ignored (older than last sync).", key), task

        if task:
            task.write(vals)
            return "success", _("Task %s updated.", key), task

        vals.update(jira_config_id=self.id, jira_key=key, project_id=self.project_id.id)
        task = self.env["project.task"].with_context(mail_create_nolog=True, mail_create_nosubscribe=True).create(vals)
        task.message_post(
            body=Markup(_("Task created from Jira issue <a href='%s' target='_blank'>%s</a>.")) % (task.jira_url, key)
        )
        return "success", _("Task %s created.", key), task

    def _delete_issue(self, key):
        task = self._find_task(key)
        if not task:
            return "ignored", _("No task found for deleted issue %s.", key), task
        if self.archive_on_delete:
            task.active = False
            task.message_post(body=_("Issue deleted in Jira: task archived."))
            return "success", _("Task %s archived.", key), task
        task.unlink()
        return "success", _("Task %s deleted.", key), self.env["project.task"]

    # ------------------------------------------------------------------
    # Field mapping helpers
    # ------------------------------------------------------------------
    def _prepare_task_values(self, issue):
        self.ensure_one()
        jira_fields = issue.get("fields") or {}
        status = ((jira_fields.get("status") or {}).get("name") or "").strip()
        priority = ((jira_fields.get("priority") or {}).get("name") or "").strip()
        assignee = jira_fields.get("assignee") or {}

        vals = {
            "name": jira_fields.get("summary") or issue["key"],
            "description": self._description_to_html(jira_fields.get("description")),
            "jira_status": status,
            "jira_assignee": assignee.get("displayName") or False,
            "priority": "1" if priority.lower() in HIGH_PRIORITIES else "0",
            "user_ids": [Command.set(self._match_user(assignee).ids)],
        }
        if jira_fields.get("updated"):
            vals["jira_updated_at"] = self._parse_jira_datetime(jira_fields["updated"])

        stage = self.stage_mapping_ids._find_stage(status)
        if stage:
            vals["stage_id"] = stage.id

        partner = self._match_customer(jira_fields)
        if partner:
            vals["partner_id"] = partner.id
        return vals

    @api.model
    def _parse_jira_datetime(self, value):
        """Convert a Jira timestamp ("2026-12-11T13:44:06.123+0100") to naive UTC."""
        try:
            parsed = date_parser.parse(value)
        except (TypeError, ValueError, OverflowError):
            return False
        if parsed.tzinfo:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed

    @api.model
    def _description_to_html(self, description):
        """Jira sends wiki text (REST v2) or an Atlassian Document (REST v3)."""
        if not description:
            return False
        text = description if isinstance(description, str) else self._adf_to_text(description)
        return plaintext2html(text.strip())

    @api.model
    def _adf_to_text(self, node):
        if not isinstance(node, dict):
            return ""
        node_type = node.get("type")
        if node_type == "text":
            return node.get("text", "")
        if node_type == "hardBreak":
            return "\n"
        text = "".join(self._adf_to_text(child) for child in node.get("content") or [])
        if node_type in ("paragraph", "heading", "listItem", "codeBlock", "blockquote"):
            text += "\n"
        return text

    def _match_user(self, assignee):
        Users = self.env["res.users"]
        if not assignee:
            return Users
        email = (assignee.get("emailAddress") or "").strip()
        name = (assignee.get("displayName") or "").strip()
        domain = [("share", "=", False)]
        if email:
            user = Users.search(domain + ["|", ("login", "=ilike", email), ("email", "=ilike", email)], limit=1)
            if user:
                return user
        if name:
            return Users.search(domain + [("name", "=ilike", name)], limit=1)
        return Users

    def _match_customer(self, jira_fields):
        Partner = self.env["res.partner"]
        if not self.customer_field:
            return Partner
        name = self._display_value(jira_fields.get(self.customer_field))
        name = CUSTOMER_SUFFIX_RE.sub("", name).strip()
        if not name:
            return Partner
        partner = Partner.search([("name", "=ilike", name)], limit=1)
        if not partner and self.create_missing_customers:
            partner = Partner.create({"name": name, "is_company": True})
        return partner

    @api.model
    def _display_value(self, value):
        """Extract a readable value from a Jira field (text, option, user, list)."""
        if not value:
            return ""
        if isinstance(value, list):
            return self._display_value(value[0])
        if isinstance(value, dict):
            return str(value.get("value") or value.get("name") or value.get("displayName") or "")
        return str(value)
