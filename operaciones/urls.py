
from django.urls import path
from .views import panel_cocina
from .caja import apertura_caja

app_name = "operaciones"


urlpatterns = [
    path("", panel_cocina, name="cocina"),
    path("apertura/", apertura_caja, name="apertura"),
]
