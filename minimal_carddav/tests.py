import base64

from django.contrib.auth.models import Permission, User
from django.test import TestCase, override_settings

from .models import Contact
from .services import delete_contact, upsert_contact
from .utils import escape_text, fold_line


def basic(username, password):
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"HTTP_AUTHORIZATION": f"Basic {token}"}


def unfold(vcf):
    return vcf.replace("\r\n ", "")


class AuthTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.reader = User.objects.create_user("reader", password="secret")
        cls.reader.user_permissions.add(Permission.objects.get(codename="view_contact"))
        cls.nobody = User.objects.create_user("nobody", password="secret")
        cls.inactive = User.objects.create_user("inactive", password="secret", is_active=False)
        cls.inactive.user_permissions.add(Permission.objects.get(codename="view_contact"))
        cls.contact = upsert_contact("p1", display_name="Jane Doe")

    def propfind(self, path, **extra):
        return self.client.generic("PROPFIND", path, **extra)

    def test_carddav_requires_credentials(self):
        for path in ("/carddav/", "/carddav/addressbook/"):
            resp = self.propfind(path)
            self.assertEqual(resp.status_code, 401, path)
            self.assertIn("Basic", resp["WWW-Authenticate"])

    def test_well_known_redirects(self):
        for method in ("GET", "PROPFIND"):
            resp = self.client.generic(method, "/.well-known/carddav")
            self.assertEqual(resp.status_code, 301, method)
            self.assertEqual(resp["Location"], "/carddav/")

    def test_wrong_password(self):
        self.assertEqual(self.propfind("/carddav/", **basic("reader", "wrong")).status_code, 401)

    def test_malformed_headers(self):
        for header in ("Basic", "Basic !!!", "Basic " + base64.b64encode(b"nocolon").decode(),
                       "Bearer abc", "Basic " + base64.b64encode(b"\xff\xfe:x").decode()):
            resp = self.propfind("/carddav/", HTTP_AUTHORIZATION=header)
            self.assertEqual(resp.status_code, 401, header)

    def test_inactive_user_rejected(self):
        self.assertEqual(self.propfind("/carddav/", **basic("inactive", "secret")).status_code, 401)

    def test_user_without_permission_forbidden(self):
        resp = self.client.get(f"/carddav/contact/{self.contact.uid}.vcf", **basic("nobody", "secret"))
        self.assertEqual(resp.status_code, 403)

    def test_user_with_permission_allowed(self):
        resp = self.client.get(f"/carddav/contact/{self.contact.uid}.vcf", **basic("reader", "secret"))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("FN:Jane Doe", resp.content.decode())
        resp = self.propfind("/carddav/addressbook/", HTTP_DEPTH="1", **basic("reader", "secret"))
        self.assertEqual(resp.status_code, 207)
        self.assertIn(self.contact.uid, resp.content.decode())

    def test_superuser_allowed(self):
        User.objects.create_superuser("admin", password="secret")
        self.assertEqual(self.propfind("/carddav/", **basic("admin", "secret")).status_code, 207)

    @override_settings(MINIMAL_CARDDAV_PERMISSION="minimal_carddav.change_contact")
    def test_custom_permission_setting(self):
        self.assertEqual(self.propfind("/carddav/", **basic("reader", "secret")).status_code, 403)

    def test_other_urls_not_affected(self):
        """Auth must only apply to CardDAV views, not to the host project."""
        self.assertEqual(self.client.get("/public/").status_code, 200)
        self.assertEqual(self.client.get("/admin/login/").status_code, 200)


class VCardEscapingTests(TestCase):
    def test_crlf_injection_is_neutralised(self):
        c = upsert_contact(
            "evil",
            display_name="Eve\r\nTEL;TYPE=CELL:+1900666\r\nURL:https://evil.example",
            phone_mobile="+49 1\r\nURL:https://evil.example",
            email="a@b.c\nX-EVIL:1",
        )
        lines = unfold(c.to_vcf()).split("\r\n")
        props = [line.split(":", 1)[0].split(";", 1)[0] for line in lines if line]
        self.assertNotIn("URL", props)
        self.assertNotIn("X-EVIL", props)
        self.assertEqual(props.count("TEL"), 1)
        self.assertIn("FN:Eve\\nTEL\\;TYPE=CELL:+1900666\\nURL:https://evil.example", lines)

    def test_structured_name_escaping(self):
        c = upsert_contact("n", display_name="X", last_name="Doe;Evil", first_name="Jo,hn", title="Dr.")
        self.assertIn("N:Doe\\;Evil;Jo\\,hn;;Dr.;", c.to_vcf().split("\r\n"))

    def test_name_without_last_name(self):
        c = upsert_contact("f", display_name="Pforte; Haupteingang")
        self.assertIn("N:Pforte\\; Haupteingang;;;;", c.to_vcf().split("\r\n"))

    def test_escape_text(self):
        self.assertEqual(escape_text("a\\b,c;d\ne\x00"), "a\\\\b\\,c\\;d\\ne")

    def test_line_folding(self):
        line = "FN:" + "ä" * 100
        folded = fold_line(line)
        for part in folded.split("\r\n"):
            self.assertLessEqual(len(part.encode("utf-8")), 75)
        self.assertEqual(folded.replace("\r\n ", ""), line)

    def test_xml_escaped_in_addressbook(self):
        perm = Permission.objects.get(codename="view_contact")
        User.objects.create_user("r", password="pw").user_permissions.add(perm)
        upsert_contact("x", display_name="</card:address-data><evil/>")
        resp = self.client.generic("PROPFIND", "/carddav/addressbook/", HTTP_DEPTH="1", **basic("r", "pw"))
        self.assertNotIn("<evil/>", resp.content.decode())


