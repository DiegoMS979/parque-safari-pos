
from django.conf import settings
from django.db import models


class PuntoVenta(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return self.nombre


class Producto(models.Model):

    class Destino(models.TextChoices):
        COCINA = "COCINA", "Cocina"
        BARRA = "BARRA", "Barra"
        VENTA = "VENTA", "Entrega directa"

    punto_venta = models.ForeignKey(
        PuntoVenta,
        on_delete=models.PROTECT,
        related_name="productos"
    )
    nombre = models.CharField(max_length=150)
    precio = models.PositiveIntegerField()
    destino = models.CharField(
        max_length=10,
        choices=Destino.choices,
        default=Destino.COCINA
    )
    activo = models.BooleanField(default=True)

    def __str__(self):
        return self.nombre


class Mesa(models.Model):
    codigo = models.CharField(max_length=5, unique=True)
    habilitada = models.BooleanField(default=True)
    ocupada = models.BooleanField(default=False)
    ocupada_desde = models.DateTimeField(
        null=True,
        blank=True
    )

    def __str__(self):
        return f"Mesa {self.codigo}"


class Pedido(models.Model):

    class Tipo(models.TextChoices):
        RAPIDA = "RAPIDA", "Venta rápida"
        MESA = "MESA", "Venta en mesa"

    class Estado(models.TextChoices):
        ABIERTO = "ABIERTO", "Abierto"
        CONFIRMADO = "CONFIRMADO", "Confirmado"
        CERRADO = "CERRADO", "Cerrado"
        ANULADO = "ANULADO", "Anulado"

    tipo = models.CharField(
        max_length=10,
        choices=Tipo.choices
    )
    mesa = models.ForeignKey(
        Mesa,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="pedidos"
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="pedidos_creados"
    )
    estado = models.CharField(
        max_length=15,
        choices=Estado.choices,
        default=Estado.ABIERTO
    )
    observaciones = models.TextField(blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Pedido #{self.pk}"


class DetallePedido(models.Model):
    pedido = models.ForeignKey(
        Pedido,
        on_delete=models.CASCADE,
        related_name="detalles"
    )
    producto = models.ForeignKey(
        Producto,
        on_delete=models.PROTECT
    )
    cantidad = models.PositiveIntegerField(default=1)
    precio_unitario = models.PositiveIntegerField()
    cantidad_entregada = models.PositiveIntegerField(default=0)
    instrucciones = models.TextField(blank=True)

    def __str__(self):
        return f"{self.cantidad} x {self.producto.nombre}"


class Comanda(models.Model):

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente"
        PREPARANDO = "PREPARANDO", "En preparación"
        LISTA = "LISTA", "Finalizada"

    class Destino(models.TextChoices):
        COCINA = "COCINA", "Cocina"
        BARRA = "BARRA", "Barra"

    pedido = models.ForeignKey(
        Pedido,
        on_delete=models.PROTECT,
        related_name="comandas"
    )
    destino = models.CharField(
        max_length=10,
        choices=Destino.choices
    )
    estado = models.CharField(
        max_length=12,
        choices=Estado.choices,
        default=Estado.PENDIENTE
    )
    creada_en = models.DateTimeField(auto_now_add=True)
    finalizada_en = models.DateTimeField(
        null=True,
        blank=True
    )
    finalizada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="comandas_finalizadas"
    )

    class Meta:
        ordering = ["creada_en", "id"]

    def __str__(self):
        return f"Comanda #{self.pk} - {self.get_destino_display()}"

    
class RegistroEntrega(models.Model):
    detalle = models.ForeignKey(
        DetallePedido,
        on_delete=models.PROTECT,
        related_name="registros_entrega"
    )

    cantidad = models.PositiveIntegerField(default=1)

    entregado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="entregas_realizadas"
    )

    entregado_en = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return (
            f"Entrega #{self.pk} - "
            f"{self.detalle.producto.nombre}"
        )

    class Meta:
        ordering = ["-entregado_en", "-id"]


class ComandaDetalle(models.Model):

    comanda = models.ForeignKey(
        Comanda,
        on_delete=models.CASCADE,
        related_name="lineas"
    )

    detalle = models.ForeignKey(
        DetallePedido,
        on_delete=models.PROTECT,
        related_name="lineas_comanda"
    )

    cantidad = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["comanda", "detalle"],
                name="uq_comanda_detalle"
            )
        ]

    def __str__(self):
        return (
            f"Comanda #{self.comanda_id} - "
            f"{self.cantidad} x {self.detalle.producto.nombre}"
        )

# AÑADIR AL FINAL DE operaciones/models.py, sin borrar los modelos existentes.
# Los imports 'settings' y 'models' ya existen en tu archivo actual.

class TurnoCaja(models.Model):
    """Caja individual del cajero durante su turno de trabajo."""

    class Estado(models.TextChoices):
        ABIERTA = "ABIERTA", "Abierta"
        CERRADA = "CERRADA", "Cerrada"

    FONDOS_PERMITIDOS = (
        (30000, "$30.000"),
        (40000, "$40.000"),
        (50000, "$50.000"),
    )

    cajero = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="turnos_caja",
    )
    fondo_inicial = models.PositiveIntegerField(choices=FONDOS_PERMITIDOS)
    fecha_operativa = models.DateField()
    abierta_en = models.DateTimeField(auto_now_add=True)
    cerrada_en = models.DateTimeField(null=True, blank=True)
    efectivo_contado = models.PositiveIntegerField(null=True, blank=True)
    estado = models.CharField(
        max_length=10,
        choices=Estado.choices,
        default=Estado.ABIERTA,
    )

    class Meta:
        ordering = ["-abierta_en", "-id"]
        indexes = [
            models.Index(fields=["cajero", "estado"], name="idx_caja_cajero_estado"),
        ]

    def __str__(self):
        return f"Caja #{self.pk} - {self.cajero.username} - {self.estado}"


