from django.urls import path
from .pagos import listado_pagos, cobrar_pedido, comprobante_pago

app_name = "pagos"

urlpatterns = [
    path("", listado_pagos, name="lista"),
    path("cobrar/<int:pedido_id>/", cobrar_pedido, name="cobrar"),
    path("comprobante/<int:pago_id>/", comprobante_pago, name="comprobante"),
]
