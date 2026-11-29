import uuid

from django.db import models

from .utils import escape_text, fold_line, strip_control


class Contact(models.Model):
    uid = models.CharField(max_length=255, unique=True)

    display_name = models.CharField(max_length=255)
    last_name = models.CharField(max_length=100, blank=True)
    first_name = models.CharField(max_length=100, blank=True)
    title = models.CharField(max_length=50, blank=True)
    phone_short = models.CharField(max_length=50, blank=True)  # internal short dial
    phone_mobile = models.CharField(max_length=50, blank=True)  # carrier number
    email = models.EmailField(blank=True)

    revision = models.PositiveBigIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        # Contacts created outside of upsert_contact (e.g. via the admin)
        # have no source_id, so they get a random but permanent UID.
        if not self.uid:
            self.uid = uuid.uuid4().hex
        # Every change of an existing contact gets a new revision (= ETag),
        # no matter whether it comes from upsert_contact, the admin or a shell.
        if self.pk:
            self.revision += 1
        super().save(*args, **kwargs)

    @property
    def etag(self):
        return f'"{self.revision}"'

    def to_vcf(self):
        lines = [
            "BEGIN:VCARD",
            "VERSION:3.0",
            f"UID:{strip_control(self.uid)}",
        ]

        if self.last_name:
            n = ";".join(
                escape_text(v) for v in (self.last_name, self.first_name, "", self.title, "")
            )
        else:
            n = f"{escape_text(self.display_name)};;;;"
        lines.append(f"N:{n}")

        lines.append(f"FN:{escape_text(self.display_name)}")

        if self.phone_short:
            lines.append(f"TEL;TYPE=WORK,VOICE:{strip_control(self.phone_short)}")
        if self.phone_mobile:
            lines.append(f"TEL;TYPE=CELL,VOICE:{strip_control(self.phone_mobile)}")
        if self.email:
            lines.append(f"EMAIL:{strip_control(self.email)}")

        lines.append(f"REV:{self.updated_at.strftime('%Y%m%dT%H%M%SZ')}")
        lines.append("END:VCARD")
        return "\r\n".join(fold_line(line) for line in lines) + "\r\n"

    def __str__(self):
        return self.display_name
