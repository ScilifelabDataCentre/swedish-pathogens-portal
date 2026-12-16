# 17. Scrubbed database snapshots for non-production instances

**Date**: 2026-12-16

## Status

Proposed

## Related ADRs

- [0006 – Adopt Wagtail as CMS](0006-adopt-wagtail-as-cms.md)
- [0011 – django-allauth for authentication](0011-django-allauth-for-authentication.md)
- [0015 – Implement django-allauth for authentication (Phase 1)](0015-implement-django-allauth-for-authentication.md)
- [0016 – Implement django-allauth Multi-Factor Authentication (Phase 2)](0016-implement-django-allauth-mfa.md)

## Context

Staging, personal dev instances and local setups need realistic data. The production instance has this data but also holds personal and private data such as _user accounts (names, emails, password hashes), sessions, API tokens, django-allauth email addresses, MFA authenticators and page view-restriction passwords_. That data should not leave production.  We have decided internally that _comments, workflow review comments and page history entries_ are allowed to leave production and do not need to be scrubbed/modified. It is also okay for a real usernames to be linked to a comment/page history entry. The site itself is public, so any public content can be copied over as is. Unpublished drafts, old revisions and password-protected pages are also copied over, even though they are not public. Accounts are only created by administrators in the Wagtail admin, so the general public/users of the service do not have accounts. A scrubbed copy of the database is not publicly available, it is only available to developers with production cluster access. 

Wagtail stores all content in the database. Pages, revisions, image and document records, snippets and history are rows in the database. Files (media and datasets) are stored on persistent volumes. Copying over the site's content therefore means copying the database and the contents of the persistent volumes. The media volume contains user avatars, which should not be copied over. The `/datasets` volume is not copied over, as it could become very large and can be easily recreated by running cronjob(s) in the destination instead.

Taking a subset of tables (aka ignoring user tables) does not work as pages, revisions, images, documents and history all reference users, so a `pg_dump` without the users tables won't `pg_restore`.

## Decision

Have a k8s Job that runs in the same namespace as the "source" which makes a **scrubbed database dump**. Restore this scrubbed database dump into the destination and (optionally) copy over the files from the source's `/media` volume into the destination.

- The "source" can be any deployed instance (typically production). 
- The "destination" can be any deployed instance (e.g. staging or a personal dev instance, in the same or a different k8s cluster) or a local dev environment running docker compose. 

A django management command (`manage.py scrub_personal_data`) is responsible for scrubbing a copy of the source database and the process is performed using a helper shell script.

**With this approach, the unscrubbed copy of the database never leaves the production instance's namespace.**


### How the scrub operation works

The scrub operation **deletes all users and personal data**. It is called by a script from the developer's local machine. 

**The script does**:

1. Creates a k8s Job in the source namespace, with a temporary Postgres database running inside the Job's pod.
2. (The Job) dumps the source database (with `pg_dump`) from the read replica and restores it into the temporary Postgres, as a database called `spp_scrub`. The scrub only runs on `spp_scrub`, so the production database is never modified. 
3. (The Job) performs the scrubbing (using a django management command), with the same app image as source.
4. (The Job) creates a dump of the scrubbed database, which the script then copies from the source instance to the developer's machine. 
5. Deletes everything it temporarily created in the source namespace. This also happens if the script fails partway through. 
6. Empties the destination database and restores the dump into it with `pg_restore`. 
7. Updates the Wagtail `Site` records to match the destination, as the restored database will have the source's.
8. (Optional) Copies the `/media` volume (without avatars) from source to the destination.
9. Points users to a `README` on how to finish off the process (e.g. add a new user). 

Steps 6-8 are for deployed destinations. For a local dev instance, the script instead saves the dump (and optionally the media) to the developer's machine inside `/tmp/spp-snapshot`, and the `README` describes how to restore them.


**The following guards against accidentally scrubbing or overwriting production**:

- The script refuses to run if the destination is set as production (hardcoded check).
- The k8s Job's network policies only allow it to connect to the db read replica. 
- The django management command refuses to run on any database not named `*_scrub`.


**The scrubbing process**:

