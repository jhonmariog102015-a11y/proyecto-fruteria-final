# ==============================================================================
# COMANDO DE IMPORTACIÓN REAL DESDE EXCEL (principal/management/commands/importar_excel.py)
# ==============================================================================
# Importa de forma controlada y transaccional el catálogo maestro del libro
# precios_(2).xlsm SIN inventar datos (ni stock, ni proveedores, ni precios).
#
# Estructura real del libro (verificada celda por celda):
#   DATOS (fila 2 = encabezados, datos desde fila 3):
#       B CODIGO | C CATEGORIA (P/H/G/E/O/OC/OFS) | D PRODUCTO | E MEDIDA | F MERMA
#       G % UTILIDAD | H PROVEEDOR | I CELULAR (viene 0.0 cuando está vacío)
#   PEDIDO - PAGOS - PRECIOS (encabezados fila 4, datos desde fila 5):
#       B FECHA | F CODIGO | P PRECIO COMPRA por bulto (valor digitado, no fórmula)
#   PEDIDO GRANOS (encabezados fila 3, datos desde fila 4):
#       B FECHA | F CODIGO | P Precio Unitario | Q % UTILIDAD (1.22 en casi todas las filas)
#
# NO se importan las columnas calculadas del Excel (PRECIO BASE, $ VENTA, TOTALES): en
# 278 filas de 'PEDIDO - PAGOS - PRECIOS' las fórmulas apuntan a otra fila por haber
# ordenado la tabla (ej. A03: compra $900 pero PRECIO BASE $13.000). Se recalculan aquí
# a partir de los datos digitados (costo, medida, merma y factor de utilidad).
# 'Hoja3' tampoco se importa: no tiene código de producto (solo nombre/presentación).
# ==============================================================================

import datetime
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from principal.models import Categoria, Producto, Proveedor

TIPOS_VALIDOS = {"P", "H", "G", "E", "O", "OC", "OFS"}

CATEGORIAS_POR_TIPO = {
    "P": ("Perecederos y Fruver", "Frutas, verduras y perecederos del campo"),
    "H": ("Hortalizas y Hierbas", "Hortalizas frescas y aromáticas"),
    "G": ("Granos y Abarrotes", "Granos, abarrotes y despensa"),
    "E": ("Empaques e Insumos", "Bolsas, vasos e insumos operativos"),
    "O": ("Otros Campesinos", "Lácteos, huevos y productos campesinos"),
    "OC": ("Otros Complementarios", "Productos complementarios del mercado"),
    "OFS": ("Ofertas y Especiales", "Referencias especiales y de temporada"),
}

UNIDAD_POR_TIPO = {"P": "kg", "H": "kg", "G": "unidad", "E": "unidad", "O": "unidad", "OC": "unidad", "OFS": "unidad"}


def _a_decimal(valor):
    """
    Convierte celdas del Excel a Decimal o None. Maneja los textos sucios reales del libro:
    '  3,000 ' (coma = separador de miles, es $3.000 y no $3) y '3107858686.0'.
    """
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return Decimal(str(valor))
    texto = str(valor).strip().replace("$", "").replace(" ", "")
    if not texto or texto.lower() in ("none", "nan", "null") or texto.startswith("#"):
        return None
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", texto):
        texto = texto.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", texto):
        texto = texto.replace(".", "").replace(",", ".")
    else:
        texto = texto.replace(",", ".")
    try:
        return Decimal(texto)
    except InvalidOperation:
        return None


def _limpiar_telefono(valor):
    """'0.0'/0 -> ''; '3107858686.0' -> '3107858686'."""
    if valor is None:
        return ""
    texto = str(valor).strip()
    if texto.lower() in ("", "0", "0.0", "0,0", "none", "nan", "null"):
        return ""
    if texto.endswith(".0"):
        texto = texto[:-2]
    return texto[:20]


def _slug_nit(nombre):
    base = re.sub(r"[^A-Z0-9]+", "-", nombre.upper()).strip("-")[:22] or "SIN-NOMBRE"
    return f"DATOS-{base}"


