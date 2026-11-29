# minimal_carddav

A minimal, read-only CardDAV server implemented as a reusable Django app. Designed for organizations (universities, clubs, companies) that want to publish a shared address book — maintained server-side — and sync it to Android and iPhone devices automatically.

**Philosophy:** No full CardDAV implementation. Clients can only read. The server manages all contacts programmatically via a simple `upsert_contact` / `delete_contact` API.

---

## Features

- Read-only CardDAV addressbook (clients cannot write)
- Compatible with iOS, Android (DAVx⁵), and Thunderbird (CardBook)
- Supports persons (with structured name + title) and function phones (free-form name)
- Two phone numbers per contact: internal short dial + mobile (important for caller ID)
- Upsert/delete API for integration into existing Django projects
- Admin interface; every change is picked up by clients automatically (content-based ETags)
- Change detection via `getctag` — clients only download the address book when something changed
- HTTP Basic Auth

---

## Requirements

- Python 3.10+
- Django 4.2+

---

## Installation

**1. Copy the app into your project:**

```
your_project/
├── manage.py
├── your_project/
└── minimal_carddav/      ← place here
```

**2. Add to `INSTALLED_APPS` in `settings.py`:**

```python
INSTALLED_APPS = [
    ...
    "minimal_carddav",
]
```

**3. Include URLs in your project's `urls.py`:**

```python
from django.urls import path, include

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("minimal_carddav.urls")),  # ← add this
    ...
]
```

**4. Run migrations:**

```bash
python manage.py migrate
```

**5. Create a dedicated Django user for CardDAV authentication:**

Do **not** use a superuser account — its password ends up on every phone. Create a
plain user and grant it only the permission to read contacts:

```bash
python manage.py shell -c "
from django.contrib.auth.models import Permission, User
u = User.objects.create_user('carddav', password='<long random password>')
u.user_permissions.add(Permission.objects.get(codename='view_contact'))
"
```

Only active users with the permission `minimal_carddav.view_contact` (or superusers)
can read the address book. Authenticated users without it get `403 Forbidden`.
You can require a different permission via `settings.py`:

```python
MINIMAL_CARDDAV_PERMISSION = "myapp.can_sync_phonebook"
```

---

## Usage

### Adding and updating contacts

Use `upsert_contact` from your existing Django app or management commands:

```python
from minimal_carddav.services import upsert_contact, delete_contact

# Person with title
upsert_contact(
    source_id="person_42",          # stable internal ID — never change this
    display_name="Dr. John Doe",
    last_name="Doe",
    first_name="John",
    title="Dr.",
    phone_short="12345",            # internal short dial
    phone_mobile="+49123123456789",  # carrier number
    email="doe@example.com",
)

# Person without title
upsert_contact(
    source_id="person_17",
    display_name="Jane Doe",
    last_name="Doe",
    first_name="Jane",
    phone_short="12345",
    phone_mobile="+49123123456789",
)

# Function phone (no structured name)
upsert_contact(
    source_id="funcphone_gh_oa",
    display_name="Important Function",
    phone_short="12345",
    phone_mobile="+49123123456789",
)
```

`upsert_contact` is fully idempotent — call it as often as you like. It only saves (and triggers a client sync) when data actually changed.

### Deleting contacts

```python
delete_contact("person_42")
```

The contact is deleted. Clients drop it on their next sync because it is no longer listed in the address book.

### Important: `source_id` must be stable

The `source_id` is hashed into a permanent UID. **Never change it** — if you do, a new contact is created instead of updating the existing one. Always use a stable internal database ID, not a name:

```python
# ✅ Good
upsert_contact(source_id=f"person_{person.pk}", ...)

# ❌ Bad — breaks on name change (marriage, etc.)
upsert_contact(source_id="doe_jane", ...)
```

### Updating after a name change

Just call `upsert_contact` with the same `source_id` and the new data:

```python
upsert_contact(
    source_id="person_17",      # same ID as before
    display_name="Smith Jane",
    last_name="Smith",
    first_name="Jane",
    phone_short="12345",
    phone_mobile="+49123123456789",
)
```

---

## Endpoints

| Method | URL | Description |
|--------|-----|-------------|
| `GET/PROPFIND` | `/.well-known/carddav` | Permanent redirect to `/carddav/` (no auth needed) |
| `PROPFIND` | `/carddav/` | DAV root, returns current-user-principal |
| `PROPFIND` | `/carddav/principals/users/1/` | Principal, returns addressbook-home-set |
| `PROPFIND/REPORT` | `/carddav/addressbook/` | Depth 0: addressbook with `getctag`; Depth 1 / REPORT: all contacts incl. vCard data |
| `GET` | `/carddav/contact/<uid>.vcf` | Single vCard |

