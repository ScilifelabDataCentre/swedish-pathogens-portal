"""Tests for the ``scrub_personal_data`` management command."""

from datetime import timedelta
from io import StringIO
from unittest import mock

from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.contrib.sessions.models import Session
from django.core.management import CommandError, call_command
from django.db import connection, models
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from wagtail.contrib.forms.models import FormSubmission
from wagtail.log_actions import log
from wagtail.models import (
    Collection,
    CollectionViewRestriction,
    Comment,
    CommentReply,
    GroupApprovalTask,
    ModelLogEntry,
    Page,
    PageLogEntry,
    PageSubscription,
    PageViewRestriction,
    Revision,
    TaskState,
    Workflow,
    WorkflowTask,
)
from wagtail.users.models import UserProfile

from cms.management.commands.scrub_personal_data import FUTURE_ALLAUTH_MODELS, Command
from cms.pages import BasicPage
from cms.snippets.dashboard_data import DashboardData
from cms.tests.utils import create_test_image

User = get_user_model()


def scrub() -> str:
    """Run the command as if on a copy named ``*_scrub``; return its output."""
    out = StringIO()
    with mock.patch.dict(connection.settings_dict, {"NAME": "spp_scrub"}):
        call_command("scrub_personal_data", stdout=out)
    return out.getvalue()


class ScrubTestCase(TestCase):
    """Two editors and everything on the site that refers to them."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create the editors, their content, history and private values."""
        cls.editor = User.objects.create_user(
            "scrubtest", "scrubtest@example.com", "password", first_name="Scrub"
        )
        cls.reviewer = User.objects.create_user("reviewer", "reviewer@example.com", "password")
        cls.group = Group.objects.create(name="Scrub editors")
        cls.editor.groups.add(cls.group)
        UserProfile.get_for_user(cls.editor)
        EmailAddress.objects.create(
            user=cls.editor, email="scrubtest@example.com", verified=True, primary=True
        )
        Authenticator.objects.create(
            user=cls.editor, type=Authenticator.Type.TOTP, data={"secret": "12345678901234567890"}
        )

        # Content: a page owned and locked by the editor, and an uploaded image
        cls.page = BasicPage(title="Scrub test", slug="scrub-test", owner=cls.editor)
        Page.get_first_root_node().add_child(instance=cls.page)
        cls.image = create_test_image()
        cls.image.uploaded_by_user = cls.editor
        cls.image.save()

        # Private comments, saved with the page's revision
        comment = Comment.objects.create(
            page=cls.page, user=cls.editor, text="private admin comment", contentpath="title"
        )
        CommentReply.objects.create(comment=comment, user=cls.reviewer, text="private reply")
        PageSubscription.objects.create(
            page=cls.page, user=cls.reviewer, comment_notifications=True
        )
        comment.log_create(user=cls.editor)
        Page.objects.filter(pk=cls.page.pk).update(locked=True, locked_by=cls.editor)
        cls.page.refresh_from_db()
        cls.page_revision = cls.page.save_revision(user=cls.editor)

        # A workflow with a review comment
        workflow = Workflow.objects.create(name="Scrub review")
        task = GroupApprovalTask.objects.create(name="Scrub approval")
        WorkflowTask.objects.create(workflow=workflow, task=task, sort_order=0)
        workflow.start(cls.page, cls.editor)
        TaskState.objects.update(comment="private review comment")
        log(
            instance=cls.page,
            action="wagtail.workflow.reject",
            user=cls.reviewer,
            data={"comment": "private review comment"},
        )
        log(instance=cls.editor, action="wagtail.create", user=cls.reviewer)

        # Dashboard data and a revision of it, both naming the uploader as text.
        # bulk_create skips the model's save(), which processes the source file.
        (cls.dashboard_data,) = DashboardData.objects.bulk_create(
            [
                DashboardData(
                    dashboard_title="Cases",
                    dashboard_slug="scrub-cases",
                    source_file="dashboard_data/cases.csv",
                    uploaded_by="scrubtest",
                )
            ]
        )
        dashboard_type = ContentType.objects.get_for_model(DashboardData)
        revision_fields = {
            "content_type": dashboard_type,
            "base_content_type": dashboard_type,
            "object_id": str(cls.dashboard_data.pk),
            "created_at": timezone.now(),
        }
        cls.dashboard_revision = Revision.objects.create(
            **revision_fields,
            content={"dashboard_title": "Cases", "uploaded_by": "scrubtest"},
            user=cls.editor,
        )

        # Values that don't refer to a user but are private
        Session.objects.create(
            session_key="scrubtest-session",
            session_data="data",
            expire_date=timezone.now() + timedelta(days=1),
        )
        FormSubmission.objects.create(page=cls.page, form_data={"name": "A visitor"})
        cls.page_restriction = PageViewRestriction.objects.create(
            page=cls.page,
            restriction_type=PageViewRestriction.PASSWORD,
            password="page secret",  # noqa: S106
        )
        cls.collection_restriction = CollectionViewRestriction.objects.create(
            collection=Collection.get_first_root_node(),
            restriction_type=CollectionViewRestriction.PASSWORD,
            password="collection secret",  # noqa: S106
        )
        cls.login_restriction = PageViewRestriction.objects.create(
            page=Page.get_first_root_node(), restriction_type=PageViewRestriction.LOGIN
        )


