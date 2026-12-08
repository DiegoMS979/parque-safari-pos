
from django.urls import path
from django.contrib.auth.views import LogoutView

from .views import (
    LoginSafariView,
    panel,
    panel_administrador,
    panel_cajero,
    panel_mesero,
    prototipo_venta,
    prototipo_mesas,
    prototipo_administrador,
)

app_name = "usuarios"

urlpatterns = [
    path("", LoginSafariView.as_view(), name="login"),

    path("panel/", panel, name="panel"),

    path(
        "administrador/",
        panel_administrador,
        name="administrador"
    ),

    path(
        "cajero/",
        panel_cajero,
        name="cajero"
    ),

    path(
        "mesero/",
        panel_mesero,
        name="mesero"
    ),

    path(
        "logout/",
        LogoutView.as_view(next_page="usuarios:login"),
        name="logout"
    ),

    path(
        "cajero/venta-demo/",
        prototipo_venta,
        name="prototipo_venta"
    ),

    path(
        "mesero/mesas-demo/",
        prototipo_mesas,
        name="prototipo_mesas"
    ),

    path(
        "administrador/gestion-demo/",
        prototipo_administrador,
        name="prototipo_administrador"
    ),


]

