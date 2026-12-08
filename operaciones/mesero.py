"""Integración Mesero -> MySQL para Parque Safari.

Instalar como operaciones/mesero.py y delegar desde usuarios/views.py:
    from operaciones.mesero import gestionar_mesas

    @rol_requerido("MESERO")
    def prototipo_mesas(request):
        return gestionar_mesas(request)

No modifica ni reemplaza operaciones/views.py (Cocina).
"""

import json

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import Prefetch
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from .models import (
    Comanda,
    ComandaDetalle,
    DetallePedido,
    Mesa,
    Pedido,
    Producto,
    RegistroEntrega,
)
from .servicios import (
    crear_pedido,
    ocupar_mesa,
    registrar_entrega,
    trasladar_cuenta_mesa,
)


ACTIVAS = (Pedido.Estado.ABIERTO, Pedido.Estado.CONFIRMADO)


def _iso(fecha):
    return fecha.isoformat() if fecha else None


def _estado_actual():
    """Datos consultados desde MySQL. No confundir con borradores del navegador."""
    detalles = Prefetch(
        "detalles",
        queryset=(
            DetallePedido.objects
            .select_related("producto")
            .prefetch_related("lineas_comanda__comanda")
            .order_by("id")
        ),
        to_attr="lineas_de_cuenta",
    )
    cuentas = (
        Pedido.objects
        .filter(tipo=Pedido.Tipo.MESA, estado__in=ACTIVAS)
        .prefetch_related(detalles)
        .order_by("id")
    )

    por_mesa = {}
    conflictos = set()
    detalles_ids = []
    for cuenta in cuentas:
        if cuenta.mesa_id in por_mesa:
            conflictos.add(cuenta.mesa_id)
        else:
            por_mesa[cuenta.mesa_id] = cuenta
        detalles_ids.extend(detalle.id for detalle in cuenta.lineas_de_cuenta)

    entregas_por_detalle = {}
    if detalles_ids:
        entregas = (
            RegistroEntrega.objects
            .filter(detalle_id__in=detalles_ids)
            .select_related("detalle__producto", "entregado_por")
            .order_by("-entregado_en", "-id")
        )
        for registro in entregas:
            entregas_por_detalle.setdefault(registro.detalle_id, []).append({
                "producto": registro.detalle.producto.nombre,
                "cantidad": registro.cantidad,
                "fecha": _iso(registro.entregado_en),
                "usuario": registro.entregado_por.username,
            })

    mesas = []
    for mesa in Mesa.objects.all().order_by("codigo"):
        cuenta = por_mesa.get(mesa.id)
        detalles_json = []
        historial = []
        total = 0
        pendiente = 0

        if cuenta:
            for detalle in cuenta.lineas_de_cuenta:
                listo = (detalle.producto.destino == Producto.Destino.VENTA or any(
                    linea.comanda.estado == Comanda.Estado.LISTA
                    for linea in detalle.lineas_comanda.all()
                ))
                detalles_json.append({
                    "detalle_id": detalle.id,
                    "nombre": detalle.producto.nombre,
                    "destino": detalle.producto.get_destino_display(),
                    "cantidad": detalle.cantidad,
                    "entregados": detalle.cantidad_entregada,
                    "precio": detalle.precio_unitario,
                    "instrucciones": detalle.instrucciones,
                    "listo": listo,
                })
                total += detalle.cantidad * detalle.precio_unitario
                pendiente += max(0, detalle.cantidad - detalle.cantidad_entregada)
                historial.extend(entregas_por_detalle.get(detalle.id, []))

        historial.sort(key=lambda item: item["fecha"] or "", reverse=True)
        mesas.append({
            "codigo": mesa.codigo,
            "habilitada": mesa.habilitada,
            "ocupada": mesa.ocupada,
            "ocupada_desde": _iso(mesa.ocupada_desde),
            "pedido_id": cuenta.id if cuenta else None,
            "conflicto": mesa.id in conflictos or (mesa.ocupada and not cuenta),
            "estado_pedido": cuenta.estado if cuenta else None,
            "detalles": detalles_json,
            "entregas": historial,
            "total": total,
            "pendientes": pendiente,
        })

    productos = [
        {
            "id": producto.id,
            "nombre": producto.nombre,
            "precio": producto.precio,
            "destino": producto.get_destino_display(),
        }
        for producto in (
            Producto.objects.filter(activo=True, punto_venta__activo=True)
            .order_by("nombre", "id")
        )
    ]
    return {"mesas": mesas, "productos": productos}


