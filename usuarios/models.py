from django.db import models
from django.contrib.auth.models import AbstractUser


class Rol(models.Model):

    class Tipos(models.TextChoices):
        ADMINISTRADOR = "ADMINISTRADOR", "Administrador"
        CAJERO = "CAJERO", "Cajero"
        MESERO = "MESERO", "Mesero"
        COCINA = "COCINA", "Cocina"

    nombre = models.CharField(
        max_length=20,
        choices=Tipos.choices,
        unique=True
    )

    descripcion = models.CharField(
        max_length=255,
        blank=True
    )

    def __str__(self):
        return self.get_nombre_display()


class Usuario(AbstractUser):

    email = models.EmailField(
        unique=True
    )

    rol = models.ForeignKey(
        Rol,
        on_delete=models.PROTECT,
        related_name="usuarios",
        null=True,
        blank=True
    )

    def __str__(self):
        return self.username
