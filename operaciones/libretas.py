"""Administración de trabajadores internos y libretas permanentes del POS.

Primera etapa: alta de trabajador, creación atómica de su libreta única,
búsqueda y consulta de datos. Aún no registra consumos ni cobros.
"""

from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from .models import LibretaConsumo, TrabajadorInterno


class TrabajadorInternoForm(forms.ModelForm):
    class Meta:
        model = TrabajadorInterno
        fields = ("codigo", "nombres", "apellidos", "area", "activo")
        labels = {
            "codigo": "Código del trabajador",
            "nombres": "Nombres",
            "apellidos": "Apellidos",
            "area": "Área de trabajo",
            "activo": "Trabajador activo",
        }
        widgets = {
            "codigo": forms.TextInput(attrs={"placeholder": "Ejemplo: TR-001", "autocomplete": "off"}),
            "nombres": forms.TextInput(attrs={"placeholder": "Nombres"}),
            "apellidos": forms.TextInput(attrs={"placeholder": "Apellidos"}),
            "area": forms.TextInput(attrs={"placeholder": "Ejemplo: Mantención de jaulas"}),
        }

    def clean_codigo(self):
        codigo = self.cleaned_data["codigo"].strip().upper()
        if TrabajadorInterno.objects.filter(codigo__iexact=codigo).exists():
            raise forms.ValidationError("Ya existe un trabajador con ese código. Busca su libreta existente.")
        return codigo


def _puede_administrar(usuario):
    if not usuario.is_authenticated or not usuario.is_active:
        return False
    if usuario.is_superuser:
        return True
    return bool(usuario.rol_id and usuario.rol.nombre == "ADMINISTRADOR")


@login_required(login_url="usuarios:login")
@require_http_methods(["GET", "POST"])
def inicio_libretas(request):
    if not _puede_administrar(request.user):
        return HttpResponseForbidden("Solo Administración puede gestionar libretas de trabajadores.")

    form = TrabajadorInternoForm(request.POST or None, initial={"activo": True})

    if request.method == "POST":
        if form.is_valid():
            try:
                with transaction.atomic():
                    trabajador = form.save()
                    # OneToOneField garantiza una sola libreta por trabajador.
                    LibretaConsumo.objects.get_or_create(trabajador=trabajador)
            except IntegrityError:
                form.add_error(None, "No se pudo guardar el registro; revisa si el código ya existe.")
            else:
                messages.success(request, f"Trabajador {trabajador.codigo} registrado con su libreta permanente.")
                destino = reverse("libretas:inicio") + "?" + urlencode({"trabajador": trabajador.pk})
                return redirect(destino)

    consulta = request.GET.get("q", "").strip()[:80]
    trabajadores = TrabajadorInterno.objects.select_related("libreta").all()
    if consulta:
        trabajadores = trabajadores.filter(
            Q(codigo__icontains=consulta)
            | Q(nombres__icontains=consulta)
            | Q(apellidos__icontains=consulta)
            | Q(area__icontains=consulta)
        )
    trabajadores = trabajadores.order_by("apellidos", "nombres", "codigo")[:200]

    seleccionado = None
    libreta = None
    identificador = request.GET.get("trabajador", "")
    if identificador.isdecimal():
        seleccionado = get_object_or_404(
            TrabajadorInterno.objects.select_related("libreta"), pk=int(identificador)
        )
        libreta = getattr(seleccionado, "libreta", None)

    return render(
        request,
        "operaciones/libretas.html",
        {
            "form": form,
            "trabajadores": trabajadores,
            "consulta": consulta,
            "seleccionado": seleccionado,
            "libreta": libreta,
            "total_trabajadores": TrabajadorInterno.objects.count(),
            "total_libretas": LibretaConsumo.objects.count(),
        },
    )