class Pago(models.Model):
    """Un cobro completo por pedido, registrado en una caja individual."""

    class Medio(models.TextChoices):
        EFECTIVO = "EFECTIVO", "Efectivo"
        TARJETA = "TARJETA", "Tarjeta"
        TRANSFERENCIA = "TRANSFERENCIA", "Transferencia"

    pedido = models.OneToOneField(
        "operaciones.Pedido",
        on_delete=models.PROTECT,
        related_name="pago"
    )

    turno = models.ForeignKey(
        "operaciones.TurnoCaja",
        on_delete=models.PROTECT,
        related_name="pagos"
    )

    cajero = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="pagos_realizados"
    )


    medio = models.CharField(
        max_length=15,
        choices=Medio.choices
    )

    monto = models.PositiveIntegerField()

    efectivo_recibido = models.PositiveIntegerField(
        null=True,
        blank=True
    )

    vuelto = models.PositiveIntegerField(default=0)

    pagado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pagado_en", "-id"]

    def __str__(self):
        return (
            f"Pago #{self.pk} - "
            f"Pedido #{self.pedido_id} - "
            f"${self.monto}"
        )

    
class MovimientoCaja(models.Model):
    """Retiros y reposiciones de efectivo con trazabilidad."""

    class Tipo(models.TextChoices):
        REPOSICION = "REPOSICION", "Reposición de efectivo"
        RETIRO = "RETIRO", "Retiro de efectivo"

    turno = models.ForeignKey(
        "operaciones.TurnoCaja",
        on_delete=models.PROTECT,
        related_name="movimientos"
    )

    tipo = models.CharField(
        max_length=12,
        choices=Tipo.choices
    )

    monto = models.PositiveIntegerField()

    motivo = models.CharField(max_length=500)

    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="movimientos_caja_realizados"
    )

    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-registrado_en", "-id"]

    def __str__(self):
        return (
            f"{self.get_tipo_display()} de ${self.monto} "
            f"- Caja #{self.turno_id}"
        )



class CierreCaja(models.Model):
    """Arqueo final y valores congelados al cerrar un turno."""

    turno = models.OneToOneField(
        "operaciones.TurnoCaja",
        on_delete=models.PROTECT,
        related_name="cierre",
    )
    cerrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="cierres_caja_realizados",
    )
    ventas_efectivo = models.PositiveIntegerField(default=0)
    ventas_tarjeta = models.PositiveIntegerField(default=0)
    ventas_transferencia = models.PositiveIntegerField(default=0)
    reposiciones = models.PositiveIntegerField(default=0)
    retiros = models.PositiveIntegerField(default=0)
    efectivo_esperado = models.PositiveIntegerField(default=0)
    efectivo_contado = models.PositiveIntegerField()
    diferencia = models.IntegerField()
    fondo_devuelto = models.PositiveIntegerField()
    efectivo_entregado = models.PositiveIntegerField()
    observaciones = models.TextField(blank=True)
    cerrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cerrado_en", "-id"]

    def __str__(self):
        return f"Cierre #{self.pk} - Caja #{self.turno_id}"


class TrabajadorInterno(models.Model):
    """Trabajador del Parque Safari, con o sin usuario del POS."""

    codigo = models.CharField(max_length=20, unique=True)
    nombres = models.CharField(max_length=100)
    apellidos = models.CharField(max_length=100)
    area = models.CharField(max_length=100)
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["apellidos", "nombres"]

    def __str__(self):
        return f"{self.nombres} {self.apellidos} - {self.codigo}"


class LibretaConsumo(models.Model):
    """Una única libreta permanente por trabajador."""

    trabajador = models.OneToOneField(
        TrabajadorInterno,
        on_delete=models.PROTECT,
        related_name="libreta"
    )
    habilitada = models.BooleanField(default=True)
    creada_en = models.DateTimeField(auto_now_add=True)
    observaciones = models.TextField(blank=True)

    def __str__(self):
        return f"Libreta de {self.trabajador.nombres} {self.trabajador.apellidos}"


class ConsumoInterno(models.Model):
    """Compra a crédito registrada en la libreta de un trabajador."""

    class Estado(models.TextChoices):
        REGISTRADO = "REGISTRADO", "Registrado"
        ANULADO = "ANULADO", "Anulado"

    libreta = models.ForeignKey(
        "operaciones.LibretaConsumo",
        on_delete=models.PROTECT,
        related_name="consumos",
    )

    pedido = models.OneToOneField(
        "operaciones.Pedido",
        on_delete=models.PROTECT,
        related_name="consumo_interno",
    )

    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="consumos_internos_registrados",
    )

    total = models.PositiveIntegerField()

    estado = models.CharField(
        max_length=12,
        choices=Estado.choices,
        default=Estado.REGISTRADO,
    )

    observaciones = models.TextField(blank=True)

    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-registrado_en", "-id"]

    def __str__(self):
        return (
            f"Consumo #{self.pk} - "
            f"{self.libreta.trabajador.codigo} - "
            f"${self.total}"
        )
