"""Administración de cuentas de trabajadores desde el POS Parque Safari.

Permisos comprobados en el servidor; no modifica cuentas superusuario ni borra usuarios.
Los cambios se registran en django_admin_log sin almacenar contraseñas.
"""

from functools import wraps

from django.contrib import messages
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .usuarios_admin_forms import UsuarioClaveForm, UsuarioCrearForm, UsuarioEditarForm

Usuario = get_user_model()


def _admin_requerido(vista):
    @login_required(login_url="usuarios:login")
    @wraps(vista)
    def protegida(request, *args, **kwargs):
        usuario = request.user
        autorizado = (
            usuario.is_active
            and (usuario.is_superuser or (usuario.rol_id and usuario.rol.nombre == "ADMINISTRADOR"))
        )
        if not autorizado:
            return HttpResponseForbidden("Solo el Administrador puede gestionar trabajadores.")
        return vista(request, *args, **kwargs)
    return protegida


def _auditar(request, usuario, accion, descripcion):
    # No guardar contraseñas en la bitácora.
    LogEntry.objects.create(
        user=request.user,
        content_type=ContentType.objects.get_for_model(Usuario),
        object_id=str(usuario.pk),
        object_repr=str(usuario)[:200],
        action_flag=accion,
        change_message=descripcion,
    )


@_admin_requerido
@require_http_methods(["GET"])
def listado(request):
    usuarios = (
        Usuario.objects.filter(is_superuser=False)
        .select_related("rol")
        .order_by("username")
    )
    return render(request, "operaciones/usuarios_admin_listado.html", {
        "usuarios": usuarios,
        "cantidad": usuarios.count(),
        "activos": usuarios.filter(is_active=True).count(),
    })


@_admin_requerido
@require_http_methods(["GET", "POST"])
def crear(request):
    form = UsuarioCrearForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                usuario = form.save()
                _auditar(request, usuario, ADDITION, "Creación de trabajador desde el POS.")
        except IntegrityError:
            form.add_error(None, "No se pudo guardar. Revisa si el usuario o correo ya existe.")
        else:
            messages.success(request, f"Usuario «{usuario.username}» creado correctamente.")
            return redirect("admin_usuarios:listado")
    return render(request, "operaciones/usuarios_admin_formulario.html", {
        "form": form, "modo": "crear", "titulo": "Crear trabajador",
        "descripcion": "Define su rol y una contraseña inicial segura.",
    })


@_admin_requerido
@require_http_methods(["GET", "POST"])
def editar(request, usuario_id):
    objetivo = get_object_or_404(Usuario, pk=usuario_id, is_superuser=False)
    form = UsuarioEditarForm(request.POST or None, instance=objetivo, operador=request.user)
    if request.method == "POST" and form.is_valid():
        cambios = ", ".join(form.changed_data) or "Sin cambios"
        try:
            with transaction.atomic():
                usuario = form.save()
                _auditar(request, usuario, CHANGE, f"Actualización de trabajador: {cambios}.")
        except IntegrityError:
            form.add_error(None, "No se pudo actualizar. Revisa los datos ingresados.")
        else:
            messages.success(request, f"Usuario «{usuario.username}» actualizado.")
            return redirect("admin_usuarios:listado")
    return render(request, "operaciones/usuarios_admin_formulario.html", {
        "form": form, "modo": "editar", "titulo": "Editar trabajador",
        "descripcion": "Cambiar rol, datos o estado de la cuenta.",
        "objetivo": objetivo,
    })


@_admin_requerido
@require_http_methods(["GET", "POST"])
def cambiar_clave(request, usuario_id):
    objetivo = get_object_or_404(Usuario, pk=usuario_id, is_superuser=False)
    form = UsuarioClaveForm(request.POST or None, usuario_objetivo=objetivo)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            objetivo.set_password(form.cleaned_data["password1"])
            objetivo.save(update_fields=["password"])
            _auditar(request, objetivo, CHANGE, "Contraseña restablecida por administrador.")
        if objetivo.pk == request.user.pk:
            update_session_auth_hash(request, objetivo)
        messages.success(request, f"Contraseña de «{objetivo.username}» actualizada.")
        return redirect("admin_usuarios:listado")
    return render(request, "operaciones/usuarios_admin_formulario.html", {
        "form": form, "modo": "clave", "titulo": "Cambiar contraseña",
        "descripcion": f"Establece una contraseña nueva para {objetivo.username}.",
        "objetivo": objetivo,
    })
