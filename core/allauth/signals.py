"""Signal handlers for django-allauth."""

from typing import TYPE_CHECKING

from allauth.mfa.signals import authenticator_added
from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.models import Session
from django.db import transaction
from django.dispatch import receiver
from django.utils import timezone

if TYPE_CHECKING:
    from allauth.mfa.models import Authenticator
    from django.contrib.auth.models import User
    from django.http import HttpRequest


def remove_other_active_sessions(user_id: int, current_session_key: str) -> None:
    """Remove all sessions for the given user, except for the current session."""
    now = timezone.now()

    # Get all sessions that have not expired and exclude the current session
    sessions = Session.objects.filter(expire_date__gt=now).exclude(session_key=current_session_key)

    for session in sessions.iterator():
        session_data = session.get_decoded()

        # If the session belongs to the user and is not the current session, delete it
        if session_data.get(SESSION_KEY) == str(user_id):
            session.delete()


@receiver(authenticator_added)
def on_authenticator_added(
    request: HttpRequest, user: User, authenticator: Authenticator, **kwargs: object
) -> None:
    """Remove all other active sessions for the user when a new authenticator is added."""
    current_session_key = request.session.session_key
    user_id = user.pk

    # This ensures that other session are deleted when the new authenticator is added and
    # the user is still logged in other sessions. This is important for security reasons,
    # as it prevents an attacker from using an old session to access the account after a
    # new authenticator is added. A login from another session will be required to access
    # the account after a new authenticator is added.
    transaction.on_commit(lambda: remove_other_active_sessions(user_id, current_session_key))