---

## Client Setup

### iPhone / iPad (iOS)

1. **Settings** → **Contacts** → **Accounts** → **Add Account** → **Other**
2. Tap **Add CardDAV Account**
3. Enter:
   - **Server:** `https://yourdomain.com`
   - **User name:** your Django username
   - **Password:** your Django password
   - **Description:** e.g. "Work Contacts"
4. Tap **Next** — iOS will auto-discover the addressbook via `/.well-known/carddav`

> **Note:** iOS requires HTTPS. Self-signed certificates must be trusted manually under Settings → General → About → Certificate Trust Settings. For internal networks, consider using a proper certificate via Let's Encrypt or your institution's CA.

> **Sync interval:** iOS syncs automatically when the app is opened. There is no manual "sync now" button in the default Contacts app. Changes typically appear within a few minutes.

### Android (DAVx⁵) — recommended

DAVx⁵ is the standard CardDAV client for Android and available on [F-Droid](https://f-droid.org/packages/at.bitfire.davdroid/) (free) and Google Play.

1. Install **DAVx⁵**
2. Tap **+** → **Login with URL and user name**
3. Enter:
   - **Base URL:** `https://yourdomain.com/carddav/`
   - **User name:** your Django username
   - **Password:** your Django password
4. Tap **Login** → select the addressbook → **Create account**
5. Set sync interval under account settings (e.g. every 1 hour)

> **Tip:** DAVx⁵ syncs into the native Android Contacts app. Contacts will appear in phone dialer with caller ID for both the short dial number and the mobile number — as long as both `TEL` fields are present in the vCard, which this app handles automatically.

---

## Security notes

- All CardDAV endpoints require HTTP Basic Auth **and** the permission
  `minimal_carddav.view_contact`; the rest of your project is not affected.
  `/.well-known/carddav` is only a redirect and reveals nothing
- Use HTTPS in production — Basic Auth over plain HTTP sends credentials in base64 (not encrypted)
- Use a dedicated low-privilege account for devices, never a superuser
- Clients are read-only by design: PUT, DELETE, and MKCOL are not implemented
- All vCard values are escaped (RFC 6350), so data from imports cannot inject extra vCard
  properties such as additional phone numbers or URLs

---

## Deployment

The app deliberately leaves transport security and brute-force protection to the layers
that are made for it:

- **HTTPS:** terminate TLS at your web server / reverse proxy and set
  `SECURE_SSL_REDIRECT = True` and `SECURE_HSTS_SECONDS` in Django. Behind a proxy also set
  `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")`.
- **Brute-force protection:** rate-limit `/carddav/` in the proxy (e.g. nginx `limit_req`,
  fail2ban on 401 responses) or install [django-axes](https://github.com/jazzband/django-axes) —
  the app passes the request to `authenticate()`, so axes works out of the box.
- **Logging:** failed logins (401/403) are logged by Django's `django.request` logger; your
  web server's access log records the Basic Auth user.

---

## Extending the app

The app is intentionally minimal. Common extensions:

**Import from CSV:**
```python
import csv
from minimal_carddav.services import upsert_contact

with open("contacts.csv") as f:
    for row in csv.DictReader(f):
        upsert_contact(
            source_id=f"csv_{row['id']}",
            display_name=row["display_name"],
            last_name=row.get("last_name", ""),
            first_name=row.get("first_name", ""),
            phone_short=row.get("phone_short", ""),
            phone_mobile=row.get("phone_mobile", ""),
        )
```

**Sync from your existing Django model:**
```python
from minimal_carddav.models import Contact
from minimal_carddav.services import upsert_contact
from minimal_carddav.utils import make_uid
from myapp.models import Employee

def sync_to_carddav():
    active_ids = set()
    for emp in Employee.objects.filter(active=True):
        source_id = f"employee_{emp.pk}"
        upsert_contact(
            source_id=source_id,
            display_name=emp.full_name,
            last_name=emp.last_name,
            first_name=emp.first_name,
            title=emp.title,
            phone_short=emp.extension,
            phone_mobile=emp.mobile,
            email=emp.email,
        )
        active_ids.add(make_uid(source_id))

    # delete everything that is no longer active — including employees that
    # were removed from the database entirely. Assumes this sync is the only
    # source of contacts (contacts created in the admin would be deleted too).
    Contact.objects.exclude(uid__in=active_ids).delete()
```

---

## Running the tests

```bash
pip install "django>=4.2"
python runtests.py
```

---

## License

MIT
