# Docker deployment

Run the full stack in Docker: web app, PostgreSQL, and Tailwind CSS watch.

**Before starting:** [Configure `.env`](getting-started.md#environment-file-env) for the Docker example (`POSTGRES_HOST=db`).

All commands are from the **repository root**.

---

## Start

Foreground (logs in terminal):

```bash
docker compose up
```

Background:

```bash
docker compose up -d
```

| URL | Purpose |
|-----|---------|
| http://localhost:8000 | Public site |
| http://localhost:8000/wagtail/ | Wagtail admin |

`compose.yaml` runs `runserver_plus` on port 8000 and starts `db` + `tailwind` with the web service.

### Optional: Mailpit (local email)

To catch outbound mail in a web UI:

```bash
docker compose --profile mailpit up
```

| URL | Purpose |
|-----|---------|
| http://localhost:8025 | Mailpit UI |
| `localhost:1025` | SMTP (Compose sets `EMAIL_HOST=mailpit` on `web`) |

Without the profile, contact-form sends fail gracefully (`EMAIL_SEND_ERROR`) and do not crash the app. More: [Getting started — email](getting-started.md#email-local-and-production).

---

## First-time setup

Apply migrations **before** creating a superuser (a fresh DB has no auth tables until migrate runs):

```bash
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
```

After running `createsuperuser`, you'll need to mark the superuser's email as verified before you can login. Alternatively you can run docker with [Mailpit](#optional-mailpit-local-email) to verify the email.

```bash
# update `<username>` below with your superuser's username
docker compose exec web python manage.py shell -c "
from django.contrib.auth import get_user_model
from allauth.account.models import EmailAddress
u = get_user_model().objects.get(username='<username>')
EmailAddress.objects.update_or_create(user=u, email=u.email, defaults={'verified': True, 'primary': True})
"
```

After pulling model changes, run `migrate` again. If you add or change models yourself, create migrations then apply them:

```bash
docker compose exec web python manage.py makemigrations cms
docker compose exec web python manage.py migrate
```

Commit new files under `cms/migrations/` with your PR.

---

## Everyday commands

Prefix app commands with `docker compose exec web`:

| Task | Command |
|------|---------|
| Migrate | `docker compose exec web python manage.py migrate` |
| New migrations | `docker compose exec web python manage.py makemigrations cms` |
| Django shell | `docker compose exec web python manage.py shell` |
| Add dependency | `docker compose exec web uv add <package>` |
| Add dev dependency | `docker compose exec web uv add --group dev <package>` |
| Tests | `docker compose exec web python manage.py test --settings core.settings.test` |

---

## Sync data from a deployed instance

You can get a **scrubbed** snapshot of a deployed instance's database (and optionally media files) into your local (e.g. docker compose) stack. All users, sessions and other personal data is removed during the process. The sync script, and how to use it, is in our private [`argocd-freya` repository](https://github.com/ScilifelabDataCentre/argocd-freya/tree/main/swedish-pathogens-portal/data-sync).

Background reading: [ADR 0017 — scrubbed database snapshots](../architecture/decisions/0017-scrubbed-database-snapshots.md).

---

## Reset environment

Remove containers and images:

```bash
docker compose down --rmi all
```

To also wipe the Postgres volume (full DB reset):

```bash
docker compose down -v --rmi all
```

---

## Related

- [Getting started — `.env`](getting-started.md)
- [Local deployment (uv)](local-deployment.md) — alternative path
- [Developer documentation index](README.md)
