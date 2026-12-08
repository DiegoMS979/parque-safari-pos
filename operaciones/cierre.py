"""Movimientos de efectivo y cierre de caja individual — Parque Safari POS.

La caja se cierra de forma transaccional. Las ventas provienen de los pagos
registrados, no de los pedidos pendientes. Los montos se calculan en MySQL.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods
import unicodedata

from .caja import _es_cajero, turno_caja_abierto
from .models import CierreCaja, MovimientoCaja, Pago, TurnoCaja


def _pesos(valor, etiqueta):
    """Aceptar exclusivamente enteros no negativos; sin puntos ni comas."""
    try:
        if valor is None or not valor.strip().isdigit():
            raise ValueError
        numero = int(valor)
    except (ValueError, TypeError, AttributeError):
        raise ValidationError(f"{etiqueta}: ingresa un monto entero en pesos, sin puntos.")
    if numero > 999_999_999:
        raise ValidationError(f"{etiqueta}: importe demasiado alto.")
    return numero


def resumen_turno(turno):
    """Resumen consultado desde la base de datos, sin confiar en el navegador."""
    pagos = (Pago.objects.filter(turno_id=turno.pk)
             .values("medio").annotate(total=Sum("monto")))
    p = {item["medio"]: item["total"] or 0 for item in pagos}
    movimientos = (MovimientoCaja.objects.filter(turno_id=turno.pk)
                   .values("tipo").annotate(total=Sum("monto")))
    m = {item["tipo"]: item["total"] or 0 for item in movimientos}

    efectivo = p.get(Pago.Medio.EFECTIVO, 0)
    tarjeta = p.get(Pago.Medio.TARJETA, 0)
    transferencia = p.get(Pago.Medio.TRANSFERENCIA, 0)
    reposiciones = m.get(MovimientoCaja.Tipo.REPOSICION, 0)
    retiros = m.get(MovimientoCaja.Tipo.RETIRO, 0)
    esperado = turno.fondo_inicial + efectivo + reposiciones - retiros

    return {
        "ventas_efectivo": efectivo,
        "ventas_tarjeta": tarjeta,
        "ventas_transferencia": transferencia,
        "reposiciones": reposiciones,
        "retiros": retiros,
        "efectivo_esperado": esperado,
        "ventas_totales": efectivo + tarjeta + transferencia,
    }


def _es_devolucion_fondo(motivo):
    """Detecta motivos que señalan un reembolso del sencillo prestado.

    La devolución se gestiona exclusivamente durante el cierre, no como
    movimiento operativo. Esta comprobación evita errores comunes de
    contabilización; no sustituye una conciliación del efectivo real.
    """
    normalizado = "".join(
        letra for letra in unicodedata.normalize("NFD", motivo.casefold())
        if unicodedata.category(letra) != "Mn"
    )
    normalizado = " ".join(normalizado.split())
    indicadores = (
        "prestamo", "sencillo", "fondo inicial", "fondo prestado",
        "fondo de apertura", "devolucion de fondo", "devolucion del fondo",
        "devolver fondo", "reintegro de fondo", "retorno del fondo",
    )
    return any(indicador in normalizado for indicador in indicadores)


@transaction.atomic
def registrar_movimiento(usuario, tipo, monto, motivo,
                         confirmacion_retiro=False):
    if not _es_cajero(usuario):
        raise ValidationError("Solo un cajero activo puede registrar movimientos.")
    if tipo not in MovimientoCaja.Tipo.values:
        raise ValidationError("Selecciona el tipo de movimiento.")
    if type(monto) is not int or monto <= 0:
        raise ValidationError("El movimiento debe ser mayor que cero.")
    if not isinstance(motivo, str) or not motivo.strip() or len(motivo.strip()) > 500:
        raise ValidationError("Escribe el motivo del movimiento (máximo 500 caracteres).")

    if tipo == MovimientoCaja.Tipo.RETIRO:
        if _es_devolucion_fondo(motivo):
            raise ValidationError(
                "La devolución del préstamo de sencillo no es un retiro operativo. "
                "No registres ese movimiento aquí; declara el fondo devuelto "
                "directamente en el formulario de cierre de caja."
            )
        if confirmacion_retiro is not True:
            raise ValidationError(
                "Confirma que este es un retiro operativo distinto de la "
                "devolución del fondo inicial."
            )

    # Mismo bloqueo utilizado por el servicio de cobros: impide registrar
    # movimientos mientras el turno está siendo cerrado.
    turno = (TurnoCaja.objects.select_for_update()
             .filter(cajero=usuario, estado=TurnoCaja.Estado.ABIERTA)
             .order_by("-abierta_en", "-pk").first())
    if turno is None:
        raise ValidationError("No tienes una caja abierta.")

    # Un retiro no puede superar el efectivo esperado según los registros.
    if tipo == MovimientoCaja.Tipo.RETIRO and monto > resumen_turno(turno)["efectivo_esperado"]:
        raise ValidationError("El retiro supera el efectivo esperado disponible.")

    return MovimientoCaja.objects.create(
        turno=turno,
        tipo=tipo,
        monto=monto,
        motivo=motivo.strip(),
        registrado_por=usuario,
    )


@transaction.atomic
def cerrar_turno(usuario, efectivo_contado, fondo_devuelto,
                 observaciones, confirmacion=False):
    if not _es_cajero(usuario):
        raise ValidationError("Solo un cajero activo puede cerrar su caja.")
    if type(efectivo_contado) is not int or efectivo_contado < 0:
        raise ValidationError("El efectivo contado no es válido.")
    if type(fondo_devuelto) is not int or fondo_devuelto < 0:
        raise ValidationError("El fondo devuelto no es válido.")
    if not isinstance(observaciones, str) or len(observaciones) > 2000:
        raise ValidationError("Las observaciones no pueden superar los 2000 caracteres.")
    if confirmacion is not True:
        raise ValidationError("Debes confirmar el arqueo y la devolución declarada.")

    turno = (TurnoCaja.objects.select_for_update()
             .filter(cajero=usuario, estado=TurnoCaja.Estado.ABIERTA)
             .order_by("-abierta_en", "-pk").first())
    if turno is None:
        raise ValidationError("No tienes una caja abierta o ya fue cerrada.")
    if CierreCaja.objects.filter(turno=turno).exists():
        raise ValidationError("El turno ya tiene un cierre registrado.")

    resumen = resumen_turno(turno)
    diferencia = efectivo_contado - resumen["efectivo_esperado"]

    # Defensa adicional para turnos abiertos que contienen movimientos
    # anteriores a esta corrección, cuando no se separaba el préstamo.
    # Evita declarar nuevamente una devolución ya retirada como movimiento.
    if fondo_devuelto > 0:
        retiros = MovimientoCaja.objects.filter(
            turno=turno, tipo=MovimientoCaja.Tipo.RETIRO
        ).values_list("motivo", flat=True)
        if any(_es_devolucion_fondo(motivo) for motivo in retiros):
            raise ValidationError(
                "Este turno tiene un retiro identificado como devolución del "
                "fondo. No registres una segunda devolución. Solicita al "
                "Administrador revisar y conciliar ese retiro antes de cerrar."
            )

    if fondo_devuelto > turno.fondo_inicial:
        raise ValidationError("No puedes devolver más que el préstamo inicial registrado.")
    if fondo_devuelto > efectivo_contado:
        raise ValidationError("El fondo devuelto no puede superar el efectivo físico contado.")
    if (diferencia != 0 or fondo_devuelto != turno.fondo_inicial) and not observaciones.strip():
        raise ValidationError(
            "Explica en las observaciones la diferencia de caja o la devolución parcial del fondo."
        )

    cierre = CierreCaja.objects.create(
        turno=turno,
        cerrado_por=usuario,
        ventas_efectivo=resumen["ventas_efectivo"],
        ventas_tarjeta=resumen["ventas_tarjeta"],
        ventas_transferencia=resumen["ventas_transferencia"],
        reposiciones=resumen["reposiciones"],
        retiros=resumen["retiros"],
        efectivo_esperado=resumen["efectivo_esperado"],
        efectivo_contado=efectivo_contado,
        diferencia=diferencia,
        fondo_devuelto=fondo_devuelto,
        efectivo_entregado=efectivo_contado - fondo_devuelto,
        observaciones=observaciones.strip(),
    )
    turno.efectivo_contado = efectivo_contado
    turno.cerrada_en = timezone.now()
    turno.estado = TurnoCaja.Estado.CERRADA
    turno.save(update_fields=["efectivo_contado", "cerrada_en", "estado"])
    return cierre


@login_required(login_url="/")
@require_http_methods(["GET", "POST"])
def cierre_caja(request):
    if not _es_cajero(request.user):
        return HttpResponseForbidden("Acceso exclusivo del perfil Cajero.")
    turno = turno_caja_abierto(request.user)
    if turno is None:
        # Si acaba de cerrar, mostrar el comprobante. Sin turno previo, abrir caja.
        anterior = (CierreCaja.objects.filter(turno__cajero=request.user)
                    .order_by("-cerrado_en", "-pk").first())
        if anterior:
            return redirect("caja:comprobante_cierre", cierre_id=anterior.pk)
        return redirect("caja:apertura")

    if request.method == "POST":
        accion = request.POST.get("accion", "")
        try:
            if accion == "movimiento":
                tipo = request.POST.get("tipo", "")
                monto = _pesos(request.POST.get("monto"), "Monto del movimiento")
                motivo = request.POST.get("motivo", "")
                movimiento = registrar_movimiento(
                    request.user, tipo, monto, motivo,
                    confirmacion_retiro=(
                        request.POST.get("confirmar_retiro_operativo") == "si"
                    ),
                )
                messages.success(request, f"Movimiento #{movimiento.pk} registrado correctamente.")
                return redirect("caja:cierre")

            if accion == "cerrar":
                contado = _pesos(request.POST.get("efectivo_contado"), "Efectivo contado")
                devuelto = _pesos(request.POST.get("fondo_devuelto"), "Fondo devuelto")
                observaciones = request.POST.get("observaciones", "")
                cierre = cerrar_turno(
                    usuario=request.user,
                    efectivo_contado=contado,
                    fondo_devuelto=devuelto,
                    observaciones=observaciones,
                    confirmacion=request.POST.get("confirmar_cierre") == "si",
                )
                messages.success(request, f"Caja #{turno.pk} cerrada correctamente.")
                return redirect("caja:comprobante_cierre", cierre_id=cierre.pk)

            raise ValidationError("Acción no válida.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))

    resumen = resumen_turno(turno)
    movimientos = (MovimientoCaja.objects.filter(turno=turno)
                    .select_related("registrado_por")[:30])
    return render(request, "operaciones/cierre_caja.html", {
        "turno": turno,
        "resumen": resumen,
        "movimientos": movimientos,
        "tipos_movimiento": MovimientoCaja.Tipo.choices,
    })


@login_required(login_url="/")
@require_http_methods(["GET"])
def comprobante_cierre(request, cierre_id):
    if not _es_cajero(request.user):
        return HttpResponseForbidden("Acceso exclusivo del perfil Cajero.")
    cierre = get_object_or_404(
        CierreCaja.objects.select_related("turno", "cerrado_por"),
        pk=cierre_id,
        turno__cajero=request.user,
    )
    return render(request, "operaciones/comprobante_cierre.html", {
        "cierre": cierre,
    })
