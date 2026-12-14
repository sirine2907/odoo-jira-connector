import json

from odoo.tests import HttpCase, tagged

from .common import JiraConnectorCommon


@tagged("post_install", "-at_install")
class TestWebhookController(HttpCase, JiraConnectorCommon):
    def _post(self, token, body):
        data = body if isinstance(body, str) else json.dumps(body)
        return self.url_open(
            f"/jira/webhook/{token}",
            data=data,
            headers={"Content-Type": "application/json"},
        )

    def test_unknown_token_returns_404(self):
        response = self._post("wrong-token", self.make_payload("jira:issue_created", "MAIN-1"))
        self.assertEqual(response.status_code, 404)

    def test_invalid_json_returns_400(self):
        response = self._post(self.config.webhook_token, "{not json")
        self.assertEqual(response.status_code, 400)

    def test_valid_call_creates_task(self):
        response = self._post(self.config.webhook_token, self.make_payload("jira:issue_created", "MAIN-20"))
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "success")
        task = self.env["project.task"].browse(body["task_id"])
        self.assertEqual(task.jira_key, "MAIN-20")
        self.assertEqual(
            task.message_ids[:1].author_id,
            self.config.sync_user_id.partner_id,
            "Changes must be recorded under the sync user, not the anonymous caller",
        )

    def test_archived_connector_returns_404(self):
        self.config.active = False
        response = self._post(self.config.webhook_token, self.make_payload("jira:issue_created", "MAIN-21"))
        self.assertEqual(response.status_code, 404)
