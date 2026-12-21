"""Management command: ``create_verified_super_user``.

Users created with ``createsuperuser`` do not pass through the Wagtail ``after_create_user``
hook, so they would have no allauth ``EmailAddress`` row and would not be able to log in.

This command creates a new superuser with a verified email address for developer convenience.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from allauth.account.models import EmailAddress
from django.contrib.auth.management.commands import createsuperuser
from django.core.management.base import CommandError
from django.db import transaction
from django.db.models.signals import post_save

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractUser


class Command(createsuperuser.Command):
    """Run Django's ``createsuperuser`` and mark the new user's email as verified.

    This means users created via this command can log in immediately,
    without having to verify their email address first.
    """

    help = "Create a superuser whose email address is verified."

    def handle(self, *args, **options) -> None:
        """Create the superuser and their verified email in one transaction."""
        database: str = options["database"]
        new_users: list[AbstractUser] = []

        def collect_new_user(
            sender: type[AbstractUser], instance: AbstractUser, created: bool, **kwargs: object
        ) -> None:
            """Collect the new user instance if it was created.

            createsuperuser does not return the user it creates, so collect it when it is saved.
            """
            if created:
                new_users.append(instance)

        with transaction.atomic(using=database):
            post_save.connect(collect_new_user, sender=self.UserModel)
            super().handle(*args, **options)
            post_save.disconnect(collect_new_user, sender=self.UserModel)

            if not new_users:  # if createsuperuser decided not to create a user
                return
            user = new_users[0]

            if not user.email:
                # createsuperuser does not require it, but we do
                raise CommandError("Superuser not created: you need to provide an email address.")

            # lowercase to match how allauth and our Wagtail hooks store emails.
            email = user.email.lower()
            if EmailAddress.objects.using(database).filter(email__iexact=email).exists():
                raise CommandError(
                    f"Superuser not created: the email address '{email}' "
                    "is already used by another account."
                )
            EmailAddress.objects.using(database).create(
                user=user, email=email, verified=True, primary=True
            )
            self.stdout.write(self.style.SUCCESS(f"Email verified: {email}"))
