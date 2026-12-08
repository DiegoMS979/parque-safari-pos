
from django.contrib import admin
from django.contrib import admin as django_admin
from django.db import transaction

from .models import TrabajadorInterno, LibretaConsumo

from .models import (
    PuntoVenta,
    Producto,
    Mesa,
    Pedido,
    DetallePedido,
    Comanda,
)


@admin.register(PuntoVenta)
class PuntoVentaAdmin(admin.ModelAdmin):
    list_display = ("id", "nombre", "activo")
    list_filter = ("activo",)
    search_fields = ("nombre",)


@admin.register(Producto)
class ProductoAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "nombre",
        "precio",
        "punto_venta",
        "destino",
        "activo",
    )
    list_filter = ("punto_venta", "destino", "activo")
    search_fields = ("nombre",)


@admin.register(Mesa)
class MesaAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "codigo",
        "habilitada",
        "ocupada",
        "ocupada_desde",
    )
    list_filter = ("habilitada", "ocupada")
    search_fields = ("codigo",)


class DetallePedidoInline(admin.TabularInline):
    model = DetallePedido
    extra = 0


@admin.register(Pedido)
class PedidoAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "tipo",
        "mesa",
        "estado",
        "creado_por",
        "creado_en",
    )
    list_filter = ("tipo", "estado", "creado_en")
    search_fields = (
        "mesa__codigo",
        "creado_por__username",
    )
    inlines = [DetallePedidoInline]


@admin.register(DetallePedido)
class DetallePedidoAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "pedido",
        "producto",
        "cantidad",
        "precio_unitario",
        "cantidad_entregada",
    )


@admin.register(Comanda)
class ComandaAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "pedido",
        "destino",
        "estado",
        "creada_en",
        "finalizada_en",
    )
    list_filter = ("destino", "estado")


@django_admin.register(TrabajadorInterno)
class TrabajadorInternoAdmin(django_admin.ModelAdmin):
    list_display = (
        "codigo",
        "nombres",
        "apellidos",
        "area",
        "activo",
    )

    search_fields = (
        "codigo",
        "nombres",
        "apellidos",
        "area",
    )

    list_filter = ("activo", "area")

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)

        # Crear una libreta solo si todavía no existe.
        LibretaConsumo.objects.get_or_create(
            trabajador=obj
        )


@django_admin.register(LibretaConsumo)
class LibretaConsumoAdmin(django_admin.ModelAdmin):
    list_display = (
        "trabajador",
        "habilitada",
        "creada_en",
    )

    search_fields = (
        "trabajador__codigo",
        "trabajador__nombres",
        "trabajador__apellidos",
    )

    list_filter = ("habilitada",)
    readonly_fields = ("creada_en",)

    # Las libretas se crean desde el registro del trabajador.
    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

