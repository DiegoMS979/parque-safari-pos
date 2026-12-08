"""Cobro total de pedidos de mesa y venta rápida, sin cobros duplicados.

Etapa 2 de Parque Safari POS. NO cierra turnos de caja; eso va en etapa 3.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from .caja import _es_cajero, turno_caja_abierto
from .models import (
    ConsumoInterno,
    DetallePedido,
    Mesa,
    Pago,
    Pedido,
    TurnoCaja,
)


ESTADOS_COBRABLES = (Pedido.Estado.ABIERTO, Pedido.Estado.CONFIRMADO)


def _monto_pedido(pedido):
    """El total se obtiene de MySQL, jamás del formulario del navegador."""
    return sum(
        linea.cantidad * linea.precio_unitario
        for linea in pedido.detalles.all()
    )


@transaction.atomic
def registrar_pago(usuario, pedido_id, medio, efectivo_recibido=None,
                confirmar_pendientes=False):
    """Registra un pago único y cierra el pedido y la mesa en una transacción.

    El fondo inicial no es venta. El vuelto no es venta adicional.
    """
    if not _es_cajero(usuario):
        raise ValidationError("Solo un cajero activo puede registrar pagos.")
    if type(pedido_id) is not int or pedido_id <= 0:
        raise ValidationError("El número de pedido no es válido.")
    if medio not in Pago.Medio.values:
        raise ValidationError("Selecciona un medio de pago válido.")

    # Bloqueo de caja: evita cobrar durante un cierre de turno y serializa
    # los pagos simultáneos que intente realizar el mismo cajero.
    turno = (TurnoCaja.objects.select_for_update()
            .filter(cajero=usuario, estado=TurnoCaja.Estado.ABIERTA)
            .order_by("-abierta_en", "-pk").first())
    if turno is None:
        raise ValidationError("Primero debes abrir tu caja.")

    try:
        referencia = Pedido.objects.only("pk", "mesa_id", "tipo").get(pk=pedido_id)
    except Pedido.DoesNotExist as exc:
        raise ValidationError("El pedido no existe.") from exc

    # Orden de bloqueo para cuentas de mesa: Mesa -> Pedido, igual que el
    # servicio del Mesero. Revalidar tras bloquear evita carreras.
    mesa = None
    if referencia.tipo == Pedido.Tipo.MESA:
        if referencia.mesa_id is None:
            raise ValidationError("Este pedido de mesa no tiene mesa asociada.")
        mesa = Mesa.objects.select_for_update().get(pk=referencia.mesa_id)

    pedido = Pedido.objects.select_for_update().get(pk=pedido_id)

    if ConsumoInterno.objects.filter(pedido_id=pedido_id).exists():
        raise ValidationError(
            "Este pedido ya fue anotado en una libreta de consumo "
            "interno. No corresponde cobrarlo como venta normal."
        )

    if pedido.estado not in ESTADOS_COBRABLES:
        raise ValidationError("Este pedido ya está cerrado o fue anulado.")
    if Pago.objects.filter(pedido_id=pedido_id).exists():
        raise ValidationError("Este pedido ya tiene un pago registrado.")
    if mesa is not None:
        if pedido.mesa_id != mesa.pk or not mesa.ocupada:
            raise ValidationError("La mesa cambió o no figura ocupada. Revisa la cuenta.")

    detalles = list(DetallePedido.objects.filter(pedido_id=pedido_id))
    if not detalles:
        raise ValidationError("No se puede cobrar una cuenta sin productos.")

    # Una cuenta de mesa con unidades pendientes puede cobrarse solo si el
    # cajero confirma explícitamente que conoce esa situación excepcional.
    pendientes = sum(
        max(0, d.cantidad - d.cantidad_entregada) for d in detalles
    )
    if mesa is not None and pendientes and confirmar_pendientes is not True:
        raise ValidationError(
            f"Quedan {pendientes} unidad(es) sin entrega registrada. "
            "Confirma expresamente que deseas cobrar y liberar la mesa."
        )

    total = sum(d.cantidad * d.precio_unitario for d in detalles)
    if total <= 0:
        raise ValidationError("El importe a cobrar debe ser mayor que cero.")

    recibido = None
    vuelto = 0
    if medio == Pago.Medio.EFECTIVO:
        if type(efectivo_recibido) is not int or efectivo_recibido < total:
            raise ValidationError("El efectivo recibido debe cubrir el total.")
        recibido = efectivo_recibido
        vuelto = efectivo_recibido - total

    pago = Pago.objects.create(
        pedido=pedido, turno=turno, cajero=usuario,
        medio=medio, monto=total,
        efectivo_recibido=recibido, vuelto=vuelto,
    )

    pedido.estado = Pedido.Estado.CERRADO
    pedido.save(update_fields=["estado"])

    if mesa is not None:
        mesa.ocupada = False
        mesa.ocupada_desde = None
        mesa.save(update_fields=["ocupada", "ocupada_desde"])

    return pago


@login_required(login_url="/")
@require_http_methods(["GET"])
def listado_pagos(request):
    if not _es_cajero(request.user):
        return HttpResponseForbidden("Acceso exclusivo del Cajero.")
    turno = turno_caja_abierto(request.user)
    if turno is None:
        return redirect("caja:apertura")

    
    pedidos = (
    Pedido.objects
    .filter(
        estado__in=ESTADOS_COBRABLES,
        detalles__isnull=False,
        pago__isnull=True,
    )
    .exclude(consumo_interno__isnull=False)
    .select_related("mesa", "creado_por")
    .distinct()
    .order_by("creado_en", "pk")[:100]
    )

    cuentas = [{"pedido": p, "total": _monto_pedido(p)} for p in pedidos]

    resumen = (Pago.objects.filter(turno=turno).values("medio")
            .annotate(total=Sum("monto")))
    totales = {fila["medio"]: fila["total"] or 0 for fila in resumen}
    efectivo = totales.get(Pago.Medio.EFECTIVO, 0)

    return render(request, "operaciones/pagos_pendientes.html", {
        "turno": turno,
        "cuentas": cuentas,
        "efectivo_ventas": efectivo,
        "tarjeta_ventas": totales.get(Pago.Medio.TARJETA, 0),
        "transferencia_ventas": totales.get(Pago.Medio.TRANSFERENCIA, 0),
        "efectivo_esperado": turno.fondo_inicial + efectivo,
    })


@login_required(login_url="/")
@require_http_methods(["GET", "POST"])
def cobrar_pedido(request, pedido_id):
    if not _es_cajero(request.user):
        return HttpResponseForbidden("Acceso exclusivo del Cajero.")
    if turno_caja_abierto(request.user) is None:
        return redirect("caja:apertura")

    pedido = get_object_or_404(
        Pedido.objects.select_related("mesa", "creado_por"), pk=pedido_id
    )
    detalles = list(pedido.detalles.select_related("producto").order_by("pk"))
    monto = sum(d.cantidad * d.precio_unitario for d in detalles)
    faltantes = sum(max(0, d.cantidad - d.cantidad_entregada) for d in detalles)
    error = None

    if request.method == "POST":
        medio = request.POST.get("medio", "")
        recibido = None
        if medio == Pago.Medio.EFECTIVO:
            try:
                recibido = int(request.POST.get("efectivo_recibido", ""))
            except (TypeError, ValueError):
                error = "Indica el efectivo recibido en pesos, sin puntos."

        if error is None:
            try:
                pago = registrar_pago(
                    usuario=request.user,
                    pedido_id=pedido.pk,
                    medio=medio,
                    efectivo_recibido=recibido,
                    confirmar_pendientes=(request.POST.get("confirmar_pendientes") == "si"),
                )
            except ValidationError as exc:
                error = " ".join(exc.messages)
            else:
                messages.success(request, f"Pedido #{pedido.pk} cobrado correctamente.")
                return redirect("pagos:comprobante", pago_id=pago.pk)

    return render(request, "operaciones/cobrar_pedido.html", {
        "pedido": pedido,
        "detalles": detalles,
        "total": monto,
        "faltantes": faltantes,
        "error": error,
        "medios": Pago.Medio.choices,
    })


@login_required(login_url="/")
@require_http_methods(["GET"])
def comprobante_pago(request, pago_id):
    if not _es_cajero(request.user):
        return HttpResponseForbidden("Acceso exclusivo del Cajero.")
    pago = get_object_or_404(
        Pago.objects.select_related("pedido__mesa", "turno", "cajero"),
        pk=pago_id, cajero=request.user,
    )
    return render(request, "operaciones/comprobante_pago.html", {"pago": pago})
