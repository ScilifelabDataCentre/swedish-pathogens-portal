"""Tests for the ``create_verified_super_user`` management command."""

from io import StringIO
from unittest import mock

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase

User = get_user_model()


class FakeTTY(StringIO):
    """Pretends to be a terminal."""

    def isatty(self) -> bool:
        """Yes I am a terminal."""
        return True


def run_command(answers: list[str]) -> str:
    """Answer the command's prompts with each answer and return the output.

    Typically this would be:
    ["username", "email"] with password taken from getpass.getpass(), mocked to return "badpassword"
    But can also be:
    ["rejected_username", "accepted_username", "email"]
    """
    output = StringIO()
    with (
        mock.patch("builtins.input", side_effect=answers),
        mock.patch("getpass.getpass", return_value="badpassword"),
    ):
        call_command(
            command_name="create_verified_super_user",
            stdin=FakeTTY(),
            stdout=output,
            stderr=StringIO(),
        )
    return output.getvalue()


class CreateVerifiedSuperUserTests(TestCase):
    """Tests for the create_verified_super_user command."""

    def test_creates_verified_primary_email(self) -> None:
        """The new superuser gets a verified, primary ``EmailAddress``, stored lowercased."""
        output = run_command(answers=["admin", "Admin@Example.com"])

        address = EmailAddress.objects.get(user__username="admin")
        self.assertEqual(address.email, "admin@example.com")
        self.assertTrue(address.verified)
        self.assertTrue(address.primary)
        self.assertIn("Email verified: admin@example.com", output)

    def test_taken_username_then_new_username_verifies_only_the_new_user(self) -> None:
        """When Django rejects a taken username and asks again, the existing user is untouched."""
        existing_user = User.objects.create_user(
            username="existing",
            email="existing@example.com",
            password="badpassword",  # noqa: S106
        )

        run_command(answers=["existing", "admin", "admin@example.com"])

        self.assertTrue(EmailAddress.objects.get(user__username="admin").verified)
        self.assertFalse(EmailAddress.objects.filter(user=existing_user).exists())

    def test_blank_email_creates_no_user(self) -> None:
        """A blank email is refused, and the user Django just created is rolled back."""
        with self.assertRaisesMessage(
            CommandError, "Superuser not created: you need to provide an email address."
        ):
            run_command(answers=["admin", ""])

        self.assertFalse(User.objects.filter(username="admin").exists())

    def test_no_terminal_creates_no_user(self) -> None:
        """Without a terminal Django skips creating the user, and the command stops cleanly."""
        call_command("create_verified_super_user", stdin=StringIO(), stdout=StringIO())

        self.assertFalse(User.objects.exists())

    def _assert_email_in_use_creates_no_user(self, existing_email: str, *, verified: bool) -> None:
        """Check that an email another account has is refused and the new user is not created."""
        first_admin = User.objects.create_user(
            username="first_admin",
            email=existing_email,
            password="badpassword",  # noqa: S106
        )
        EmailAddress.objects.create(
            user=first_admin,
            email=existing_email,
            verified=verified,
            primary=True,
        )

        with self.assertRaisesMessage(
            CommandError,
            "Superuser not created: the email address 'shared@example.com' "
            "is already used by another account.",
        ):
            run_command(answers=["new_admin", "shared@example.com"])

        self.assertFalse(User.objects.filter(username="new_admin").exists())
        self.assertEqual(EmailAddress.objects.count(), 1)

    def test_email_verified_by_another_user_creates_no_user(self) -> None:
        """An email another user has already verified is refused."""
        self._assert_email_in_use_creates_no_user(
            existing_email="shared@example.com", verified=True
        )

    def test_email_unverified_for_another_user_creates_no_user(self) -> None:
        """An email another user has, even unverified, is refused."""
        self._assert_email_in_use_creates_no_user(
            existing_email="shared@example.com", verified=False
        )

    def test_email_stored_with_different_case_creates_no_user(self) -> None:
        """An email stored with different case by another user is refused."""
        self._assert_email_in_use_creates_no_user(
            existing_email="Shared@Example.com", verified=True
        )
