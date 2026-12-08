from django.urls import path

from . import usuarios_admin

app_name = "admin_usuarios"

urlpatterns = [
    path("", usuarios_admin.listado, name="listado"),
    path("nuevo/", usuarios_admin.crear, name="crear"),
    path("<int:usuario_id>/editar/", usuarios_admin.editar, name="editar"),
    path("<int:usuario_id>/clave/", usuarios_admin.cambiar_clave, name="cambiar_clave"),
]
