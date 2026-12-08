from django.urls import path

from .caja import apertura_caja
from .cierre import cierre_caja, comprobante_cierre

app_name = "caja"

urlpatterns = [
    path("apertura/", apertura_caja, name="apertura"),
    path("cierre/", cierre_caja, name="cierre"),
    path("cierre/comprobante/<int:cierre_id>/", comprobante_cierre, name="comprobante_cierre"),
]
