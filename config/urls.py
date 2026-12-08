
from django.contrib import admin
from django.urls import path, include
from operaciones.liberar_mesa import liberar_mesa_sin_consumo

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("usuarios.urls")),
    path("cocina/", include("operaciones.urls")),
    path("caja/", include("operaciones.caja_urls")),
    path("pagos/", include("operaciones.pagos_urls")),
    path("administrador/trabajadores/", include("operaciones.usuarios_admin_urls")),
    path("mesero/liberar-sin-consumo/", liberar_mesa_sin_consumo, name="liberar_mesa_sin_consumo"),
    path("barra/", include("operaciones.barra_urls")),
    path("libretas/", include("operaciones.libretas_urls")),
    path("consumos-internos/", include("operaciones.consumos_urls")),

]
