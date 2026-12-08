from django.urls import path

from .barra import panel_barra

app_name = "barra"

urlpatterns = [
    path("", panel_barra, name="panel"),
]
