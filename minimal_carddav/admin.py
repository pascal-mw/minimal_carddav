# admin.py
from django.contrib import admin
from .models import Contact


@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):
    list_display = ["display_name", "phone_short", "phone_mobile", "email", "revision"]
    search_fields = ["display_name", "email", "phone_short", "phone_mobile"]
    readonly_fields = ["uid", "revision", "updated_at"]

