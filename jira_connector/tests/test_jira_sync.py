from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import JiraConnectorCommon


@tagged("post_install", "-at_install")
class TestJiraSync(JiraConnectorCommon):
    def _task(self, key):
        return (
            self.env["project.task"]
            .with_context(active_test=False)
            .search([("jira_key", "=", key), ("jira_config_id", "=", self.config.id)])
        )

    def test_config_values_are_normalized(self):
        self.assertEqual(self.config.jira_base_url, "https://example.atlassian.net")
        self.assertEqual(self.config.jira_project_key, "MAIN")
        self.assertTrue(self.config.webhook_token)

    def test_issue_created_creates_task(self):
        log = self.config._handle_webhook(self.make_payload("jira:issue_created", "MAIN-1"))
        task = self._task("MAIN-1")
        self.assertEqual(log.state, "success")
        self.assertEqual(log.task_id, task)
        self.assertEqual(task.name, "Login button broken")
        self.assertEqual(task.project_id, self.project)
        self.assertEqual(task.stage_id, self.stage_todo)
        self.assertEqual(task.jira_url, "https://example.atlassian.net/browse/MAIN-1")
        self.assertIn("tap login", task.description)

    def test_created_directly_in_another_status(self):
        """An issue created in the WIP column must land in the WIP stage."""
        self.config._handle_webhook(self.make_payload("jira:issue_created", "MAIN-2", status="wip"))
        self.assertEqual(self._task("MAIN-2").stage_id, self.stage_wip)

    def test_issue_updated_moves_and_renames_task(self):
        self.config._handle_webhook(self.make_payload("jira:issue_created", "MAIN-3"))
        self.config._handle_webhook(
            self.make_payload(
                "jira:issue_updated",
                "MAIN-3",
                summary="Login fixed",
                status="Done",
                updated="2026-12-11T11:00:00.000+0100",
                priority={"name": "Highest"},
            )
        )
        task = self._task("MAIN-3")
        self.assertEqual(len(task), 1)
        self.assertEqual(task.name, "Login fixed")
        self.assertEqual(task.stage_id, self.stage_done)
        self.assertEqual(task.priority, "1")

    def test_update_received_before_create_is_upserted(self):
        """Jira does not guarantee delivery order: an update may arrive first."""
        self.config._handle_webhook(
            self.make_payload(
                "jira:issue_updated",
                "MAIN-4",
                status="WIP",
                updated="2026-12-11T10:00:05.000+0100",
            )
        )
        self.config._handle_webhook(
            self.make_payload(
                "jira:issue_created",
                "MAIN-4",
                status="À faire",
                updated="2026-12-11T10:00:00.000+0100",
            )
        )
        task = self._task("MAIN-4")
        self.assertEqual(len(task), 1, "Both events must target the same task")
        self.assertEqual(task.stage_id, self.stage_wip, "The older 'created' event must not win")

    def test_stale_event_is_ignored(self):
        self.config._handle_webhook(
            self.make_payload(
                "jira:issue_updated",
                "MAIN-5",
                summary="New title",
                updated="2026-12-11T12:00:00.000+0000",
            )
        )
        log = self.config._handle_webhook(
            self.make_payload(
                "jira:issue_updated",
                "MAIN-5",
                summary="Old title",
                updated="2026-12-11T11:00:00.000+0000",
            )
        )
        self.assertEqual(log.state, "ignored")
        self.assertEqual(self._task("MAIN-5").name, "New title")

    def test_issue_deleted_archives_task(self):
        self.config._handle_webhook(self.make_payload("jira:issue_created", "MAIN-6"))
        log = self.config._handle_webhook({"webhookEvent": "jira:issue_deleted", "issue": {"key": "MAIN-6"}})
        task = self._task("MAIN-6")
        self.assertEqual(log.state, "success")
        self.assertFalse(task.active)

    def test_issue_deleted_unlinks_task_when_configured(self):
        self.config.archive_on_delete = False
        self.config._handle_webhook(self.make_payload("jira:issue_created", "MAIN-7"))
        self.config._handle_webhook({"webhookEvent": "jira:issue_deleted", "issue": {"key": "MAIN-7"}})
        self.assertFalse(self._task("MAIN-7"))

    def test_other_project_is_ignored(self):
        log = self.config._handle_webhook(self.make_payload("jira:issue_created", "OTHER-1"))
        self.assertEqual(log.state, "ignored")
        self.assertFalse(self._task("OTHER-1"))

    def test_assignee_matched_by_email_then_name(self):
        self.config._handle_webhook(
            self.make_payload(
                "jira:issue_created",
                "MAIN-8",
                assignee={"displayName": "Someone Else", "emailAddress": "WASSEF@example.com"},
            )
        )
        self.assertEqual(self._task("MAIN-8").user_ids, self.user_dev)

        self.config._handle_webhook(
            self.make_payload(
                "jira:issue_created",
                "MAIN-9",
                assignee={"displayName": "wassef hassine"},
            )
        )
        task = self._task("MAIN-9")
        self.assertEqual(task.user_ids, self.user_dev)
        self.assertEqual(task.jira_assignee, "wassef hassine")

    def test_unknown_assignee_is_kept_as_text(self):
        self.config._handle_webhook(
            self.make_payload(
                "jira:issue_created",
                "MAIN-10",
                assignee={"displayName": "Maha Abid"},
            )
        )
        task = self._task("MAIN-10")
        self.assertFalse(task.user_ids)
        self.assertEqual(task.jira_assignee, "Maha Abid")

    def test_customer_suffix_is_stripped_and_matched(self):
        partner = self.env["res.partner"].create({"name": "Le Parrain", "is_company": True})
        self.config._handle_webhook(
            self.make_payload(
                "jira:issue_created",
                "MAIN-11",
                customfield_10050=[{"value": "LE PARRAIN-03"}],
            )
        )
        self.assertEqual(self._task("MAIN-11").partner_id, partner)

    def test_missing_customer_is_created(self):
        self.config._handle_webhook(
            self.make_payload(
                "jira:issue_created",
                "MAIN-12",
                customfield_10050="Fairy Tales Entertainment-02",
            )
        )
        partner = self._task("MAIN-12").partner_id
        self.assertEqual(partner.name, "Fairy Tales Entertainment")
        self.assertTrue(partner.is_company)

    def test_adf_description_is_converted(self):
        adf = {
            "type": "doc",
            "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": "First line"}]},
                {"type": "paragraph", "content": [{"type": "text", "text": "Second line"}]},
            ],
        }
        self.config._handle_webhook(self.make_payload("jira:issue_created", "MAIN-13", description=adf))
        description = self._task("MAIN-13").description
        self.assertIn("First line", description)
        self.assertIn("Second line", description)

    @mute_logger("odoo.addons.jira_connector.models.jira_connector_config")
    def test_invalid_payload_is_logged_as_error(self):
        log = self.config._handle_webhook({"webhookEvent": "jira:issue_created", "issue": {}})
        self.assertEqual(log.state, "error")
        self.assertIn("issue key", log.message)

    def test_unhandled_event_is_ignored(self):
        log = self.config._handle_webhook(self.make_payload("comment_created", "MAIN-14"))
        self.assertEqual(log.state, "ignored")

    def test_regenerate_token(self):
        old_token = self.config.webhook_token
        self.config.action_regenerate_token()
        self.assertNotEqual(self.config.webhook_token, old_token)
        self.assertTrue(self.config.webhook_url.endswith(self.config.webhook_token))
