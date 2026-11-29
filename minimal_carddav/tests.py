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
        for path in ("/carddav/", "/.well-known/carddav", "/carddav/addressbook/"):
            resp = self.propfind(path)
            self.assertEqual(resp.status_code, 401, path)
            self.assertIn("Basic", resp["WWW-Authenticate"])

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
        self.assertEqual(c2.revision, 1)
        c3 = upsert_contact("p", display_name="B")
        self.assertEqual(c3.revision, 2)

    def test_delete_and_restore(self):
        upsert_contact("p", display_name="A")
        self.assertTrue(delete_contact("p"))
        self.assertTrue(Contact.objects.get().is_deleted)
        self.assertFalse(delete_contact("unknown"))
        c = upsert_contact("p", display_name="A")
        self.assertFalse(c.is_deleted)


class AdminTests(TestCase):
    def test_create_two_contacts_via_admin(self):
        admin = User.objects.create_superuser("admin", password="secret")
        self.client.force_login(admin)
        for name in ("First", "Second"):
            resp = self.client.post("/admin/minimal_carddav/contact/add/", {
                "display_name": name, "revision": 1,
            })
            self.assertEqual(resp.status_code, 302, resp.content[:500])
        self.assertEqual(Contact.objects.count(), 2)
        self.assertEqual(len(set(Contact.objects.values_list("uid", flat=True))), 2)
