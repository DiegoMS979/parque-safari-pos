from django.urls import path

from .libretas import inicio_libretas

app_name = "libretas"

urlpatterns = [
    path("", inicio_libretas, name="inicio"),
]
