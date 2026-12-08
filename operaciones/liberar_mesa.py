"""Liberación de mesas sin consumo: modo HTML y JSON, con validación transaccional."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import Comanda, DetallePedido, Mesa, Pago, Pedido

ESTADOS_ACTIVOS = (Pedido.Estado.ABIERTO, Pedido.Estado.CONFIRMADO)


def _puede_liberar(mesa):
    cuentas = list(Pedido.objects.filter(mesa=mesa, estado__in=ESTADOS_ACTIVOS).order_by('pk'))
    if len(cuentas) != 1:
        return None, 'Se requiere exactamente una cuenta activa en la mesa.'
    cuenta = cuentas[0]
    if cuenta.estado != Pedido.Estado.ABIERTO:
        return None, 'La cuenta ya tiene pedidos confirmados.'
    if DetallePedido.objects.filter(pedido=cuenta).exists():
        return None, 'La cuenta contiene productos.'
    if Comanda.objects.filter(pedido=cuenta).exists():
        return None, 'La cuenta contiene comandas.'
    if Pago.objects.filter(pedido=cuenta).exists():
        return None, 'La cuenta registra un pago.'
    return cuenta, ''


@login_required(login_url='/')
@require_http_methods(['GET', 'POST'])
def liberar_mesa_sin_consumo(request):
    rol = getattr(getattr(request.user, 'rol', None), 'nombre', '')
    if not (request.user.is_superuser or rol in {'MESERO', 'ADMINISTRADOR'}):
        return HttpResponseForbidden('No tienes permiso para liberar mesas.')

    # Este mismo endpoint sirve a la antigua pantalla independiente y
    # al nuevo botón de la ficha, que solicita JSON.
    respuesta_json = 'application/json' in request.headers.get('Accept', '')

    def responder(mensaje, exito=False, codigo=400):
        if respuesta_json:
            clave = 'mensaje' if exito else 'error'
            return JsonResponse({'ok': exito, clave: mensaje}, status=200 if exito else codigo)
        if exito:
            messages.success(request, mensaje)
        else:
            messages.error(request, mensaje)
        return redirect('liberar_mesa_sin_consumo')

    if request.method == 'POST':
        codigo = request.POST.get('mesa_codigo', '').strip().upper()
        motivo = request.POST.get('motivo', '').strip()
        pedido_id = request.POST.get('pedido_id', '').strip()

        if not codigo or len(codigo) > 5:
            return responder('Código de mesa inválido.')
        if not motivo or len(motivo) > 250:
            return responder('Debes indicar un motivo de máximo 250 caracteres.')
        if pedido_id and (not pedido_id.isdigit() or int(pedido_id) < 1):
            return responder('Identificador de cuenta inválido.')

        with transaction.atomic():
            mesa = Mesa.objects.select_for_update().filter(codigo=codigo).first()
            if mesa is None:
                return responder('La mesa indicada no existe.', codigo=404)
            if not mesa.ocupada:
                return responder(f'La mesa {codigo} ya está libre.', codigo=409)

            cuentas = list(
                Pedido.objects.select_for_update()
                .filter(mesa=mesa, estado__in=ESTADOS_ACTIVOS)
                .order_by('pk')
            )
            if len(cuentas) != 1:
                return responder('La mesa no tiene exactamente una cuenta activa.', codigo=409)
            cuenta = cuentas[0]
            # Evita anular otra cuenta si la mesa se reutilizó durante la espera.
            if pedido_id and cuenta.pk != int(pedido_id):
                return responder('La cuenta de la mesa cambió. Actualiza la pantalla.', codigo=409)
            valido = (
                cuenta.estado == Pedido.Estado.ABIERTO
                and not DetallePedido.objects.filter(pedido=cuenta).exists()
                and not Comanda.objects.filter(pedido=cuenta).exists()
                and not Pago.objects.filter(pedido=cuenta).exists()
            )
            if not valido:
                return responder('No se puede liberar: la cuenta tiene productos, comandas, pagos o pedidos confirmados.', codigo=409)

            # Auditoría mínima sin nuevas tablas: queda en la cuenta anulada.
            registro = (
                f'[LIBERACIÓN SIN CONSUMO | {timezone.localtime(timezone.now()).isoformat(timespec="seconds")} '
                f'| usuario: {request.user.username}] {motivo}'
            )
            cuenta.observaciones = f'{cuenta.observaciones}\n{registro}'.strip()
            cuenta.estado = Pedido.Estado.ANULADO
            cuenta.save(update_fields=['estado', 'observaciones'])
            mesa.ocupada = False
            mesa.ocupada_desde = None
            mesa.save(update_fields=['ocupada', 'ocupada_desde'])

        return responder(f'Mesa {codigo} liberada. Cuenta #{cuenta.pk} anulada sin consumo.', exito=True)

    mesas_ocupadas = list(Mesa.objects.filter(ocupada=True).order_by('codigo'))
    filas = []
    for mesa in mesas_ocupadas:
        cuenta, causa = _puede_liberar(mesa)
        filas.append({
            'mesa': mesa,
            'cuenta': cuenta,
            'habilitada_liberar': cuenta is not None,
            'razon_bloqueo': causa,
        })
    return render(request, 'operaciones/liberar_sin_consumo.html', {
        'filas': filas, 'mesas_ocupadas': len(mesas_ocupadas),
    })
