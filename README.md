# Odoo Jira Connector

[![tests](https://github.com/sirine2907/odoo-jira-connector/actions/workflows/tests.yml/badge.svg)](https://github.com/sirine2907/odoo-jira-connector/actions/workflows/tests.yml)
![Odoo 17.0](https://img.shields.io/badge/Odoo-17.0-714B67)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![License: LGPL-3](https://img.shields.io/badge/License-LGPL--3-blue)

Odoo 17 module that keeps **Odoo Project tasks in sync with Jira issues in real time**, using Jira webhooks.
Create, update, move or delete an issue in Jira, and the matching task follows in Odoo within a second.

> **Background.** I first built this integration at work, so that the maintenance tickets our team tracks in Jira
> would show up for the managers who work in Odoo. That version was built with Jira Automation and Odoo automation
> rules. Along the way I hit real problems: events arriving out of order, statuses lost when a ticket was created
> directly in "In progress", customers and assignees that did not match between the two tools. This repository packages
> the same logic as a clean, installable, tested Odoo module.

| Tasks created from Jira | Connector configuration |
|---|---|
| ![Tasks](docs/screenshots/tasks.png) | ![Configuration](docs/screenshots/config.png) |
| **Jira tab on the task + chatter history** | **Every webhook call is logged** |
| ![Task](docs/screenshots/task_form.png) | ![Logs](docs/screenshots/logs.png) |

*(UI shown in French: the module ships with a French translation.)*

## Features

- **Real-time sync** from Jira Cloud webhooks: `issue_created`, `issue_updated`, `issue_deleted`.
- **Status → stage mapping** configurable per connector (case-insensitive).
- **Order-independent**: created/updated events are handled as an *upsert*, so an update arriving before the
  creation still produces a single, correct task.
- **Stale event protection**: events older than the last synced Jira `updated` timestamp are ignored.
- **Assignee matching**: Jira assignee → Odoo user by e-mail, then by name; the Jira name is always kept on the task.
- **Customer matching**: a Jira custom field (e.g. `customfield_10050`) is matched to an Odoo contact, ignoring
  technical suffixes like `ACME SARL-02`; missing customers can be created automatically.
- **Deletion**: deleted issues archive the task (or delete it, configurable).
- **Webhook logs** with payload, result and linked task: success / ignored / error.
- **Secure by default**: secret token in the URL (unknown token → 404), token visible to administrators only,
  "regenerate URL" button, changes recorded under a configurable *sync user*.
- Supports Jira descriptions in wiki text (REST v2) **and** Atlassian Document Format (REST v3).
- French translation included.

## How it works

```mermaid
sequenceDiagram
    participant J as Jira Cloud
    participant C as /jira/webhook/<token>
    participant M as jira.connector.config
    participant T as project.task
    J->>C: POST issue_created / updated / deleted (JSON)
    C->>C: find connector by token (404 if unknown)
    C->>M: _handle_webhook(payload) as sync user
    M->>M: savepoint + dispatch on webhookEvent
    alt created / updated
        M->>T: upsert by (connector, issue key)
        Note over M,T: skip if older than jira_updated_at
    else deleted
        M->>T: archive (or unlink)
    end
    M-->>C: jira.webhook.log (success / ignored / error)
    C-->>J: 200 / 500 JSON
```

### Design decisions

| Problem | Choice |
|---|---|
| Jira does not guarantee delivery order | Created and updated events carry the full issue, so both go through the same **upsert**. |
| An old event could overwrite newer data | Store the Jira `updated` timestamp on the task and **ignore older events**. |
| A failing event must not break the sync nor lose its trace | Process each event in a **savepoint**. The data is rolled back, the error log is kept. |
| Webhooks are anonymous | **Secret token** in the URL, unknown token → 404 (no information leak), run as a dedicated **sync user** with `sudo()` so the chatter shows who made the change. |
| Customer names differ between tools (`LE PARRAIN-03` vs `Le Parrain`) | Normalise (strip numeric suffix, case-insensitive match), optionally create the contact. |
| Unique link issue ↔ task | SQL constraint `unique(jira_config_id, jira_key)`. |

## Installation

**With Docker** (Odoo 17 + PostgreSQL):

```bash
git clone https://github.com/sirine2907/odoo-jira-connector.git
cd odoo-jira-connector
docker compose up -d
```

Open http://localhost:8069, create a database, enable developer mode, *Apps → Update Apps List*, then install
**Jira Connector**.

**On an existing Odoo 17**: add this repository to your `addons_path` and install `jira_connector`.

## Configuration

1. **Project → Configuration → Jira → Connectors → New**
   - Jira site URL (`https://your-company.atlassian.net`), project key (`MAIN`), target Odoo project
   - Status mapping, e.g. `À faire → To Do`, `In Progress → WIP`, `Done → Done`
   - Optional: customer custom field id (find it with `GET /rest/api/3/issue/MAIN-1?expand=names`)
2. Copy the **Webhook URL** shown on the connector.
3. In **Jira → Settings → System → WebHooks → Create a WebHook**: paste the URL, tick *Issue: created, updated,
   deleted*, optionally filter with JQL `project = MAIN`.

Your Odoo instance must be reachable from Jira Cloud (public URL).

## Tests

21 tests cover the sync logic and the HTTP endpoint: creation, update, upsert when events arrive out of order,
stale events, deletion, assignee and customer matching, ADF descriptions, invalid payloads, unknown tokens, and the
sync user recorded in the chatter.

```bash
odoo -d test_db -i jira_connector --test-enable --test-tags /jira_connector --stop-after-init
```

They also run on every push with **GitHub Actions** (lint with ruff + Odoo tests in the official `odoo:17.0` image).

## Project structure

```
jira_connector/
├── controllers/main.py              # POST /jira/webhook/<token>
├── models/
│   ├── jira_connector_config.py     # connector, dispatch, upsert, field mapping
│   ├── jira_stage_mapping.py        # Jira status -> Odoo stage
│   ├── jira_webhook_log.py          # call log + autovacuum
│   └── project_task.py              # jira_key, jira_status, jira_url...
├── views/                           # forms, lists, task Jira tab, kanban badge, menus
├── security/ir.model.access.csv
├── i18n/fr.po
└── tests/                           # TransactionCase + HttpCase
```

## Roadmap

- Odoo → Jira direction (comment or transition the issue from Odoo) through the Jira REST API
- Helpdesk tickets as an alternative target model (Odoo Enterprise)
- Initial import of existing issues

## En bref (FR)

Module Odoo 17 qui synchronise en temps réel les tickets Jira avec les tâches Odoo Project via les webhooks Jira :
création, mise à jour, changement de statut et suppression, rapprochement des assignés et des clients, journal de
chaque appel et tests automatisés. Interface traduite en français.

---

Author: **Sirine Ayadi** · License: LGPL-3