1. **Deletes all users through Django.** `on_delete` removes the rows that only exist for a user (password hashes, profiles, API tokens, django-allauth email addresses, MFA authenticators, page subscriptions, editing sessions, comments and comment replies) and empties user references on content (page owners, image uploaders, revisions, workflow states). The content itself is kept.
2. **Removes private data that isn't linked to users by foreign key:** sessions and form submissions. View-restriction passwords are replaced with random ones, so that pages behind a password in production don't become visible in the destination.
3. **A leftover check runs at the end.** It fails the scrub if the user, session, API token, django-allauth email address, MFA authenticator or form submission tables are not empty, or if any view-restriction password is unchanged.

History entries, workflow review comments, revisions (including any comments inside the revision) and `uploaded_by` on dashboard data (a username stored as text) are left as they are.

## Consequences

### Positive

- User accounts, passwords and sessions never leave the production instance's namespace, as the database dump copied over has already been scrubbed. 
- No new dependency and no need for an extra core/settings module (as compared to when using django-scrubber).
- Relying on Django's internal cascade after a user deletion event means Django automatically handles scrubbing most of the tables for us.
- The scrubbing logic is smaller and more maintainable, as history, revisions and workflow review comments don't need to be modified.
- The source can be any deployed instance (unlike restoring from a backup, as production is the only instance with Barman backups configured).

### Negative

- History entries and revisions are kept but no longer linked to a user in the restored instance.
- The Job needs the credentials for the live production database.
- The source needs at least 2 database instances, as the dump is made from the read replica.
- New tables holding personal/private data need to be checked when added. A test checks that new references to the user model don't break the scrub, but tables not linked to users need to be spotted in review. 
- After every sync, developers will need to create a new account in the destination.  

## Alternatives considered

- **Anonymise with [`django-scrubber`](https://github.com/RegioHelden/django-scrubber) instead of deleting.** Users are kept but given fake names and emails, and values copied into revisions and history get the same fake values. It has been tested and does work on the staging instance's current data.

    - ✅ Provides a more realistic copy of production as fewer entries are removed, users and different permission levels are retained. 
    - ✅ The admin panel pages are more realistic: page owners, revisions, comments and site history show consistent fake users.
    - ❌ Adds a dependency (`django-scrubber`, with `Faker`) and a separate settings module.
    - ❌ Needs more custom code than just deleting the users (but deleting the users also needs custom code as it does not cover all instances of personal/private data).

    This option was ultimately decided against because it adds complexity and we don't think we will make use of this more realistic copy. It's the content that we want, not things like "who did what" or the site's history.

- **Delete users with [`django-scrubber`](https://github.com/RegioHelden/django-scrubber).**

    - ❌ The package only clears or fakes field values (it doesn't delete rows apart from sessions), so deleting users would still be custom code.
    - ❌ Adds a dependency and a settings module without removing any of the custom code.
    - ❌ Its check for unscrubbed fields (`scrub_validation`) needs every model with text fields to be whitelisted, which is too much maintenance work.

- **Copy everything, then scrub on the destination.** This approach means personal/private data leaves the production cluster in the dump. 

- **Restore a production backup instead of dumping from the read replica.** The same process, but the temporary database is a CNPG cluster restored from the Barman backups, instead of being filled with a `pg_dump`.

    - ✅ The process never connects to the live production database, so it doesn't need credentials for it.
    - ❌ Needs a lot more temporary resources in the production namespace (a CNPG cluster and its PVC, a read only S3 key to the backup bucket, secrets and network policies), which all have to be cleaned up reliably.
    - ❌ Only works with production as the `source`, as it is the only instance with backups.

    This idea was tested and it works, but it is more complicated/harder to maintain than the chosen solution. 

- **[Wagtail Transfer](https://github.com/wagtail/wagtail-transfer).** Better suited to selective content imports and updates. It hasn't been updated in a while (~1 year at time of writing), is not tested on Wagtail 8 and we have not tested it, so it is unclear how much work it would need.

- **[PostgreSQL Anonymizer](https://postgresql-anonymizer.readthedocs.io/en/stable/anonymous_dumps/).** A Postgres extension that can make a masked `pg_dump` export directly. It needs the extension installed in production's CNPG cluster and a masking rule for every column with personal data, which we'd have to maintain ourselves instead of relying on Django's cascade.

- **Synthetic data.** Too much maintenance required here as will need to be updated for new page and content types which is exactly what we are trying to avoid. 
