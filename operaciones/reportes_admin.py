"""Panel de supervisión de Parque Safari POS (solo lectura).

Calcula ventas únicamente desde pagos confirmados, nunca desde pedidos pendientes.
Filtra por fecha de cobro; los turnos usan su fecha operativa y los cierres
su fecha de cierre. No modifica registros ni crea migraciones.
"""

import csv
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import BigIntegerField, Count, F, Q, Sum
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render
from django.utils import timezone

from .models import CierreCaja, DetallePedido, Mesa, Pago, PuntoVenta, TurnoCaja


def _acceso_administrador(usuario):
    if not usuario.is_authenticated or not usuario.is_active:
        return False
    if usuario.is_superuser:
        return True
    return bool(usuario.rol_id and usuario.rol.nombre == "ADMINISTRADOR")


def _fecha_seleccionada(request):
    valor = request.GET.get("fecha", "").strip()
    if not valor:
        return timezone.localdate(), ""
    try:
        resultado = date.fromisoformat(valor)
        if resultado.isoformat() != valor:
            raise ValueError
        return resultado, ""
    except ValueError:
        return timezone.localdate(), "La fecha indicada no es válida; se muestra la fecha actual."


def _limites_dia(fecha):
    """Rango del dia local [inicio, fin), sin usar CONVERT_TZ de MySQL.

    En algunas instalaciones, MySQL no tiene cargadas las tablas de zonas
    horarias. En ese caso, __date con USE_TZ=True puede devolver cero filas.
    Estos limites se convierten a UTC por Django al consultar DateTimeField.
    """
    inicio = datetime.combine(fecha, time.min)
    fin = datetime.combine(fecha + timedelta(days=1), time.min)
    if settings.USE_TZ:
        zona = timezone.get_current_timezone()
        inicio = timezone.make_aware(inicio, zona)
        fin = timezone.make_aware(fin, zona)
    return inicio, fin


def _texto_csv(valor):
    """Protege celdas de texto contra fórmulas al abrir el CSV en Excel."""
    texto = str(valor or "")
    if texto and texto[0] in ("=", "+", "-", "@", "\t", "\r"):
        texto = "'" + texto
    return texto


