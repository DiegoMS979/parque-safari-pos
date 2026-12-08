
from django.db import transaction
from .models import PuntoVenta, Producto, Mesa


def cargar():

    with transaction.atomic():

        # 1. Crear puntos de venta
        puntos = {}

        for nombre in ["Restaurante", "Barra", "Atracciones"]:
            punto, _ = PuntoVenta.objects.get_or_create(
                nombre=nombre,
                defaults={"activo": True}
            )
            puntos[nombre] = punto

        # 2. Productos de demostración
        productos = [
            ("Hamburguesa", 6500, "Restaurante", "COCINA"),
            ("Papas fritas", 3500, "Restaurante", "COCINA"),
            ("Combo Safari", 9900, "Restaurante", "COCINA"),
            ("Bebida", 2000, "Barra", "BARRA"),
            ("Agua mineral", 1800, "Barra", "BARRA"),
            ("Café", 2200, "Barra", "BARRA"),
            ("Tirolesa", 12000, "Atracciones", "VENTA"),
        ]

        for nombre, precio, punto, destino in productos:
            Producto.objects.get_or_create(
                nombre=nombre,
                punto_venta=puntos[punto],
                defaults={
                    "precio": precio,
                    "destino": destino,
                    "activo": True
                }
            )

        # 3. Crear mesas A1 hasta H7
        for zona in "ABCDEFGH":
            for numero in range(1, 8):
                codigo = f"{zona}{numero}"

                Mesa.objects.get_or_create(
                    codigo=codigo,
                    defaults={
                        "habilitada": True,
                        "ocupada": False
                    }
                )

    print("Datos iniciales cargados correctamente.")
    print("Puntos de venta:", PuntoVenta.objects.count())
    print("Productos:", Producto.objects.count())
    print("Mesas:", Mesa.objects.count())
