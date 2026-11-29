# URLconf used only by the test suite (see runtests.py).
from django.contrib import admin
from django.http import HttpResponse
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("public/", lambda request: HttpResponse("public page")),
    path("", include("minimal_carddav.urls")),
]
