
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden


def rol_requerido(*roles_permitidos):

    def decorador(vista):

        @wraps(vista)
        @login_required(login_url="usuarios:login")
        def verificar_permiso(request, *args, **kwargs):

            usuario = request.user

            # El superusuario accede al panel administrativo.
            if usuario.is_superuser:
                if "ADMINISTRADOR" in roles_permitidos:
                    return vista(request, *args, **kwargs)

                return HttpResponseForbidden(
                    "No tienes permiso para acceder a este módulo."
                )

            # Comprobar que el usuario tenga un rol asignado.
            if not usuario.rol_id:
                return HttpResponseForbidden(
                    "Tu cuenta no tiene un rol asignado."
                )

            # Verificar el rol del usuario.
            if usuario.rol.nombre not in roles_permitidos:
                return HttpResponseForbidden(
                    "No tienes permiso para acceder a este módulo."
                )

            return vista(request, *args, **kwargs)

        return verificar_permiso

    return decorador
