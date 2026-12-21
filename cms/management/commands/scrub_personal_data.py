"""Management command: delete all users and personal data from a copy of the database.

Used to make a snapshot of production that can be shared with other deployed or local instances.

Personal data removal handled in 2 ways:
1. All users are deleted via Django, and on_delete cascades to remove rows linked to the user
    by foreign keys (such as profiles, API tokens, comments, django-allauth email addresses and
    MFA authenticators).
2. Some private data that is not autodeleted by Django when the user is deleted is manually removed
    (sessions and form submissions) or replaced (view restriction passwords).

Wagtail content like pages, images, documents are kept as they are. History entries, workflow
review comments, revisions and ``uploaded_by`` on dashboard data are also kept as they are.
For more details on what we have decided to keep and not keep, see
ADR 0017: doc/architecture/decisions/0017-scrubbed-database-snapshots.md

Runs as a single transaction with check_for_leftovers() used as a guard at the end
to help validate the data has been removed.
"""

from __future__ import annotations

import secrets

from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from wagtail.contrib.forms.models import FormSubmission
from wagtail.models import APIToken, CollectionViewRestriction, PageViewRestriction

# These models put pages and collections behind a password, which is stored in plaintext in the db.
VIEW_RESTRICTIONS = (PageViewRestriction, CollectionViewRestriction)

# Future-proofing: allauth apps we may enable later (user sessions, OIDC) and their
# db models that contain personal/private data.
# If their app is installed, the leftover check also requires these to be empty.
FUTURE_ALLAUTH_MODELS = {
    "allauth.usersessions": ["usersessions.UserSession"],
    "allauth.socialaccount": [
        "socialaccount.SocialAccount",
        "socialaccount.SocialToken",
        "socialaccount.SocialApp",
    ],
}


class Command(BaseCommand):
    """Deletes all users and personal/private data from a copy of the database."""

    help = (
        "Delete all users, sessions, form submissions, and replace view-restriction passwords,"
        " in a copy of the database. History, revisions and workflow review comments are kept."
    )

    def handle(self, *args, **options) -> None:
        """Scrub the database in one transaction, then check for leftovers."""
        name = connection.settings_dict["NAME"]
        if not name.endswith("_scrub"):
            raise CommandError(
                f'Refusing to scrub the database "{name}": scrubbing is only allowed on a database '
                'whose name ends with "_scrub".'
            )

        with transaction.atomic():
            original_passwords = self.view_restriction_passwords()
            self.delete_users(get_user_model())
            self.delete_sessions()
            self.delete_form_submissions()
            self.replace_view_restriction_passwords()
            self.delete_social_apps()

            self.check_for_leftovers(original_passwords)

        self.stdout.write("Scrubbing completed successfully.")

    def delete_users(self, user_model: type) -> None:
        """Delete all users via Django.

        This will cascade and delete or nullify many User related entries.
        """
        _, deleted = user_model.objects.all().delete()
        self.stdout.write(f"Deleted {deleted.get(user_model._meta.label, 0)} users, and with them:")
        for label, count in sorted(deleted.items()):
            if label != user_model._meta.label and count:
                self.stdout.write(f"  {label}: {count}")

    def delete_sessions(self) -> None:
        """Delete all sessions."""
        Session.objects.all().delete()

    def delete_form_submissions(self) -> None:
        """Delete what visitors typed into forms."""
        FormSubmission.objects.all().delete()

    def view_restriction_passwords(self) -> set[str]:
        """Passwords of all password-type view restrictions."""
        return {
            password
            for restriction in VIEW_RESTRICTIONS
            for password in restriction.objects.filter(
                restriction_type=restriction.PASSWORD
            ).values_list("password", flat=True)
        }

    def replace_view_restriction_passwords(self) -> None:
        """Give each password-type view restriction its own random password.

        Wagtail stores these passwords as plaintext.
        """
        for restriction in VIEW_RESTRICTIONS:
            restrictions = list(
                restriction.objects.filter(restriction_type=restriction.PASSWORD).only("password")
            )
            for row in restrictions:
                row.password = secrets.token_urlsafe()
            restriction.objects.bulk_update(restrictions, ["password"])

    def delete_social_apps(self) -> None:
        """Delete OIDC client secrets, as deleting users doesn't remove ``SocialApp``.

        NOTE: This is future proofing. Once ``allauth.socialaccount`` is installed, we can
        drop the if statement and just delete the model, like other models.
        """
        if apps.is_installed("allauth.socialaccount"):
            apps.get_model("socialaccount.SocialApp").objects.all().delete()

    def check_for_leftovers(self, original_passwords: set[str]) -> None:
        """Fail if any of the models to check still have rows, or a password is unchanged."""
        models_to_check = [
            get_user_model(),
            Session,
            APIToken,
            EmailAddress,
            Authenticator,
            FormSubmission,
        ]
        for app, labels in FUTURE_ALLAUTH_MODELS.items():
            if apps.is_installed(app):
                models_to_check += [apps.get_model(label) for label in labels]

        leftovers = []
        for model in models_to_check:
            if model.objects.exists():
                leftovers.append(model._meta.label)

        if self.view_restriction_passwords() & original_passwords:
            leftovers.append("view-restriction passwords")

        if leftovers:
            raise CommandError("Personal data is still in: " + ", ".join(leftovers) + ".")
        self.stdout.write("Leftover check passed: no personal data found.")