class DeleteUsersTests(ScrubTestCase):
    """Users are deleted, and with them the rows that only exist for them."""

    def test_deletes_all_users(self):
        """No users are left, and the output says how many were deleted."""
        output = scrub()

        self.assertFalse(User.objects.exists())
        self.assertIn("Deleted 2 users", output)

    def test_reports_what_was_deleted_with_them(self):
        """The output lists the rows deleted through ``on_delete``."""
        output = scrub()

        self.assertIn("wagtailcore.Comment: 1", output)
        self.assertIn("wagtailcore.PageSubscription: 1", output)
        self.assertIn("wagtailusers.UserProfile:", output)
        self.assertIn("account.EmailAddress: 1", output)
        self.assertIn("mfa.Authenticator: 1", output)

    def test_deletes_rows_that_only_exist_for_users(self):
        """Profiles, comments, replies, subscriptions and group memberships are gone."""
        scrub()

        self.assertFalse(UserProfile.objects.exists())
        self.assertFalse(Comment.objects.exists())
        self.assertFalse(CommentReply.objects.exists())
        self.assertFalse(PageSubscription.objects.exists())
        self.assertFalse(User.groups.through.objects.exists())

    def test_deletes_email_addresses(self):
        """django-allauth email addresses are deleted through ``on_delete``."""
        scrub()

        self.assertFalse(EmailAddress.objects.exists())

    def test_deletes_mfa_authenticators(self):
        """django-allauth MFA authenticators (TOTP secrets, recovery codes) are deleted."""
        scrub()

        self.assertFalse(Authenticator.objects.exists())

    def test_keeps_content_without_its_users(self):
        """Pages, images and groups stay; their user references are emptied."""
        scrub()

        self.page.refresh_from_db()
        self.assertIsNone(self.page.owner)
        self.assertIsNone(self.page.locked_by)
        self.image.refresh_from_db()
        self.assertIsNone(self.image.uploaded_by_user)
        self.assertTrue(Group.objects.filter(pk=self.group.pk).exists())


class PrivateValuesTests(ScrubTestCase):
    """Private values that deleting users doesn't reach."""

    def test_deletes_sessions(self):
        """Sessions are deleted."""
        scrub()

        self.assertFalse(Session.objects.exists())

    def test_deletes_form_submissions(self):
        """What visitors typed into forms is deleted."""
        scrub()

        self.assertFalse(FormSubmission.objects.exists())

    def test_replaces_view_restriction_passwords(self):
        """Each password restriction gets its own new random password, different on each run."""
        scrub()

        self.page_restriction.refresh_from_db()
        self.collection_restriction.refresh_from_db()
        first_run = {self.page_restriction.password, self.collection_restriction.password}
        self.assertEqual(len(first_run), 2)
        self.assertFalse(first_run & {"page secret", "collection secret", ""})

        scrub()

        self.page_restriction.refresh_from_db()
        self.collection_restriction.refresh_from_db()
        second_run = {self.page_restriction.password, self.collection_restriction.password}
        self.assertFalse(first_run & second_run)

    def test_leaves_other_view_restrictions_alone(self):
        """A login restriction has no password and is left as it is."""
        scrub()

        self.login_restriction.refresh_from_db()
        self.assertEqual(self.login_restriction.password, "")


class KeptTests(ScrubTestCase):
    """History, review comments, uploaders and revisions are kept as they are."""

    def test_keeps_log_entries(self):
        """History is kept, and shows a deleted user instead of the editor."""
        page_entries = PageLogEntry.objects.count()
        model_entries = ModelLogEntry.objects.count()
        self.assertTrue(page_entries)
        self.assertTrue(
            ModelLogEntry.objects.filter(object_id=str(self.editor.pk), action="wagtail.create")
        )

        scrub()

        self.assertEqual(PageLogEntry.objects.count(), page_entries)
        self.assertEqual(ModelLogEntry.objects.count(), model_entries)
        # Wagtail's history views load the user with select_related, as here
        entry = PageLogEntry.objects.select_related("user").get(action="wagtail.workflow.reject")
        self.assertEqual(entry.user_display_name, f"user {self.reviewer.pk} (deleted)")

    def test_keeps_workflow_review_comments(self):
        """Task states keep their comments."""
        scrub()

        self.assertFalse(TaskState.objects.exclude(comment="private review comment").exists())

    def test_keeps_dashboard_data_uploader(self):
        """The uploader's username, stored as text, is kept."""
        scrub()

        self.dashboard_data.refresh_from_db()
        self.assertEqual(self.dashboard_data.uploaded_by, "scrubtest")

    def test_keeps_revision_content(self):
        """Revision content is unchanged, including the owner and saved comments."""
        self.page_revision.refresh_from_db()
        self.dashboard_revision.refresh_from_db()
        page_content = self.page_revision.content
        self.assertEqual(page_content["owner"], self.editor.pk)
        self.assertEqual(page_content["wagtail_admin_comments"][0]["text"], "private admin comment")
        dashboard_content = self.dashboard_revision.content

        scrub()

        self.page_revision.refresh_from_db()
        self.assertEqual(self.page_revision.content, page_content)
        self.dashboard_revision.refresh_from_db()
        self.assertEqual(self.dashboard_revision.content, dashboard_content)

    def test_empties_the_revision_author(self):
        """Who saved each revision is emptied through ``on_delete``."""
        scrub()

        self.assertFalse(Revision.objects.filter(user__isnull=False).exists())


