"""Servicios de pedidos, cuentas abiertas y comandas de Parque Safari POS.

Este archivo reemplaza el contenido de operaciones/servicios.py.
La cuenta de una mesa permanece abierta hasta registrar un cobro real.
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    Comanda,
    ComandaDetalle,
    DetallePedido,
    Mesa,
    Pedido,
    Producto,
    RegistroEntrega,
)


ROLES_PEDIDOS = {"ADMINISTRADOR", "CAJERO", "MESERO"}
ROLES_MESAS = {"ADMINISTRADOR", "MESERO"}
ESTADOS_CUENTA_ACTIVA = (Pedido.Estado.ABIERTO, Pedido.Estado.CONFIRMADO)


def _validar_usuario(usuario, roles):
    if not usuario or not usuario.pk or not usuario.is_active:
        raise ValidationError("Usuario no válido o inactivo.")

    rol = getattr(usuario, "rol", None)
    if not rol or rol.nombre not in roles:
        raise ValidationError("No tienes permisos para esta operación.")


def _validar_texto(valor, nombre, longitud=1000):
    if not isinstance(valor, str) or len(valor) > longitud:
        raise ValidationError(f"{nombre} no es válido o es demasiado largo.")
    return valor.strip()


def _validar_items(items):
    if not isinstance(items, list) or not items or len(items) > 100:
        raise ValidationError("Debes indicar entre 1 y 100 líneas de productos.")

    validados = []
    for item in items:
        if not isinstance(item, dict):
            raise ValidationError("El detalle de producto es inválido.")

        producto_id = item.get("producto_id")
        cantidad = item.get("cantidad")
        if type(producto_id) is not int or producto_id <= 0:
            raise ValidationError("Identificador de producto inválido.")
        if type(cantidad) is not int or not 1 <= cantidad <= 99:
            raise ValidationError("La cantidad debe estar entre 1 y 99.")

        instrucciones = _validar_texto(
            item.get("instrucciones", ""), "Instrucciones", 500
        )
        validados.append({
            "producto_id": producto_id,
            "cantidad": cantidad,
            "instrucciones": instrucciones,
        })
    return validados


def _obtener_mesa_bloqueada(codigo):
    if not isinstance(codigo, str) or not codigo.strip():
        raise ValidationError("Debes indicar una mesa.")

    try:
        return Mesa.objects.select_for_update().get(
            codigo=codigo.strip().upper(), habilitada=True
        )
    except Mesa.DoesNotExist as exc:
        raise ValidationError("La mesa no existe o está deshabilitada.") from exc


def _cuenta_activa(mesa):
    # Se bloquea primero la fila de Mesa, para serializar las operaciones
    # concurrentes sobre la misma mesa.
    cuentas = list(
        Pedido.objects.filter(
            mesa=mesa,
            tipo=Pedido.Tipo.MESA,
            estado__in=ESTADOS_CUENTA_ACTIVA,
        ).order_by("pk")[:2]
    )
    if len(cuentas) > 1:
        raise ValidationError(
            f"La mesa {mesa.codigo} tiene más de una cuenta activa. "
            "Debe revisarla Administración antes de continuar."
        )
    return cuentas[0] if cuentas else None


def _marcar_mesa_ocupada(mesa):
    campos = []
    if not mesa.ocupada:
        mesa.ocupada = True
        campos.append("ocupada")
    if mesa.ocupada_desde is None:
        mesa.ocupada_desde = timezone.now()
        campos.append("ocupada_desde")
    if campos:
        mesa.save(update_fields=campos)


def _vincular_comandas_anteriores(pedido):
    """Asocia líneas a comandas antiguas, si hay una sola por destino.

    En comandas antiguas sin líneas la asociación es inequívoca únicamente
    si hay una comanda por destino para ese pedido. Si existen varias,
    no inventamos a qué ronda pertenecían los artículos.
    """
    vinculadas = 0
    for destino in (Comanda.Destino.COCINA, Comanda.Destino.BARRA):
        comandas = list(pedido.comandas.filter(destino=destino).order_by("pk"))
        if len(comandas) != 1 or comandas[0].lineas.exists():
            continue

        detalles = list(
            pedido.detalles.filter(producto__destino=destino)
            .select_related("producto")
        )
        lineas = [
            ComandaDetalle(
                comanda=comandas[0], detalle=detalle, cantidad=detalle.cantidad
            )
            for detalle in detalles
        ]
        ComandaDetalle.objects.bulk_create(lineas)
        vinculadas += len(lineas)
    return vinculadas


def _agregar_ronda(pedido, items):
    """Agrega nuevos detalles al mismo pedido y crea comandas solo para ellos."""
    items = _validar_items(items)
    ids = [item["producto_id"] for item in items]
    productos = Producto.objects.filter(
        pk__in=ids, activo=True, punto_venta__activo=True
    ).select_related("punto_venta")
    productos_por_id = {producto.pk: producto for producto in productos}

    if any(producto_id not in productos_por_id for producto_id in ids):
        raise ValidationError("Hay productos no disponibles en el catálogo.")

    por_destino = {
        Comanda.Destino.COCINA: [],
        Comanda.Destino.BARRA: [],
    }
    for item in items:
        producto = productos_por_id[item["producto_id"]]
        detalle = DetallePedido.objects.create(
            pedido=pedido,
            producto=producto,
            cantidad=item["cantidad"],
            precio_unitario=producto.precio,
            instrucciones=item["instrucciones"],
        )
        if producto.destino in por_destino:
            por_destino[producto.destino].append(detalle)

    for destino, detalles in por_destino.items():
        if not detalles:
            continue
        comanda = Comanda.objects.create(
            pedido=pedido, destino=destino, estado=Comanda.Estado.PENDIENTE
        )
        ComandaDetalle.objects.bulk_create([
            ComandaDetalle(
                comanda=comanda, detalle=detalle, cantidad=detalle.cantidad
            )
            for detalle in detalles
        ])


@transaction.atomic
def ocupar_mesa(usuario, mesa_codigo):
    """Ocupa una mesa y abre su cuenta solo si aún no tiene una activa."""
    _validar_usuario(usuario, ROLES_MESAS)
    mesa = _obtener_mesa_bloqueada(mesa_codigo)
    pedido = _cuenta_activa(mesa)
    if pedido:
        raise ValidationError(f"La mesa {mesa.codigo} ya tiene una cuenta abierta.")
    if mesa.ocupada:
        raise ValidationError(
            "Esta mesa figura ocupada sin una cuenta activa. "
            "Debe revisarse antes de abrir otra cuenta."
        )

    _marcar_mesa_ocupada(mesa)
    return Pedido.objects.create(
        tipo=Pedido.Tipo.MESA,
        mesa=mesa,
        creado_por=usuario,
        estado=Pedido.Estado.ABIERTO,
    )


@transaction.atomic
def crear_pedido(usuario, tipo, items, mesa_codigo=None, observaciones=""):
    """API compatible con el Cajero: la venta rápida crea un pedido nuevo,
    pero la venta en mesa reutiliza la cuenta activa de esa mesa.
    """
    _validar_usuario(usuario, ROLES_PEDIDOS)
    if tipo not in Pedido.Tipo.values:
        raise ValidationError("Tipo de pedido no válido.")
    observaciones = _validar_texto(observaciones, "Observaciones")
    items = _validar_items(items)

    if tipo == Pedido.Tipo.RAPIDA:
        if mesa_codigo:
            raise ValidationError("Una venta rápida no puede tener mesa.")
        pedido = Pedido.objects.create(
            tipo=Pedido.Tipo.RAPIDA,
            creado_por=usuario,
            estado=Pedido.Estado.CONFIRMADO,
            observaciones=observaciones,
        )
        _agregar_ronda(pedido, items)
        return pedido

    mesa = _obtener_mesa_bloqueada(mesa_codigo)
    pedido = _cuenta_activa(mesa)
    if pedido is None:
        if mesa.ocupada:
            raise ValidationError(
                "La mesa figura ocupada sin una cuenta activa. "
                "Debe revisarse antes de continuar."
            )
        _marcar_mesa_ocupada(mesa)
        pedido = Pedido.objects.create(
            tipo=Pedido.Tipo.MESA,
            mesa=mesa,
            creado_por=usuario,
            estado=Pedido.Estado.ABIERTO,
            observaciones=observaciones,
        )
    else:
        # Compatibilidad con pedidos de mesa creados antes de ComandaDetalle.
        _vincular_comandas_anteriores(pedido)
        _marcar_mesa_ocupada(mesa)
        if observaciones:
            # Observaciones generales de cuenta (no específicas de cada producto).
            pedido.observaciones = (
                f"{pedido.observaciones}\n{observaciones}".strip()
            )
            pedido.save(update_fields=["observaciones"])

    _agregar_ronda(pedido, items)
    return pedido


@transaction.atomic
def agregar_productos_pedido(usuario, pedido_id, items, observaciones=""):
    """Agrega una ronda a un pedido de mesa existente, sin crear otra cuenta."""
    _validar_usuario(usuario, ROLES_PEDIDOS)
    if type(pedido_id) is not int or pedido_id <= 0:
        raise ValidationError("Pedido inválido.")
    try:
        pedido_actual = Pedido.objects.only("mesa_id", "tipo").get(pk=pedido_id)
    except Pedido.DoesNotExist as exc:
        raise ValidationError("El pedido no existe.") from exc
    if pedido_actual.tipo != Pedido.Tipo.MESA or not pedido_actual.mesa_id:
        raise ValidationError("Solo se pueden ampliar cuentas de mesa.")

    mesa = Mesa.objects.select_for_update().get(pk=pedido_actual.mesa_id)
    pedido = Pedido.objects.select_for_update().get(pk=pedido_id)
    if pedido.mesa_id != mesa.pk or pedido.estado not in ESTADOS_CUENTA_ACTIVA:
        raise ValidationError("La cuenta ya está cerrada o cambió de mesa.")

    return crear_pedido(
        usuario=usuario,
        tipo=Pedido.Tipo.MESA,
        items=items,
        mesa_codigo=mesa.codigo,
        observaciones=observaciones,
    )


@transaction.atomic
def registrar_entrega(usuario, detalle_id, cantidad=1):
    """Registra una entrega y aumenta el contador de forma atómica."""
    _validar_usuario(usuario, ROLES_MESAS)
    if type(detalle_id) is not int or detalle_id <= 0:
        raise ValidationError("Detalle inválido.")
    if type(cantidad) is not int or cantidad <= 0:
        raise ValidationError("Cantidad de entrega inválida.")

    try:
        detalle = (
            DetallePedido.objects.select_for_update()
            .select_related("pedido", "producto")
            .get(pk=detalle_id)
        )
    except DetallePedido.DoesNotExist as exc:
        raise ValidationError("El detalle no existe.") from exc

    if detalle.pedido.estado not in ESTADOS_CUENTA_ACTIVA:
        raise ValidationError("No se puede entregar un producto de una cuenta cerrada.")
    if detalle.cantidad_entregada + cantidad > detalle.cantidad:
        raise ValidationError("La entrega supera la cantidad solicitada.")

    detalle.cantidad_entregada += cantidad
    detalle.save(update_fields=["cantidad_entregada"])
    return RegistroEntrega.objects.create(
        detalle=detalle, cantidad=cantidad, entregado_por=usuario
    )


@transaction.atomic
def trasladar_cuenta_mesa(usuario, origen_codigo, destino_codigo):
    """Mueve la cuenta completa entre mesas sin duplicar pedidos."""
    _validar_usuario(usuario, ROLES_MESAS)
    if not all(isinstance(x, str) and x.strip() for x in (origen_codigo, destino_codigo)):
        raise ValidationError("Debes indicar ambas mesas.")
    origen_codigo = origen_codigo.strip().upper()
    destino_codigo = destino_codigo.strip().upper()
    if origen_codigo == destino_codigo:
        raise ValidationError("Las mesas de origen y destino deben ser distintas.")

    # Orden fijo para evitar interbloqueos entre traslados simultáneos.
    mesas = list(
        Mesa.objects.select_for_update()
        .filter(codigo__in=[origen_codigo, destino_codigo])
        .order_by("pk")
    )
    por_codigo = {mesa.codigo: mesa for mesa in mesas}
    if len(por_codigo) != 2:
        raise ValidationError("Una de las mesas no existe.")
    origen = por_codigo[origen_codigo]
    destino = por_codigo[destino_codigo]
    if not destino.habilitada or destino.ocupada:
        raise ValidationError("La mesa de destino no está libre y habilitada.")
    pedido = _cuenta_activa(origen)
    if pedido is None:
        raise ValidationError("La mesa de origen no tiene una cuenta activa.")
    if _cuenta_activa(destino):
        raise ValidationError("La mesa de destino ya tiene una cuenta abierta.")

    pedido.mesa = destino
    pedido.save(update_fields=["mesa"])
    destino.ocupada = True
    destino.ocupada_desde = origen.ocupada_desde or timezone.now()
    destino.save(update_fields=["ocupada", "ocupada_desde"])
    origen.ocupada = False
    origen.ocupada_desde = None
    origen.save(update_fields=["ocupada", "ocupada_desde"])
    return pedido


@transaction.atomic
def vincular_comandas_historicas():
    """Uso único tras desplegar: vincula comandas antiguas inequívocas."""
    vinculadas = 0
    for pedido_id in Pedido.objects.filter(
        comandas__isnull=False
    ).values_list("pk", flat=True).distinct():
        pedido = Pedido.objects.get(pk=pedido_id)
        vinculadas += _vincular_comandas_anteriores(pedido)
    return vinculadas
