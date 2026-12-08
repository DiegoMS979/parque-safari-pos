
import json

from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import ValidationError
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_http_methods
from operaciones.caja import caja_abierta_requerida

from operaciones.models import Producto, Mesa
from operaciones.servicios import crear_pedido

from .decorators import rol_requerido


# ============================================================
# AUTENTICACION
# ============================================================

class LoginSafariView(LoginView):
    template_name = "usuarios/login.html"
    redirect_authenticated_user = True

    def get_success_url(self):
        return reverse_lazy("usuarios:panel")


# ============================================================
# REDIRECCION SEGUN ROL
# ============================================================

@login_required(login_url="usuarios:login")
def panel(request):
    usuario = request.user


    if usuario.is_superuser:
        return redirect("usuarios:administrador")

    if request.user.rol_id and request.user.rol.nombre == "BARRA":
            return redirect("barra:panel")

    if not usuario.rol_id:
        return HttpResponseForbidden(
            "Tu cuenta no tiene un rol asignado."
        )

    if usuario.rol.nombre == "ADMINISTRADOR":
        return redirect("usuarios:administrador")

    elif usuario.rol.nombre == "CAJERO":
        return redirect("usuarios:cajero")

    elif usuario.rol.nombre == "MESERO":
        return redirect("usuarios:mesero")

    elif usuario.rol.nombre == "COCINA":
        return redirect("operaciones:cocina")

    return HttpResponseForbidden(
        "No tienes un rol válido para acceder al sistema."
    )


# ============================================================
# PANEL ADMINISTRADOR
# ============================================================

@rol_requerido("ADMINISTRADOR")
def panel_administrador(request):
    return render(
        request,
        "usuarios/panel.html",
        {
            "rol": "Administrador",
            "modulo": "Panel de Administración",
        }
    )


# ============================================================
# PANEL CAJERO
# ============================================================

@rol_requerido("CAJERO")
@caja_abierta_requerida
def panel_cajero(request):
    return render(
        request,
        "usuarios/panel.html",
        {
            "rol": "Cajero",
            "modulo": "Panel de Caja y Ventas",
        }
    )


# ============================================================
# PANEL MESERO
# ============================================================

@rol_requerido("MESERO")
def panel_mesero(request):
    return render(
        request,
        "usuarios/panel.html",
        {
            "rol": "Mesero",
            "modulo": "Panel de Mesas y Pedidos",
        }
    )


# ============================================================
# VENTAS - INTEGRACION CON MYSQL
# ============================================================

@rol_requerido("CAJERO")
@caja_abierta_requerida
@require_http_methods(["GET", "POST"])
def prototipo_venta(request):

    # POST: registrar un pedido real en MySQL
    if request.method == "POST":

        if request.content_type != "application/json":
            return JsonResponse(
                {"error": "Se requiere enviar datos JSON."},
                status=415
            )

        try:
            datos = json.loads(request.body)

        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse(
                {"error": "Los datos enviados no son válidos."},
                status=400
            )

        if not isinstance(datos, dict):
            return JsonResponse(
                {"error": "Formato de pedido inválido."},
                status=400
            )

        tipo = datos.get("tipo")
        items = datos.get("items")
        mesa_codigo = datos.get("mesa_codigo")
        observaciones = datos.get("observaciones", "")

        # Validar el tipo de venta
        if tipo not in ("RAPIDA", "MESA"):
            return JsonResponse(
                {"error": "Tipo de venta no válido."},
                status=400
            )

        # Verificar que existan productos
        if not isinstance(items, list) or not items:
            return JsonResponse(
                {"error": "Debes seleccionar productos."},
                status=400
            )

        # Validar observaciones
        if not isinstance(observaciones, str):
            return JsonResponse(
                {"error": "Las observaciones no son válidas."},
                status=400
            )

        if len(observaciones) > 1000:
            return JsonResponse(
                {"error": "Las observaciones son demasiado largas."},
                status=400
            )

        # Validar mesa
        if (
            mesa_codigo is not None
            and not isinstance(mesa_codigo, str)
        ):
            return JsonResponse(
                {"error": "El código de mesa no es válido."},
                status=400
            )

        # Validar los detalles del pedido
        items_validados = []

        for item in items:

            if not isinstance(item, dict):
                return JsonResponse(
                    {"error": "Detalle de producto inválido."},
                    status=400
                )

            producto_id = item.get("producto_id")
            cantidad = item.get("cantidad")
            instrucciones = item.get("instrucciones", "")

            if (
                type(producto_id) is not int
                or type(cantidad) is not int
                or producto_id <= 0
                or cantidad <= 0
                or not isinstance(instrucciones, str)
                or len(instrucciones) > 500
            ):
                return JsonResponse(
                    {
                        "error":
                        "Producto, cantidad o instrucciones inválidos."
                    },
                    status=400
                )

            items_validados.append({
                "producto_id": producto_id,
                "cantidad": cantidad,
                "instrucciones": instrucciones,
            })

        # Registrar el pedido mediante el servicio de operaciones
        try:
            pedido = crear_pedido(
                usuario=request.user,
                tipo=tipo,
                items=items_validados,
                mesa_codigo=mesa_codigo,
                observaciones=observaciones
            )

        except ValidationError as error:
            return JsonResponse(
                {"error": " ".join(error.messages)},
                status=400
            )

        # Calcular el total utilizando precios guardados en MySQL
        total = sum(
            detalle.cantidad * detalle.precio_unitario
            for detalle in pedido.detalles.all()
        )

        # Confirmar el registro
        return JsonResponse(
            {
                "ok": True,
                "mensaje": "Pedido registrado correctamente.",
                "pedido_id": pedido.id,
                "estado": pedido.estado,
                "total": total,
                "comandas": list(
                    pedido.comandas.values(
                        "id",
                        "destino",
                        "estado"
                    )
                )
            },
            status=201
        )

    # GET: consultar productos disponibles en MySQL
    productos = (
        Producto.objects
        .filter(
            activo=True,
            punto_venta__activo=True
        )
        .select_related("punto_venta")
        .order_by("nombre")
    )

    # Consultar mesas habilitadas
    mesas = (
        Mesa.objects
        .filter(habilitada=True)
        .order_by("codigo")
    )

    return render(
        request,
        "usuarios/prototipo_venta.html",
        {
            "productos": productos,
            "mesas": mesas,
        }
    )


# ============================================================
# PROTOTIPO MESERO
# ============================================================

@rol_requerido("MESERO")
def prototipo_mesas(request):
    from operaciones.mesero import gestionar_mesas
    return gestionar_mesas(request)


# ============================================================
# PROTOTIPO ADMINISTRADOR
# ============================================================


@login_required(login_url="usuarios:login")
def prototipo_administrador(request):
    from operaciones.reportes_admin import panel_reportes_admin
    return panel_reportes_admin(request)

