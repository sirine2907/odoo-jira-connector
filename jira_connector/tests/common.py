from odoo.tests.common import TransactionCase


class JiraConnectorCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.project = cls.env["project.project"].create({"name": "Maintenance"})
        Stage = cls.env["project.task.type"]
        cls.stage_todo = Stage.create({"name": "To Do", "sequence": 1, "project_ids": [(4, cls.project.id)]})
        cls.stage_wip = Stage.create({"name": "WIP", "sequence": 2, "project_ids": [(4, cls.project.id)]})
        cls.stage_done = Stage.create({"name": "Done", "sequence": 3, "project_ids": [(4, cls.project.id)]})

        cls.config = cls.env["jira.connector.config"].create(
            {
                "name": "Maintenance",
                "jira_base_url": "https://example.atlassian.net/",
                "jira_project_key": "main",
                "project_id": cls.project.id,
                "customer_field": "customfield_10050",
                "stage_mapping_ids": [
                    (0, 0, {"jira_status": "À faire", "stage_id": cls.stage_todo.id}),
                    (0, 0, {"jira_status": "WIP", "stage_id": cls.stage_wip.id}),
                    (0, 0, {"jira_status": "Done", "stage_id": cls.stage_done.id}),
                ],
            }
        )
        cls.user_dev = cls.env["res.users"].create(
            {
                "name": "Wassef Hassine",
                "login": "wassef@example.com",
                "email": "wassef@example.com",
                "groups_id": [(6, 0, [cls.env.ref("project.group_project_user").id])],
            }
        )

    @staticmethod
    def make_payload(
        event,
        key,
        summary="Login button broken",
        status="À faire",
        updated="2026-12-11T10:00:00.000+0100",
        **extra_fields,
    ):
        fields = {
            "summary": summary,
            "description": "Steps:\nopen the app\ntap login",
            "status": {"name": status},
            "priority": {"name": "Medium"},
            "assignee": None,
            "updated": updated,
        }
        fields.update(extra_fields)
        return {"webhookEvent": event, "issue": {"key": key, "fields": fields}}
