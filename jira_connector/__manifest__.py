{
    "name": "Jira Connector",
    "version": "17.0.1.0.0",
    "summary": "Real-time sync of Jira issues into Odoo Project tasks via Jira webhooks",
    "description": """
Jira Connector
==============
Receives Jira Cloud webhooks and keeps Odoo Project tasks in sync:

* issue created / updated  -> task created or updated (upsert, safe against out-of-order events)
* status changed           -> task moved to the mapped Odoo stage
* issue deleted            -> task archived
* assignee                 -> matched to an Odoo user (by email, then by name)
* customer custom field    -> matched to (or creates) an Odoo contact

Every webhook call is logged for troubleshooting.
""",
    "category": "Services/Project",
    "author": "Sirine Ayadi",
    "website": "https://github.com/sirine2907/odoo-jira-connector",
    "license": "LGPL-3",
    "depends": ["project"],
    "data": [
        "security/ir.model.access.csv",
        "views/jira_connector_config_views.xml",
        "views/jira_webhook_log_views.xml",
        "views/project_task_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
    "application": False,
}
