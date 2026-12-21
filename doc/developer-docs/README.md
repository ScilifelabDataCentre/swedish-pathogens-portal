# Developer documentation

Setup, conventions, and how-tos for developing the **Swedish Pathogens Portal**. Wagtail admin help: [Wagtail docs](https://docs.wagtail.org/).

**New here?** [Getting started](getting-started.md) → [Docker](docker-deployment.md) or [uv](local-deployment.md) → [repository tour](repository-tour.md) → [how-tos](how-to-guides/).

---

## Contents

| Topic | Doc |
|-------|-----|
| Environment (`.env`, prerequisites, email) | [getting-started.md](getting-started.md) |
| Docker deployment | [docker-deployment.md](docker-deployment.md) |
| Sync data from a deployed instance | [docker-deployment.md](docker-deployment.md#sync-data-from-a-deployed-instance) |
| Local deployment (uv) | [local-deployment.md](local-deployment.md) |
| Repo layout | [repository-tour.md](repository-tour.md) |
| Add a page type | [add-a-page-type.md](how-to-guides/add-a-page-type.md) |
| Add a StreamField block | [add-a-streamfield-block.md](how-to-guides/add-a-streamfield-block.md) |
| Add a snippet | [add-a-snippet.md](how-to-guides/add-a-snippet.md) |
| Add a dashboard | [add-a-dashboard.md](how-to-guides/add-a-dashboard.md) |
| Portal Data (listing / downloads) | [portal_data.md](portal_data.md) |
| Dashboard uploads (researcher access) | [dashboard_uploads.md](dashboard_uploads.md) |
| Contact form (behaviour and troubleshooting) | [contact-form.md](contact-form.md) |
| Conventions | [dev-conventions.md](dev-conventions.md) |
| Team decisions (in-repo + Confluence archive) | [decisions/](decisions/README.md) |
| Testing | [testing.md](testing.md) |
| Operations (CI, migrations, deps) | [operations.md](operations.md) |
| Troubleshooting | [troubleshooting.md](troubleshooting.md) |

---

## Run tests

Tests use **PostgreSQL** (`core.settings.test`), not SQLite. Prefer Docker:

```bash
docker compose exec web python manage.py test --settings core.settings.test
```

More: [testing.md](testing.md).

---

## PR expectations

From [`.github/pull_request_template.md`](../../.github/pull_request_template.md) and [Ruff CI](../../.github/workflows/ruff.yaml):

- PR title: `FREYA-XXXX: Short description`
- Link Jira in the PR description
- Ruff lint/format must pass
- Model changes: `makemigrations cms` and commit migrations
- Run tests for the area you changed
- Workflow-impacting changes: add or link a [decision doc](decisions/README.md)

Full index: [dev-conventions.md](dev-conventions.md).

---

## Related

- [Documentation index](../README.md)
- [Architecture ADRs](../architecture/decisions/)