@login_required(login_url="usuarios:login")
def panel_reportes_admin(request):
    """Reportes reales, accesibles únicamente al Administrador o superusuario."""
    if not _acceso_administrador(request.user):
        return HttpResponseForbidden("No tienes permiso para consultar los reportes administrativos.")

    fecha, advertencia = _fecha_seleccionada(request)
    inicio, fin = _limites_dia(fecha)

    pagos = (
        Pago.objects.filter(pagado_en__gte=inicio, pagado_en__lt=fin)
        .select_related("pedido__mesa", "cajero", "turno")
    )

    # Exportación de todos los pagos del día; solo el rol autorizado puede descargarla.
    if request.GET.get("exportar") == "csv":
        respuesta = HttpResponse(content_type="text/csv; charset=utf-8")
        respuesta["Content-Disposition"] = (
            f'attachment; filename="ventas_parque_safari_{fecha.isoformat()}.csv"'
        )
        respuesta.write("\ufeff")  # BOM UTF-8: Excel reconoce los acentos.
        escritor = csv.writer(respuesta, delimiter=";")
        escritor.writerow([
            "Fecha/hora del cobro", "N° pago", "N° pedido", "Tipo de venta",
            "Mesa", "Cajero", "N° turno", "Medio de pago", "Monto (CLP)",
            "Efectivo recibido", "Vuelto",
        ])
        for pago in pagos.order_by("pagado_en", "pk").iterator():
            escritor.writerow([
                timezone.localtime(pago.pagado_en).strftime("%d-%m-%Y %H:%M"),
                pago.pk, pago.pedido_id, pago.pedido.get_tipo_display(),
                _texto_csv(pago.pedido.mesa.codigo if pago.pedido.mesa_id else ""),
                _texto_csv(pago.cajero.username), pago.turno_id,
                pago.get_medio_display(), pago.monto,
                pago.efectivo_recibido if pago.efectivo_recibido is not None else "",
                pago.vuelto,
            ])
        return respuesta

    totales = {
        item["medio"]: item["total"] or 0
        for item in pagos.values("medio").annotate(total=Sum("monto"))
    }
    efectivo = totales.get(Pago.Medio.EFECTIVO, 0)
    tarjeta = totales.get(Pago.Medio.TARJETA, 0)
    transferencia = totales.get(Pago.Medio.TRANSFERENCIA, 0)
    total_ventas = efectivo + tarjeta + transferencia
    cantidad_pagos = pagos.count()

    por_cajero = list(
        pagos.values("cajero_id", "cajero__username")
        .annotate(cantidad=Count("pk"), total=Sum("monto"))
        .order_by("-total", "cajero__username")
    )

    # Siempre desde DetallePedido ligado a un Pago: evita contar pedidos sin cobrar.
    productos = list(
        DetallePedido.objects.filter(pedido__pago__pagado_en__gte=inicio, pedido__pago__pagado_en__lt=fin)
        .values("producto_id", "producto__nombre")
        .annotate(
            unidades=Sum("cantidad"),
            ingresos=Sum(
                F("cantidad") * F("precio_unitario"),
                output_field=BigIntegerField(),
            ),
        )
        .order_by("-unidades", "producto__nombre")[:10]
    )

    puntos = list(
        DetallePedido.objects.filter(pedido__pago__pagado_en__gte=inicio, pedido__pago__pagado_en__lt=fin)
        .values("producto__punto_venta__nombre")
        .annotate(
            unidades=Sum("cantidad"),
            ingresos=Sum(
                F("cantidad") * F("precio_unitario"),
                output_field=BigIntegerField(),
            ),
        )
        .order_by("-ingresos")
    )

    # No mezclamos "fecha operativa" de apertura con "fecha de cobro".
    turnos = list(
        TurnoCaja.objects.filter(fecha_operativa=fecha)
        .select_related("cajero")
        .order_by("-abierta_en", "-pk")[:50]
    )
    # Los cierres se filtran por fecha del cierre real.
    cierres_qs = (
        CierreCaja.objects.filter(cerrado_en__gte=inicio, cerrado_en__lt=fin)
        .select_related("turno__cajero", "cerrado_por")
    )
    resumen_diferencias = cierres_qs.aggregate(
        sobrantes=Sum("diferencia", filter=Q(diferencia__gt=0)),
        faltantes=Sum("diferencia", filter=Q(diferencia__lt=0)),
    )
    cierres = list(cierres_qs.order_by("-cerrado_en", "-pk")[:50])

    estado_mesas = Mesa.objects.filter(habilitada=True).aggregate(
        total=Count("pk"),
        ocupadas=Count("pk", filter=Q(ocupada=True)),
    )
    mesas = list(
        Mesa.objects.filter(habilitada=True)
        .order_by("codigo")
        .values("codigo", "ocupada", "ocupada_desde")
    )
    cantidad_puntos = PuntoVenta.objects.filter(activo=True).count()

    return render(request, "usuarios/prototipo_administrador.html", {
        "fecha": fecha,
        "advertencia": advertencia,
        "total_ventas": total_ventas,
        "cantidad_pagos": cantidad_pagos,
        "ventas_efectivo": efectivo,
        "ventas_tarjeta": tarjeta,
        "ventas_transferencia": transferencia,
        "por_cajero": por_cajero,
        "productos": productos,
        "puntos": puntos,
        "cantidad_puntos": cantidad_puntos,
        "turnos": turnos,
        "cierres": cierres,
        "cantidad_cierres": cierres_qs.count(),
        "sobrantes": resumen_diferencias["sobrantes"] or 0,
        "faltantes": resumen_diferencias["faltantes"] or 0,
        "mesas": mesas,
        "mesas_totales": estado_mesas["total"] or 0,
        "mesas_ocupadas": estado_mesas["ocupadas"] or 0,
        "mesas_libres": (estado_mesas["total"] or 0) - (estado_mesas["ocupadas"] or 0),
        "pagos_recientes": list(pagos.order_by("-pagado_en", "-pk")[:30]),
    })
