"""Panel de Barra para Parque Safari POS.

Lee comandas de destino BARRA y sus líneas ComandaDetalle.
No crea pagos, entregas ni modifica comandas de Cocina.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Prefetch
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import Comanda, ComandaDetalle, Pedido


ESTADOS_ACTIVOS = (Pedido.Estado.ABIERTO, Pedido.Estado.CONFIRMADO)
ESTADOS_TERMINADOS = (Pedido.Estado.CERRADO, Pedido.Estado.ANULADO)


def _permitido(usuario):
    if not usuario.is_authenticated or not usuario.is_active:
        return False
    if usuario.is_superuser:
        return True
    return bool(usuario.rol_id and usuario.rol.nombre in ("BARRA", "ADMINISTRADOR"))


@login_required(login_url="usuarios:login")
@require_http_methods(["GET", "POST"])
def panel_barra(request):
    if not _permitido(request.user):
        return HttpResponseForbidden("Solo el personal de Barra o Administración puede acceder.")

    if request.method == "POST":
        accion = request.POST.get("accion", "")
        identificador = request.POST.get("comanda_id", "")

        if accion not in ("finalizar", "reabrir") or not identificador.isdecimal():
            messages.error(request, "La acción solicitada no es válida.")
            return redirect("barra:panel")

        # Bloquear primero el pedido y después su comanda. Así un cierre
        # concurrente de cuenta no podrá habilitar una preparación antigua.
        comanda_ref = get_object_or_404(
            Comanda.objects.only("id", "pedido_id", "destino"),
            pk=int(identificador),
            destino=Comanda.Destino.BARRA,
        )
        with transaction.atomic():
            pedido = Pedido.objects.select_for_update().get(pk=comanda_ref.pedido_id)
            comanda = Comanda.objects.select_for_update().get(pk=comanda_ref.pk)

            if pedido.estado not in ESTADOS_ACTIVOS:
                messages.error(request, "Esta cuenta ya está cerrada o anulada; su comanda es histórica.")
            elif accion == "finalizar":
                if comanda.estado not in (Comanda.Estado.PENDIENTE, Comanda.Estado.PREPARANDO):
                    messages.warning(request, "La comanda ya no está pendiente.")
                elif not ComandaDetalle.objects.filter(comanda=comanda).exists():
                    messages.error(request, "La comanda no tiene líneas vinculadas. Requiere revisión.")
                else:
                    comanda.estado = Comanda.Estado.LISTA
                    comanda.finalizada_en = timezone.now()
                    comanda.finalizada_por = request.user
                    comanda.save(update_fields=["estado", "finalizada_en", "finalizada_por"])
                    messages.success(request, f"Comanda de Barra #{comanda.pk} lista para entregar.")
            else:  # reabrir
                if comanda.estado != Comanda.Estado.LISTA:
                    messages.warning(request, "La comanda no está finalizada.")
                elif ComandaDetalle.objects.filter(
                    comanda=comanda, detalle__cantidad_entregada__gt=0
                ).exists():
                    messages.error(request, "No puedes reabrir una comanda con productos ya entregados.")
                else:
                    comanda.estado = Comanda.Estado.PENDIENTE
                    comanda.finalizada_en = None
                    comanda.finalizada_por = None
                    comanda.save(update_fields=["estado", "finalizada_en", "finalizada_por"])
                    messages.success(request, f"Comanda #{comanda.pk} devuelta a pendientes.")

        return redirect("barra:panel")

    # Las líneas pertenecen a la comanda específica; nunca se mezclan rondas.
    lineas = Prefetch(
        "lineas",
        queryset=ComandaDetalle.objects.select_related("detalle__producto").order_by("id"),
        to_attr="lineas_barra",
    )
    comandas = (
        Comanda.objects.filter(destino=Comanda.Destino.BARRA)
        .select_related("pedido__mesa", "pedido__creado_por", "finalizada_por")
        .prefetch_related(lineas)
    )
    pendientes = list(
        comandas.filter(
            pedido__estado__in=ESTADOS_ACTIVOS,
            estado__in=(Comanda.Estado.PENDIENTE, Comanda.Estado.PREPARANDO),
        ).order_by("creada_en", "id")
    )
    finalizadas = list(
        comandas.filter(estado=Comanda.Estado.LISTA)
        .order_by("-finalizada_en", "-id")[:30]
    )
    for comanda in finalizadas:
        comanda.puede_reabrir = (
            comanda.pedido.estado in ESTADOS_ACTIVOS
            and bool(comanda.lineas_barra)
            and all(linea.detalle.cantidad_entregada == 0 for linea in comanda.lineas_barra)
        )

    # No presentar comandas de pedidos cobrados como trabajo pendiente.
    incidencias = list(
        comandas.filter(
            pedido__estado__in=ESTADOS_TERMINADOS,
            estado__in=(Comanda.Estado.PENDIENTE, Comanda.Estado.PREPARANDO),
        ).order_by("-creada_en", "-id")[:20]
    )
    return render(request, "operaciones/barra.html", {
        "pendientes": pendientes,
        "finalizadas": finalizadas,
        "incidencias": incidencias,
    })
