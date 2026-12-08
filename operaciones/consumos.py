"""Registro de consumos a crédito en la libreta permanente del personal.

No registra Pago ni modifica dinero recibido en Caja. Se reutiliza
crear_pedido() para crear los detalles y las comandas de Cocina/Barra.
"""

import re
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from .caja import _es_cajero, turno_caja_abierto
from .models import ConsumoInterno, LibretaConsumo, Pedido, Producto, TurnoCaja
from .servicios import crear_pedido


def _items_del_formulario(request, productos):
    """Usa únicamente productos del catálogo activo y cantidades válidas."""
    items = []
    for producto in productos:
        crudo = request.POST.get(f"cantidad_{producto.pk}", "0").strip()
        if not crudo:
            crudo = "0"
        if not re.fullmatch(r"[0-9]{1,2}", crudo):
            raise ValidationError(f"Cantidad inválida para {producto.nombre} (0 a 99).")

        cantidad = int(crudo)
        if not cantidad:
            continue

        instrucciones = request.POST.get(f"instrucciones_{producto.pk}", "").strip()
        if len(instrucciones) > 500:
            raise ValidationError(f"Indicaciones demasiado largas para {producto.nombre}.")

        items.append({
            "producto_id": producto.pk,
            "cantidad": cantidad,
            "instrucciones": instrucciones,
        })

    if not items:
        raise ValidationError("Selecciona al menos un producto con cantidad mayor que cero.")
    if len(items) > 100:
        raise ValidationError("El pedido excede el máximo de 100 líneas.")
    return items


@transaction.atomic
def registrar_consumo_interno(usuario, libreta_id, items, observaciones=""):
    """Crea pedido, comandas y cargo a la libreta, todo o nada en MySQL."""
    if not _es_cajero(usuario):
        raise ValidationError("Solo el personal de Caja puede anotar consumos internos.")
    if type(libreta_id) is not int or libreta_id <= 0:
        raise ValidationError("Selecciona una libreta válida.")

    # Mismo orden inicial de bloqueo que en registrar_pago: primero el turno.
    turno = (
        TurnoCaja.objects.select_for_update()
        .filter(cajero=usuario, estado=TurnoCaja.Estado.ABIERTA)
        .order_by("-abierta_en", "-pk")
        .first()
    )
    if turno is None:
        raise ValidationError("Primero debes abrir tu caja.")

    try:
        libreta = (
            LibretaConsumo.objects.select_for_update()
            .select_related("trabajador")
            .get(pk=libreta_id)
        )
    except LibretaConsumo.DoesNotExist as exc:
        raise ValidationError("La libreta seleccionada no existe.") from exc

    if not libreta.trabajador.activo:
        raise ValidationError("Este trabajador está inactivo.")
    if not libreta.habilitada:
        raise ValidationError("La libreta está deshabilitada para nuevos consumos.")

    if not isinstance(observaciones, str) or len(observaciones) > 1000:
        raise ValidationError("Las observaciones no pueden superar 1000 caracteres.")

    pedido = crear_pedido(
        usuario=usuario,
        tipo=Pedido.Tipo.RAPIDA,
        items=items,
        observaciones=f"Consumo interno · {libreta.trabajador.codigo}. {observaciones.strip()}".strip(),
    )

    # El total se obtiene de los detalles realmente grabados, a precio histórico.
    total = sum(
        detalle.cantidad * detalle.precio_unitario
        for detalle in pedido.detalles.all()
    )
    if total <= 0:
        raise ValidationError("No se puede registrar un consumo de total cero.")

    return ConsumoInterno.objects.create(
        libreta=libreta,
        pedido=pedido,
        registrado_por=usuario,
        total=total,
        observaciones=observaciones.strip(),
    )


@login_required(login_url="usuarios:login")
@require_http_methods(["GET", "POST"])
def pantalla_consumos(request):
    if not _es_cajero(request.user):
        return HttpResponseForbidden("Acceso exclusivo del personal de Caja.")
    if turno_caja_abierto(request.user) is None:
        return redirect("caja:apertura")

    productos = list(
        Producto.objects.filter(activo=True, punto_venta__activo=True)
        .select_related("punto_venta")
        .order_by("punto_venta__nombre", "nombre", "pk")
    )
    q = request.GET.get("q", "").strip()[:100]
    error = None
    seleccionada = None

    if request.method == "POST":
        try:
            libreta_id = int(request.POST.get("libreta_id", ""))
            if request.POST.get("confirmar_identidad") != "si":
                raise ValidationError("Confirma que verificaste la identidad del trabajador.")
            items = _items_del_formulario(request, productos)
            consumo = registrar_consumo_interno(
                usuario=request.user,
                libreta_id=libreta_id,
                items=items,
                observaciones=request.POST.get("observaciones", ""),
            )
        except (ValueError, TypeError):
            error = "Selecciona una libreta válida."
        except ValidationError as exc:
            error = " ".join(exc.messages)
        else:
            messages.success(
                request,
                f"Consumo #{consumo.pk} registrado en la libreta "
                f"{consumo.libreta.trabajador.codigo}. Pedido #{consumo.pedido_id}. "
                f"Cargo: ${consumo.total}. No se registró ningún pago.",
            )
            return redirect(
                reverse("consumos:inicio")
                + "?" + urlencode({"libreta": consumo.libreta_id})
            )

        # Si hubo error, conservar la selección para permitir corregir.
        try:
            seleccionada = LibretaConsumo.objects.select_related("trabajador").get(
                pk=int(request.POST.get("libreta_id", "0"))
            )
        except (ValueError, TypeError, LibretaConsumo.DoesNotExist):
            pass

    elif request.GET.get("libreta", "").isdecimal():
        seleccionada = (
            LibretaConsumo.objects.select_related("trabajador")
            .filter(pk=int(request.GET["libreta"]))
            .first()
        )

    libretas = LibretaConsumo.objects.select_related("trabajador")
    if q:
        libretas = libretas.filter(
            Q(trabajador__codigo__icontains=q)
            | Q(trabajador__nombres__icontains=q)
            | Q(trabajador__apellidos__icontains=q)
            | Q(trabajador__area__icontains=q)
        )
    libretas = libretas.order_by("trabajador__apellidos", "trabajador__nombres")[:40]

    cargos = []
    acumulado = 0
    if seleccionada:
        consulta = ConsumoInterno.objects.filter(libreta=seleccionada)
        acumulado = (
            consulta.filter(estado=ConsumoInterno.Estado.REGISTRADO)
            .aggregate(total=Sum("total"))["total"] or 0
        )
        cargos = list(
            consulta.select_related("pedido", "registrado_por")
            .order_by("-registrado_en", "-pk")[:20]
        )

    return render(request, "operaciones/consumos.html", {
        "productos": productos,
        "libretas": libretas,
        "seleccionada": seleccionada,
        "cargos": cargos,
        "acumulado": acumulado,
        "q": q,
        "error": error,
    })
