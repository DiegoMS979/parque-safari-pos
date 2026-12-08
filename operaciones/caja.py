"""Apertura individual del fondo de caja del Cajero.

Etapa 1: aquí NO se registran pagos ni cierres todavía.
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import TurnoCaja


FONDOS_PERMITIDOS = (30000, 40000, 50000)


def _es_cajero(usuario):
    if not usuario or not usuario.is_authenticated or not usuario.is_active:
        return False
    rol = getattr(usuario, "rol", None)
    return bool(rol and rol.nombre == "CAJERO")


def turno_caja_abierto(usuario):
    """Devuelve el turno del cajero que sigue abierto, si existe."""
    if not _es_cajero(usuario):
        return None
    return (
        TurnoCaja.objects
        .filter(cajero=usuario, estado=TurnoCaja.Estado.ABIERTA)
        .order_by("-abierta_en", "-pk")
        .first()
    )


@transaction.atomic
def abrir_turno_caja(usuario, fondo_inicial):
    """Guarda el préstamo inicial. Evita aperturas simultáneas duplicadas.

    Bloquea la fila única del usuario durante la comprobación y creación.
    Funciona con MySQL/InnoDB.
    """
    if not _es_cajero(usuario):
        raise ValidationError("Solo un Cajero activo puede abrir una caja.")
    if type(fondo_inicial) is not int or fondo_inicial not in FONDOS_PERMITIDOS:
        raise ValidationError("Selecciona un fondo de $30.000, $40.000 o $50.000.")

    get_user_model().objects.select_for_update().get(pk=usuario.pk)

    existente = turno_caja_abierto(usuario)
    if existente:
        return existente, False

    turno = TurnoCaja.objects.create(
        cajero=usuario,
        fecha_operativa=timezone.localdate(),
        fondo_inicial=fondo_inicial,
        estado=TurnoCaja.Estado.ABIERTA,
    )
    return turno, True


@login_required(login_url="/")
@require_http_methods(["GET", "POST"])
def apertura_caja(request):
    if not _es_cajero(request.user):
        return HttpResponseForbidden("Acceso exclusivo del perfil Cajero.")

    if turno_caja_abierto(request.user):
        return redirect("usuarios:cajero")

    if request.method == "POST":
        try:
            fondo = int(request.POST.get("fondo", ""))
        except (TypeError, ValueError):
            fondo = None

        try:
            turno, creado = abrir_turno_caja(request.user, fondo)
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        else:
            if creado:
                messages.success(
                    request,
                    f"Caja #{turno.pk} abierta con ${turno.fondo_inicial:,.0f} de sencillo.".replace(",", "."),
                )
            return redirect("usuarios:cajero")

    return render(request, "operaciones/apertura_caja.html", {
        "fondos": TurnoCaja.FONDOS_PERMITIDOS,
    })


def caja_abierta_requerida(vista):
    """Para el Cajero exige apertura; conserva acceso del Administrador.

    Aplicar a panel_cajero y prototipo_venta, incluidos GET y POST.
    """
    @wraps(vista)
    def protegida(request, *args, **kwargs):
        if _es_cajero(request.user) and turno_caja_abierto(request.user) is None:
            url = reverse("caja:apertura")
            if request.method == "POST" and request.content_type == "application/json":
                return JsonResponse({
                    "error": "Primero debes abrir tu caja para registrar ventas.",
                    "url_apertura": url,
                }, status=409)
            return redirect(url)
        return vista(request, *args, **kwargs)

    return protegida
