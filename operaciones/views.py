"""Vista de Cocina: cada comanda muestra solo sus propias líneas.

Conservar cualquier otra vista que pudiera existir en operaciones/views.py.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Prefetch
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .models import Comanda, ComandaDetalle


@login_required(login_url="/")
def panel_cocina(request):
    rol = getattr(request.user, "rol", None)
    if not rol or rol.nombre != "COCINA":
        return HttpResponseForbidden(
            "No tienes permiso para acceder al módulo Cocina."
        )

    if request.method == "POST":
        accion = request.POST.get("accion")
        comanda_id = request.POST.get("comanda_id", "")

        if not comanda_id.isdigit():
            return HttpResponseBadRequest("Comanda inválida.")
        if accion not in ("finalizar", "reabrir"):
            return HttpResponseBadRequest("Acción inválida.")

        with transaction.atomic():
            comanda = get_object_or_404(
                Comanda.objects.select_for_update(),
                pk=int(comanda_id),
                destino=Comanda.Destino.COCINA,
            )

            if accion == "finalizar" and comanda.estado in (
                Comanda.Estado.PENDIENTE,
                Comanda.Estado.PREPARANDO,
            ):
                comanda.estado = Comanda.Estado.LISTA
                comanda.finalizada_en = timezone.now()
                comanda.finalizada_por = request.user
                comanda.save(update_fields=[
                    "estado", "finalizada_en", "finalizada_por"
                ])
                messages.success(request, f"Comanda #{comanda.id} finalizada.")

            elif accion == "reabrir" and comanda.estado == Comanda.Estado.LISTA:
                comanda.estado = Comanda.Estado.PENDIENTE
                comanda.finalizada_en = None
                comanda.finalizada_por = None
                comanda.save(update_fields=[
                    "estado", "finalizada_en", "finalizada_por"
                ])
                messages.success(
                    request, f"Comanda #{comanda.id} devuelta a pendientes."
                )

        return redirect("operaciones:cocina")

    # Se consultan las líneas asociadas a cada comanda, NO todos los detalles
    # de la cuenta. Es esencial para soportar varias rondas en la misma mesa.
    lineas_de_comanda = Prefetch(
        "lineas",
        queryset=ComandaDetalle.objects.select_related("detalle__producto")
        .order_by("pk"),
        to_attr="lineas_cocina",
    )

    comandas = (
        Comanda.objects
        .filter(destino=Comanda.Destino.COCINA)
        .select_related("pedido__mesa", "pedido__creado_por")
        .prefetch_related(lineas_de_comanda)
    )

    pendientes = comandas.filter(
        estado__in=(Comanda.Estado.PENDIENTE, Comanda.Estado.PREPARANDO)
    ).order_by("creada_en", "id")

    finalizadas = comandas.filter(
        estado=Comanda.Estado.LISTA
    ).order_by("-finalizada_en", "-id")[:50]

    return render(
        request,
        "operaciones/cocina.html",
        {"pendientes": pendientes, "finalizadas": finalizadas},
    )
