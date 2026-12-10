"""Tests for allauth signals."""

from datetime import timedelta

from allauth.mfa.signals import authenticator_added
from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import User
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.exceptions import SessionInterrupted
from django.contrib.sessions.middleware import SessionMiddleware
from django.contrib.sessions.models import Session
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.utils import timezone

from core.allauth.signals import remove_other_active_sessions


class BaseSignalTestCase(TestCase):
    """Base test case for signal tests."""

    def setUp(self):
        """Set up test users and sessions."""
        self.user = User.objects.create_user(username="testuser", password="testpassword")  # noqa: S106
        self.other_user = User.objects.create_user(username="anotheruser", password="testpassword")  # noqa: S106

    def create_session(self, user: User, expired: bool = False, return_session: bool = False):
        """Create a database session for the given user."""
        session = SessionStore()
        session[SESSION_KEY] = str(user.pk)
        session.save()

        if expired:
            Session.objects.filter(session_key=session.session_key).update(
                expire_date=timezone.now() - timedelta(days=1)
            )

        return session if return_session else session.session_key


class TestInvalidateOtherActiveSessions(BaseSignalTestCase):
    """Test the remove_other_active_sessions function and authenticator_added signal handler."""

    def test_current_session_is_not_removed(self):
        """Test the current session remains active."""
        current_session_key = self.create_session(self.user)
        remove_other_active_sessions(self.user.pk, current_session_key)
        session = Session.objects.get(session_key=current_session_key)

        self.assertGreater(session.expire_date, timezone.now())

    def test_another_user_sessions_are_not_removed(self):
        """Test sessions belonging to other users remain active."""
        current_session_key = self.create_session(self.user)
        other_session_key = self.create_session(self.other_user)
        remove_other_active_sessions(self.user.pk, current_session_key)
        session = Session.objects.get(session_key=other_session_key)

        self.assertGreater(session.expire_date, timezone.now())

    def test_other_active_user_sessions_are_removed(self):
        """Test all other active sessions belonging to the user are expired."""
        current_session_key = self.create_session(self.user)
        other_session_keys = [self.create_session(self.user), self.create_session(self.user)]
        remove_other_active_sessions(self.user.pk, current_session_key)

        for session_key in other_session_keys:
            self.assertFalse(Session.objects.filter(session_key=session_key).exists())

    def test_already_expired_sessions_are_not_modified(self):
        """Test already expired sessions remain unchanged."""
        current_session_key = self.create_session(self.user)
        expired_session_key = self.create_session(self.user, expired=True)
        original_expiry = Session.objects.get(session_key=expired_session_key).expire_date

        remove_other_active_sessions(self.user.pk, current_session_key)
        session = Session.objects.get(session_key=expired_session_key)

        self.assertEqual(session.expire_date, original_expiry)


class TestAuthenticatorAddedSignal(BaseSignalTestCase):
    """Test the authenticator_added signal handler."""

    def test_authenticator_added_signal_invalidates_other_sessions(self):
        """Test adding an authenticator invalidates other sessions after commit."""
        factory = RequestFactory()

        request = factory.get("/")
        current_session = self.create_session(self.user, return_session=True)
        request.session = current_session

        other_session_key = self.create_session(self.user)

        with self.captureOnCommitCallbacks(execute=True):
            authenticator_added.send(
                sender=User, request=request, user=self.user, authenticator=object()
            )

        current_session_record = Session.objects.get(session_key=current_session.session_key)

        self.assertGreater(current_session_record.expire_date, timezone.now())
        self.assertFalse(Session.objects.filter(session_key=other_session_key).exists())

    def test_ongoing_request_does_not_restore_deleted_session(self):
        """Test an ongoing request cannot restore a session deleted by the signal."""
        factory = RequestFactory()
        middleware = SessionMiddleware(lambda request: HttpResponse())

        ongoing_session_key = self.create_session(self.user)
        ongoing_request = factory.get("/")
        ongoing_request.session = SessionStore(session_key=ongoing_session_key)
        ongoing_request.session.load()
        ongoing_request.session["some_key"] = "some_value"

        current_request = factory.get("/")
        current_session = self.create_session(self.user, return_session=True)
        current_request.session = current_session

        with self.captureOnCommitCallbacks(execute=True):
            authenticator_added.send(
                sender=User, request=current_request, user=self.user, authenticator=object()
            )

        self.assertFalse(Session.objects.filter(session_key=ongoing_session_key).exists())

        with self.assertRaises(SessionInterrupted):
            middleware.process_response(ongoing_request, HttpResponse())

        self.assertFalse(Session.objects.filter(session_key=ongoing_session_key).exists())