class Command(BaseCommand):
    help = (
        "Importa el catálogo maestro (hoja DATOS) y los últimos costos digitados "
        "(PEDIDO - PAGOS - PRECIOS / PEDIDO GRANOS) desde precios_(2).xlsm. Usar --dry-run para simular."
    )

    def add_arguments(self, parser):
        parser.add_argument("--archivo", type=str, default="", help="Ruta del .xlsm/.xlsx. Si se omite se busca 'precios (2).xlsm'.")
        parser.add_argument("--dry-run", action="store_true", help="Simula la importación y muestra el reporte sin guardar nada.")
        parser.add_argument(
            "--actualizar-precios",
            action="store_true",
            help="En productos que YA existen también actualiza costos y precio de venta (por defecto solo datos maestros).",
        )

    def _resolver_ruta_archivo(self, ruta_arg):
        if ruta_arg:
            p = Path(ruta_arg)
            if p.exists():
                return p
            raise CommandError(f"No se encontró el archivo especificado: {ruta_arg}")
        for candidato in (
            Path.cwd() / "precios (2).xlsm",
            Path.cwd() / "precios_(2).xlsm",
            Path.home() / "Downloads" / "precios (2).xlsm",
            Path.home() / "Downloads" / "precios_(2).xlsm",
        ):
            if candidato.exists():
                return candidato
        raise CommandError("No se encontró precios (2).xlsm en las rutas predeterminadas. Use --archivo <ruta>.")

    # ------------------------------------------------------------------ lectura
    def _leer_datos(self, wb):
        if "DATOS" not in wb.sheetnames:
            raise CommandError("El archivo Excel no contiene la hoja 'DATOS'.")
        filas = []
        for fila in wb["DATOS"].iter_rows(min_row=3, max_col=9, values_only=True):
            if not fila or fila[1] is None or fila[3] is None:
                continue
            codigo = str(fila[1]).strip().upper()
            nombre = str(fila[3]).strip()
            if not codigo or not nombre or codigo == "CODIGO":
                continue
            filas.append(
                {
                    "codigo": codigo,
                    "tipo": str(fila[2] or "").strip().upper(),
                    "nombre": nombre[:100],
                    "medida": _a_decimal(fila[4]),
                    "merma": _a_decimal(fila[5]),
                    "factor": _a_decimal(fila[6]),
                    "proveedor": str(fila[7] or "").strip(),
                    "telefono": _limpiar_telefono(fila[8]),
                }
            )
        return filas

    def _costos_pedido(self, wb):
        """Historial de precios de compra por bulto: {codigo: [(fecha, precio), ...]} ordenado por fecha."""
        historial = {}
        nombre = "PEDIDO - PAGOS - PRECIOS"
        if nombre not in wb.sheetnames:
            return historial
        for orden, fila in enumerate(wb[nombre].iter_rows(min_row=5, max_row=2000, max_col=16, values_only=True)):
            if not fila or fila[5] is None:
                continue
            precio = _a_decimal(fila[15])
            if precio is None or precio <= 0:
                continue
            fecha = fila[1] if hasattr(fila[1], "year") else None  # fechas escritas como texto ('9-Feb') se ignoran
            historial.setdefault(str(fila[5]).strip().upper(), []).append((fecha, orden, precio))
        for codigo, lista in historial.items():
            lista.sort(key=lambda x: (x[0] or datetime.datetime.min, x[1]))
        return historial

    def _costos_granos(self, wb):
        """Último precio unitario y factor de utilidad por código de 'PEDIDO GRANOS'."""
        ultimos = {}
        nombre = "PEDIDO GRANOS"
        if nombre not in wb.sheetnames:
            return ultimos
        for fila in wb[nombre].iter_rows(min_row=4, max_row=2000, max_col=17, values_only=True):
            if not fila or fila[5] is None:
                continue
            precio = _a_decimal(fila[15])
            if precio is None or precio <= 0:
                continue
            ultimos[str(fila[5]).strip().upper()] = {"precio": precio, "factor": _a_decimal(fila[16])}
        return ultimos

    # ------------------------------------------------------------------ proceso
    def handle(self, *args, **options):
        try:
            import openpyxl
        except ImportError as exc:
            raise CommandError("Se requiere instalar openpyxl para importar desde Excel.") from exc

        import warnings

        ruta = self._resolver_ruta_archivo(options.get("archivo"))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            wb = openpyxl.load_workbook(filename=str(ruta), data_only=True, read_only=True)

        try:
            filas = self._leer_datos(wb)
            costos_pedido = self._costos_pedido(wb)
            costos_granos = self._costos_granos(wb)
        finally:
            wb.close()  # En Windows el modo read_only deja el archivo bloqueado si no se cierra
        codigos_datos = {f["codigo"] for f in filas}

        actualizar_precios = options["actualizar_precios"]
        dry_run = options["dry_run"]
        r = dict(creados=0, actualizados=0, proveedores=0, sin_proveedor=0, sin_factor=0, sin_precio=0, tipo_inferido=0, conflictos_tel=0)
        huerfanos = sorted((set(costos_pedido) | set(costos_granos)) - codigos_datos)

        with transaction.atomic():
            categorias = {t: Categoria.objects.get_or_create(nombre=n, defaults={"descripcion": d})[0] for t, (n, d) in CATEGORIAS_POR_TIPO.items()}
            proveedores = {}
            telefonos_vistos = {}
            # Los productos que se crearon a mano no tienen código: sin esto, importar otra vez
            # el Excel los duplicaba todos. Se reconocen por el nombre (sin tildes ni mayúsculas).
            sin_codigo, repetidos = {}, set()
            for p in Producto.objects.filter(Q(codigo__isnull=True) | Q(codigo='')).order_by('pk'):
                clave = _nombre_normalizado(p.nombre)
                if clave in sin_codigo:
                    repetidos.add(p.nombre)
                sin_codigo.setdefault(clave, p)

            for f in filas:
                tipo = f["tipo"] if f["tipo"] in TIPOS_VALIDOS else "O"
                if tipo != f["tipo"]:
                    r["tipo_inferido"] += 1

                medida = f["medida"] if f["medida"] and f["medida"] > 0 else Decimal("1.00")
                merma = f["merma"] if f["merma"] and 0 < f["merma"] < medida else Decimal("0.00")

                # ---- Proveedor (solo si DATOS lo trae; nunca se inventa uno genérico)
                prov = None
                if f["proveedor"]:
                    clave = f["proveedor"].lower()
                    prov = proveedores.get(clave)
                    if prov is None:
                        prov = Proveedor.objects.filter(razon_social__iexact=f["proveedor"]).first()
                        if prov is None:
                            nit = _slug_nit(f["proveedor"])
                            n = 2
                            while Proveedor.objects.filter(nit_rut=nit).exists():
                                nit = f"{_slug_nit(f['proveedor'])[:27]}-{n}"
                                n += 1
                            prov = Proveedor.objects.create(
                                razon_social=f["proveedor"][:150], nit_rut=nit, contacto_nombre=f["proveedor"][:100],
                                telefono="", calificacion_estrellas=Decimal("5.0"), estado="Activo",
                            )
                            r["proveedores"] += 1
                        proveedores[clave] = prov
                    if f["telefono"]:
                        previo = telefonos_vistos.get(clave)
                        if previo and previo != f["telefono"]:
                            r["conflictos_tel"] += 1
                        elif not prov.telefono:
                            prov.telefono = f["telefono"]
                            prov.save(update_fields=["telefono"])
                        telefonos_vistos.setdefault(clave, f["telefono"])
                else:
                    r["sin_proveedor"] += 1

                # ---- Factor de utilidad: DATOS > último PEDIDO GRANOS > default del modelo (se reporta)
                granos = costos_granos.get(f["codigo"])
                factor = f["factor"] if f["factor"] and f["factor"] > 1 else None
                if factor is None and granos and granos["factor"] and granos["factor"] > 1:
                    factor = granos["factor"]
                if factor is None:
                    factor = Decimal("1.40")
                    r["sin_factor"] += 1

                # ---- Costos (solo datos digitados): bulto para P/H/O..., unitario para granos
                costo_bulto = costo_ant = costo_unit = Decimal("0.00")
                if tipo == "G" and granos:
                    costo_unit = granos["precio"]
                    costo_bulto = (costo_unit * medida).quantize(Decimal("0.01"))
                elif f["codigo"] in costos_pedido:
                    hist = costos_pedido[f["codigo"]]
                    costo_bulto = hist[-1][2]
                    previos = [h[2] for h in hist[:-1] if h[2] != costo_bulto]
                    costo_ant = previos[-1] if previos else Decimal("0.00")
                    utiles = medida if tipo in ("G", "E") else medida - merma
                    costo_unit = (costo_bulto / max(utiles, Decimal("0.01"))).quantize(Decimal("0.01"))

                precio_venta = Producto.redondear_hoja3(costo_unit * factor, "cercano") if costo_unit > 0 else Decimal("0.00")

                existente = Producto.objects.filter(codigo__iexact=f["codigo"]).first()
                por_nombre = False
                if existente is None:
                    existente = sin_codigo.pop(_nombre_normalizado(f["nombre"]), None)
                    if existente is not None:
                        existente.codigo = f["codigo"]
                        por_nombre = True
                if existente:
                    if not por_nombre:  # reconocido por nombre: se conserva el nombre que ya tenía
                        existente.nombre = ' '.join(str(f["nombre"]).split())
                    existente.tipo_item = tipo
                    existente.categoria = categorias[tipo]
                    existente.medida_bulto = medida
                    existente.merma_kg = merma
                    if f["factor"] or granos:
                        existente.factor_utilidad = factor
                    if prov is not None:
                        existente.proveedor = prov
                    if actualizar_precios and costo_unit > 0 and existente.modo_redondeo != "manual":
                        existente.costo_bulto, existente.costo_bulto_anterior, existente.costo_compra = costo_bulto, costo_ant, costo_unit
                        if existente.precio_venta_unitario != precio_venta:
                            existente.precio_venta_anterior = existente.precio_venta_unitario
                        existente.precio_venta_unitario = precio_venta
                    existente.save()
                    r["actualizados"] += 1
                else:
                    if precio_venta <= 0:
                        r["sin_precio"] += 1
                    Producto.objects.create(
                        codigo=f["codigo"], nombre=f["nombre"], tipo_item=tipo, categoria=categorias[tipo], proveedor=prov,
                        medida_bulto=medida, merma_kg=merma, factor_utilidad=factor,
                        costo_bulto=costo_bulto, costo_bulto_anterior=costo_ant, costo_compra=costo_unit,
                        precio_venta_unitario=precio_venta, unidad_medida=UNIDAD_POR_TIPO[tipo],
                        stock_actual=Decimal("0.000"), stock_minimo=Decimal("0.000"),
                        estado="Agotado" if precio_venta > 0 else "Próximamente",
                    )
                    r["creados"] += 1

            if dry_run:
                transaction.set_rollback(True)

        if repetidos:
            self.stdout.write(self.style.WARNING(
                "Productos sin código con el mismo nombre (solo se actualizó el de menor id; revíselos): "
                + ", ".join(sorted(repetidos))))
        sufijo = " [DRY-RUN: no se guardó nada]" if dry_run else ""
        self.stdout.write(self.style.SUCCESS(
            f"Importación Excel completada ({ruta.name}){sufijo}: {r['creados']} productos creados, "
            f"{r['actualizados']} actualizados, {r['proveedores']} proveedores nuevos."
        ))
        self.stdout.write(
            "Reporte de calidad de datos del Excel:\n"
            f"  - Sin proveedor en DATOS: {r['sin_proveedor']} (quedan sin proveedor, no se inventó uno)\n"
            f"  - Sin % utilidad en DATOS ni en granos: {r['sin_factor']} (se usó 1.40; revisar)\n"
            f"  - Productos nuevos sin costo digitado: {r['sin_precio']} (precio 0, estado 'Próximamente', ocultos en tienda)\n"
            f"  - Categoría vacía o inválida (asignados a [O]): {r['tipo_inferido']}\n"
            f"  - Proveedores con teléfonos distintos entre filas: {r['conflictos_tel']} (se conservó el primero)\n"
            f"  - Códigos en hojas de pedido que no existen en DATOS: {', '.join(huerfanos) if huerfanos else 'ninguno'}\n"
            "  - Stock de productos nuevos: 0 (cargar por 'Recibir → Stock' o inventario físico)"
        )


def _nombre_normalizado(nombre):
    """«Limón  Tahití» y «limon tahiti» son el mismo producto."""
    import unicodedata
    texto = unicodedata.normalize('NFKD', str(nombre or ''))
    texto = ''.join(c for c in texto if not unicodedata.combining(c))
    return ' '.join(texto.lower().split())
