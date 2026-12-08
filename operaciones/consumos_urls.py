from django.urls import path

from .consumos import pantalla_consumos

app_name = "consumos"
urlpatterns = [
    path("", pantalla_consumos, name="inicio"),
]