class ModelAndServiceTests(TestCase):
    def test_uid_generated_when_created_without_source_id(self):
        a = Contact.objects.create(display_name="A")
        b = Contact.objects.create(display_name="B")
        self.assertTrue(a.uid)
        self.assertTrue(b.uid)
        self.assertNotEqual(a.uid, b.uid)

    def test_upsert_is_idempotent(self):
        c1 = upsert_contact("p", display_name="A")
        c2 = upsert_contact("p", display_name="A")
        self.assertEqual(c1.pk, c2.pk)
        self.assertEqual((c2.etag, c2.updated_at), (c1.etag, c1.updated_at))
        c3 = upsert_contact("p", display_name="B")
        self.assertNotEqual(c3.etag, c1.etag)

    def test_delete_removes_contact(self):
        upsert_contact("p", display_name="A")
        self.assertTrue(delete_contact("p"))
        self.assertFalse(Contact.objects.exists())
        self.assertFalse(delete_contact("p"))

    def test_etag_changes_on_any_save(self):
        c = Contact.objects.create(display_name="A")
        old = c.etag
        c.display_name = "B"
        c.save()
        self.assertNotEqual(c.etag, old)

    def test_recreated_contact_gets_new_etag_and_ctag(self):
        """Delete + re-create with the same source_id between two client syncs
        must not reuse the old ETag/ctag, otherwise clients keep stale data."""
        from .views import ctag
        old = upsert_contact("emp_7", display_name="Max", phone_mobile="+49 111")
        old_etag, old_ctag = old.etag, ctag()
        delete_contact("emp_7")
        new = upsert_contact("emp_7", display_name="Max", phone_mobile="+49 999")
        self.assertEqual(new.uid, old.uid)
        self.assertNotEqual(new.etag, old_etag)
        self.assertNotEqual(ctag(), old_ctag)


class CtagTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser("admin", password="pw")

    def get_ctag(self):
        resp = self.client.generic("PROPFIND", "/carddav/addressbook/", HTTP_DEPTH="0", **basic("admin", "pw"))
        self.assertEqual(resp.status_code, 207)
        body = resp.content.decode()
        self.assertNotIn("sync-token", body)
        return body.split("<cs:getctag>")[1].split("</cs:getctag>")[0]

    def test_ctag_changes_on_add_change_delete_only(self):
        empty = self.get_ctag()
        upsert_contact("a", display_name="A")
        added = self.get_ctag()
        self.assertNotEqual(added, empty)
        upsert_contact("a", display_name="A")  # no change
        self.assertEqual(self.get_ctag(), added)
        upsert_contact("a", display_name="A2")
        changed = self.get_ctag()
        self.assertNotEqual(changed, added)
        delete_contact("a")
        self.assertEqual(self.get_ctag(), empty)

    def test_deleted_contact_not_listed(self):
        keep = upsert_contact("keep", display_name="Keep")
        gone = upsert_contact("gone", display_name="Gone")
        delete_contact("gone")
        resp = self.client.generic("PROPFIND", "/carddav/addressbook/", HTTP_DEPTH="1", **basic("admin", "pw"))
        body = resp.content.decode()
        self.assertIn(keep.uid, body)
        self.assertNotIn(gone.uid, body)
        resp = self.client.get(f"/carddav/contact/{gone.uid}.vcf", **basic("admin", "pw"))
        self.assertEqual(resp.status_code, 404)


class AdminTests(TestCase):
    def test_create_two_contacts_via_admin(self):
        admin = User.objects.create_superuser("admin", password="secret")
        self.client.force_login(admin)
        for name in ("First", "Second"):
            resp = self.client.post("/admin/minimal_carddav/contact/add/", {
                "display_name": name,
            })
            self.assertEqual(resp.status_code, 302, resp.content[:500])
        self.assertEqual(Contact.objects.count(), 2)
        self.assertEqual(len(set(Contact.objects.values_list("uid", flat=True))), 2)
        c = Contact.objects.get(display_name="First")
        old_etag = c.etag
        self.client.post(f"/admin/minimal_carddav/contact/{c.pk}/change/", {"display_name": "Renamed"})
        c.refresh_from_db()
        self.assertEqual(c.display_name, "Renamed")
        self.assertNotEqual(c.etag, old_etag)