class LeftoverCheckTests(ScrubTestCase):
    """The check at the end fails, and undoes the scrub, if personal data is left."""

    def assert_nothing_scrubbed(self) -> None:
        """Everything the scrub would have changed is as it was before."""
        self.assertEqual(User.objects.count(), 2)
        self.assertTrue(Session.objects.exists())
        self.assertTrue(EmailAddress.objects.exists())
        self.page_restriction.refresh_from_db()
        self.assertEqual(self.page_restriction.password, "page secret")
        self.collection_restriction.refresh_from_db()
        self.assertEqual(self.collection_restriction.password, "collection secret")

    def test_passes_after_a_full_scrub(self):
        """With everything scrubbed, the check passes."""
        output = scrub()

        self.assertIn("Leftover check passed", output)

    def test_fails_if_a_session_is_left(self):
        """A session left behind fails and rolls back."""
        with (
            mock.patch.object(Command, "delete_sessions"),
            self.assertRaisesMessage(CommandError, "sessions.Session"),
        ):
            scrub()
        self.assert_nothing_scrubbed()

    def test_fails_if_a_user_is_left(self):
        """A user left behind fails and rolls back."""
        with (
            mock.patch.object(Command, "delete_users"),
            self.assertRaisesMessage(CommandError, User._meta.label),
        ):
            scrub()
        self.assert_nothing_scrubbed()

    def test_fails_if_an_mfa_authenticator_is_left(self):
        """MFA secrets are checked directly, not only through their user being deleted."""
        with (
            mock.patch.object(Command, "delete_users"),
            self.assertRaisesMessage(CommandError, Authenticator._meta.label),
        ):
            scrub()
        self.assert_nothing_scrubbed()

    def test_fails_if_a_view_restriction_password_is_unchanged(self):
        """A password left with its original value fails and rolls back."""
        with (
            mock.patch.object(Command, "replace_view_restriction_passwords"),
            self.assertRaisesMessage(CommandError, "view-restriction passwords"),
        ):
            scrub()
        self.assert_nothing_scrubbed()


class DatabaseNameTests(ScrubTestCase):
    """The command only runs on a copy whose name ends with ``_scrub``."""

    def test_refuses_other_databases(self):
        """On any other database, nothing is changed."""
        with self.assertRaisesMessage(CommandError, "Refusing to scrub the database"):
            call_command("scrub_personal_data", stdout=StringIO())

        self.assertEqual(User.objects.count(), 2)
        self.assertTrue(PageLogEntry.objects.exists())


class UserForeignKeyTests(SimpleTestCase):
    """Deleting users only works if every reference to them allows it."""

    def test_user_foreign_keys_allow_deleting_users(self):
        """A new PROTECT reference would break the scrub.

        DO_NOTHING is only allowed without a database constraint (Wagtail's log
        entries), as with one, deleting users would fail.
        """
        for model in apps.get_models():
            for field in model._meta.concrete_fields:
                if isinstance(field, models.ForeignKey) and field.related_model is User:
                    with self.subTest(field=f"{model._meta.label}.{field.name}"):
                        on_delete = field.remote_field.on_delete
                        if on_delete is models.DO_NOTHING:
                            self.assertFalse(field.db_constraint)
                        else:
                            self.assertIn(on_delete, (models.CASCADE, models.SET_NULL))


class FutureAllauthModelsTests(SimpleTestCase):
    """The future allauth models are listed correctly, so they aren't skipped once installed."""

    def test_labels_belong_to_their_app(self):
        """Each label's app label matches the app it's listed under."""
        for app, labels in FUTURE_ALLAUTH_MODELS.items():
            for label in labels:
                with self.subTest(label=label):
                    self.assertEqual(label.split(".")[0], app.split(".")[-1])

    def test_installed_apps_models_exist(self):
        """Once an app is installed, each of its labels resolves to a model."""
        for app, labels in FUTURE_ALLAUTH_MODELS.items():
            if not apps.is_installed(app):
                continue
            for label in labels:
                with self.subTest(label=label):
                    self.assertTrue(apps.get_model(label))