def _entero_positivo(valor, nombre):
    if type(valor) is not int or valor <= 0:
        raise ValidationError(f"{nombre} debe ser un entero positivo.")
    return valor


@login_required(login_url="usuarios:login")
@require_http_methods(["GET", "POST"])
def gestionar_mesas(request):
    """GET: pantalla / estado JSON; POST: comandos validados y persistentes."""
    rol = getattr(request.user, "rol", None)
    if not rol or rol.nombre != "MESERO":
        if request.GET.get("api") == "estado" or request.method == "POST":
            return JsonResponse({"error": "Acceso no autorizado."}, status=403)
        return HttpResponseForbidden("Acceso exclusivo del perfil Mesero.")

    if request.method == "GET":
        if request.GET.get("api") == "estado":
            return JsonResponse(_estado_actual())
        return render(request, "usuarios/prototipo_mesas.html")

    if request.content_type != "application/json":
        return JsonResponse({"error": "Se requiere JSON."}, status=415)
    if len(request.body) > 20000:
        return JsonResponse({"error": "Solicitud demasiado extensa."}, status=413)
    try:
        datos = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "JSON inválido."}, status=400)
    if not isinstance(datos, dict):
        return JsonResponse({"error": "Formato de solicitud inválido."}, status=400)

    accion = datos.get("accion")
    try:
        if accion == "ocupar":
            pedido = ocupar_mesa(request.user, datos.get("mesa_codigo"))
            mensaje = f"Mesa {pedido.mesa.codigo} ocupada; cuenta #{pedido.id} abierta."

        elif accion == "enviar_ronda":
            codigo = datos.get("mesa_codigo")
            # El servicio bloquea la mesa, mantiene su cuenta y genera solo
            # las comandas de los productos nuevos de esta solicitud.
            pedido = crear_pedido(
                usuario=request.user,
                tipo=Pedido.Tipo.MESA,
                items=datos.get("items"),
                mesa_codigo=codigo,
                observaciones=datos.get("observaciones", ""),
            )
            mensaje = f"Productos añadidos a la cuenta #{pedido.id} y enviados a preparación."

        elif accion == "entregar":
            detalle_id = _entero_positivo(datos.get("detalle_id"), "Detalle")
            codigo = datos.get("mesa_codigo")
            detalle = DetallePedido.objects.select_related(
                "pedido__mesa", "producto"
            ).filter(pk=detalle_id).first()
            if not detalle or not detalle.pedido.mesa_id:
                raise ValidationError("Detalle o mesa no disponibles.")
            if detalle.pedido.mesa.codigo != codigo:
                raise ValidationError("El producto no pertenece a la mesa indicada.")
            if detalle.producto.destino != Producto.Destino.VENTA:
                disponible = ComandaDetalle.objects.filter(
                    detalle_id=detalle_id,
                    comanda__estado=Comanda.Estado.LISTA,
                ).exists()
                if not disponible:
                    raise ValidationError("Cocina o Barra aún no han marcado este producto como listo.")
            registrar_entrega(request.user, detalle_id, cantidad=1)
            pedido = detalle.pedido
            mensaje = "Entrega registrada en MySQL correctamente."

        elif accion == "trasladar":
            pedido = trasladar_cuenta_mesa(
                usuario=request.user,
                origen_codigo=datos.get("origen"),
                destino_codigo=datos.get("destino"),
            )
            mensaje = f"Cuenta #{pedido.id} trasladada a mesa {pedido.mesa.codigo}."

        else:
            return JsonResponse({"error": "Acción no reconocida."}, status=400)

    except ValidationError as exc:
        return JsonResponse({"error": " ".join(exc.messages)}, status=400)

    return JsonResponse({"ok": True, "mensaje": mensaje, "pedido_id": pedido.id})
