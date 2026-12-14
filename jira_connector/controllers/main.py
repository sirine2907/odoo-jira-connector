import json
import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class JiraWebhookController(http.Controller):
    """Endpoint called by Jira (Settings > System > WebHooks, or a
    Jira Automation "Send web request" action).

    The secret token in the URL identifies the connector, so no Odoo
    session is needed. Unknown tokens get a 404 to avoid leaking information.
    """

    @http.route(
        "/jira/webhook/<string:token>",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def jira_webhook(self, token, **kwargs):
        config = request.env["jira.connector.config"]._get_by_token(token)
        if not config or not config.active:
            return request.make_json_response({"error": "not_found"}, status=404)

        try:
            payload = json.loads(request.httprequest.get_data() or b"{}")
        except ValueError:
            return request.make_json_response({"error": "invalid_json"}, status=400)
        if not isinstance(payload, dict):
            return request.make_json_response({"error": "invalid_payload"}, status=400)

        # Run as the configured sync user (sudo: the webhook caller is anonymous),
        # so the chatter shows who made the change.
        config = config.with_user(config.sync_user_id).sudo().with_company(config.company_id)
        log = config._handle_webhook(payload)
        status = 500 if log.state == "error" else 200
        return request.make_json_response(
            {
                "status": log.state,
                "message": log.message,
                "task_id": log.task_id.id or None,
            },
            status=status,
        )
