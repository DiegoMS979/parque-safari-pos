"""Formularios seguros para administrar cuentas del POS sin usar Django Admin."""

from django import forms
from django.contrib.auth import get_user_model, password_validation

from usuarios.models import Rol

Usuario = get_user_model()
ROLES_POS = ("ADMINISTRADOR", "CAJERO", "MESERO", "COCINA", "BARRA",)


class UsuarioBaseForm(forms.ModelForm):
    email = forms.EmailField(required=True, label="Correo electrónico")
    rol = forms.ModelChoiceField(
        queryset=Rol.objects.filter(nombre__in=ROLES_POS).order_by("nombre"),
        empty_label="Selecciona un rol",
        required=True,
        label="Rol en el sistema",
    )
    is_active = forms.BooleanField(
        required=False, initial=True, label="Cuenta activa"
    )

    class Meta:
        model = Usuario
        fields = ("username", "first_name", "last_name", "email", "rol", "is_active")
        labels = {
            "username": "Nombre de usuario",
            "first_name": "Nombres",
            "last_name": "Apellidos",
        }

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if Usuario.objects.filter(username__iexact=username).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Este nombre de usuario ya está registrado.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip()
        if Usuario.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Este correo electrónico ya está registrado.")
        return email


class UsuarioCrearForm(UsuarioBaseForm):
    password1 = forms.CharField(
        label="Contraseña inicial",
        widget=forms.PasswordInput(render_value=False),
        help_text="Se aplicarán las reglas de seguridad de contraseñas configuradas en Django.",
    )
    password2 = forms.CharField(
        label="Confirmar contraseña",
        widget=forms.PasswordInput(render_value=False),
    )

    def clean(self):
        datos = super().clean()
        clave1, clave2 = datos.get("password1"), datos.get("password2")
        if clave1 and clave2:
            if clave1 != clave2:
                self.add_error("password2", "Las contraseñas no coinciden.")
            else:
                candidato = Usuario(
                    username=datos.get("username", ""),
                    email=datos.get("email", ""),
                    first_name=datos.get("first_name", ""),
                    last_name=datos.get("last_name", ""),
                )
                try:
                    password_validation.validate_password(clave1, user=candidato)
                except forms.ValidationError as error:
                    self.add_error("password1", error)
        return datos

    def save(self, commit=True):
        usuario = super().save(commit=False)
        usuario.set_password(self.cleaned_data["password1"])
        # Los roles de POS no otorgan acceso automático al Django Admin técnico.
        usuario.is_staff = False
        usuario.is_superuser = False
        if commit:
            usuario.save()
        return usuario


class UsuarioEditarForm(UsuarioBaseForm):
    def __init__(self, *args, operador=None, **kwargs):
        self.operador = operador
        super().__init__(*args, **kwargs)

    def clean(self):
        datos = super().clean()
        if self.operador and self.instance.pk == self.operador.pk:
            if not datos.get("is_active", False):
                self.add_error("is_active", "No puedes desactivar tu propia cuenta.")
            rol = datos.get("rol")
            if rol and rol.nombre != "ADMINISTRADOR":
                self.add_error("rol", "No puedes quitarte tu propio rol Administrador.")
        return datos


class UsuarioClaveForm(forms.Form):
    password1 = forms.CharField(
        label="Nueva contraseña", widget=forms.PasswordInput(render_value=False)
    )
    password2 = forms.CharField(
        label="Repetir nueva contraseña", widget=forms.PasswordInput(render_value=False)
    )

    def __init__(self, *args, usuario_objetivo=None, **kwargs):
        self.usuario_objetivo = usuario_objetivo
        super().__init__(*args, **kwargs)

    def clean(self):
        datos = super().clean()
        clave1, clave2 = datos.get("password1"), datos.get("password2")
        if clave1 and clave2:
            if clave1 != clave2:
                self.add_error("password2", "Las contraseñas no coinciden.")
            else:
                try:
                    password_validation.validate_password(clave1, user=self.usuario_objetivo)
                except forms.ValidationError as error:
                    self.add_error("password1", error)
        return datos
