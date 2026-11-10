# ==============================================================================
# COMANDO DE IMPORTACIÓN REAL DESDE EXCEL (principal/management/commands/importar_excel.py)
# ==============================================================================
# Importa de forma controlada y transaccional las hojas 'DATOS' y 'Hoja3' del
# libro maestro precios_(2).xlsm sin inventar datos sintéticos en vistas GET.
# ==============================================================================

import os
from decimal import Decimal, InvalidOperation
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from principal.models import Categoria, Producto, Proveedor


def _a_decimal(valor, por_defecto="0.00"):
    if valor is None:
        return Decimal(str(por_defecto))
    try:
        texto = str(valor).strip().replace(",", ".")
        if texto == "" or texto.lower() in ("none", "nan", "#div/0!", "#value!", "#ref!"):
            return Decimal(str(por_defecto))
        return Decimal(texto)
    except (InvalidOperation, ValueError):
        return Decimal(str(por_defecto))


def _limpiar_telefono_excel(valor):
    if valor is None:
        return ""
    texto = str(valor).strip()
    if texto.lower() in ("", "0", "0.0", "0,0", "none", "nan", "null"):
        return ""
    if texto.endswith(".0"):
        texto = texto[:-2]
    return texto


class Command(BaseCommand):
    help = (
        "Importa el catálogo maestro (Hoja DATOS) y liquidaciones (Hoja3) desde el archivo "
        "Excel precios_(2).xlsm hacia los modelos Proveedor, Categoria y Producto."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--archivo",
            type=str,
            default="",
            help="Ruta al archivo Excel (.xlsm o .xlsx). Si se omite, busca precios (2).xlsm automáticamente.",
        )

    def _resolver_ruta_archivo(self, ruta_arg):
        if ruta_arg:
            p = Path(ruta_arg)
            if p.exists():
                return p
            raise CommandError(f"No se encontró el archivo especificado: {ruta_arg}")

        posibles = [
            Path.cwd() / "precios (2).xlsm",
            Path.cwd() / "precios_(2).xlsm",
            Path.home() / "Downloads" / "precios (2).xlsm",
            Path.home() / "Downloads" / "precios_(2).xlsm",
        ]
        for candidato in posibles:
            if candidato.exists():
                return candidato
        raise CommandError(
            "No se encontró precios (2).xlsm en las rutas predeterminadas. Use --archivo <ruta>."
        )

    def handle(self, *args, **options):
        try:
            import openpyxl
        except ImportError as exc:
            raise CommandError("Se requiere instalar openpyxl para importar desde Excel.") from exc

        ruta_excel = self._resolver_ruta_archivo(options.get("archivo"))
        wb = openpyxl.load_workbook(filename=str(ruta_excel), data_only=True)

        if "DATOS" not in wb.sheetnames:
            raise CommandError("El archivo Excel no contiene la hoja 'DATOS'.")

        ws_datos = wb["DATOS"]

        # Mapear precios y costos desde Hoja3 si existe
        mapa_hoja3 = {}
        if "Hoja3" in wb.sheetnames:
            ws_h3 = wb["Hoja3"]
            for fila in ws_h3.iter_rows(min_row=3, values_only=True):
                if not fila or len(fila) < 11:
                    continue
                cod_h3 = str(fila[1] or "").strip().upper()
                if not cod_h3:
                    continue
                costo_bulto_h3 = _a_decimal(fila[4], "0.00")
                costo_ant_h3 = _a_decimal(fila[5], "0.00")
                precio_calc_j = _a_decimal(fila[9], "0.00")
                precio_final_k = _a_decimal(fila[10], "0.00")
                precio_ant_l = _a_decimal(fila[11] if len(fila) > 11 else 0, "0.00")
                mapa_hoja3[cod_h3] = {
                    "costo_bulto": costo_bulto_h3,
                    "costo_bulto_anterior": costo_ant_h3,
                    "precio_calc_j": precio_calc_j,
                    "precio_final_k": precio_final_k,
                    "precio_ant_l": precio_ant_l,
                }

        tipos_validos = {"P", "H", "G", "E", "O", "OC", "OFS"}
        mapa_categorias = {
            "P": ("Perecederos y Fruver", "Frutas, verduras y perecederos del campo"),
            "H": ("Hortalizas y Hierbas", "Hortalizas frescas y aromáticas"),
            "G": ("Granos y Abarrotes", "Granos, abarrotes y despensa"),
            "E": ("Empaques e Insumos", "Bolsas, vasos e insumos operativos"),
            "O": ("Otros Campesinos", "Lácteos, huevos y productos campesinos"),
            "OC": ("Otros Complementarios", "Productos complementarios del mercado"),
            "OFS": ("Ofertas y Especiales", "Referencias especiales y de temporada"),
        }

        creados = 0
        actualizados = 0
        proveedores_creados = 0

        with transaction.atomic():
            categorias_cache = {}
            for clave_tipo, (nom_cat, desc_cat) in mapa_categorias.items():
                cat_obj, _ = Categoria.objects.get_or_create(
                    nombre=nom_cat,
                    defaults={"descripcion": desc_cat},
                )
                categorias_cache[clave_tipo] = cat_obj

            for fila in ws_datos.iter_rows(min_row=3, values_only=True):
                if not fila or len(fila) < 8:
                    continue
                raw_codigo = fila[1]
                raw_nombre = fila[2]
                if raw_codigo is None or raw_nombre is None:
                    continue

                codigo = str(raw_codigo).strip().upper()
                nombre = str(raw_nombre).strip()
                if not codigo or not nombre or codigo == "CODIGO":
                    continue

                raw_tipo = str(fila[3] or "P").strip().upper()
                tipo_item = raw_tipo if raw_tipo in tipos_validos else "P"

                medida_bulto = _a_decimal(fila[4], "1.00")
                if medida_bulto <= 0:
                    medida_bulto = Decimal("1.00")

                merma_kg = _a_decimal(fila[5], "0.00")
                if merma_kg < 0 or merma_kg >= medida_bulto:
                    merma_kg = Decimal("0.00")

                factor_utilidad = _a_decimal(fila[6], "1.35")
                if factor_utilidad <= Decimal("1.00"):
                    factor_utilidad = Decimal("1.35")

                nombre_prov = str(fila[7] or "CENTRAL DE ABASTOS").strip()
                if not nombre_prov or nombre_prov.lower() in ("none", "0", "0.0"):
                    nombre_prov = "CENTRAL DE ABASTOS"

                tel_prov = _limpiar_telefono_excel(fila[8] if len(fila) > 8 else "")

                prov_obj = Proveedor.objects.filter(razon_social__iexact=nombre_prov).first()
                if not prov_obj:
                    nit_generado = f"NIT-DATOS-{Proveedor.objects.count() + 1001}"
                    prov_obj = Proveedor.objects.create(
                        razon_social=nombre_prov[:150],
                        nit_rut=nit_generado,
                        contacto_nombre=nombre_prov[:100],
                        telefono=tel_prov,
                        calificacion_estrellas=Decimal("4.8"),
                        estado="Activo",
                    )
                    proveedores_creados += 1
                elif tel_prov and not prov_obj.telefono:
                    prov_obj.telefono = tel_prov
                    prov_obj.save(update_fields=["telefono"])

                info_h3 = mapa_hoja3.get(codigo, {})
                costo_bulto = info_h3.get("costo_bulto", Decimal("0.00"))
                costo_ant = info_h3.get("costo_bulto_anterior", Decimal("0.00"))
                precio_final_k = info_h3.get("precio_final_k", Decimal("0.00"))
                precio_ant_l = info_h3.get("precio_ant_l", Decimal("0.00"))

                unidades_utiles = max(Decimal("1.00"), medida_bulto - merma_kg)
                if costo_bulto > 0:
                    costo_unit = round(costo_bulto / unidades_utiles, 2)
                else:
                    costo_unit = Decimal("1000.00")

                modo_redondeo = "cercano"
                if precio_final_k > 0:
                    precio_venta = precio_final_k
                    # Si K difiere del redondeo cercano estándar, preservar el precio K manual o hacia arriba
                    redondeado_cercano = Producto.redondear_hoja3(costo_unit * factor_utilidad, modo="cercano")
                    redondeado_arriba = Producto.redondear_hoja3(costo_unit * factor_utilidad, modo="arriba")
                    if precio_final_k == redondeado_cercano:
                        modo_redondeo = "cercano"
                    elif precio_final_k == redondeado_arriba:
                        modo_redondeo = "arriba"
                    else:
                        modo_redondeo = "manual"
                else:
                    precio_venta = Producto.redondear_hoja3(costo_unit * factor_utilidad, modo="cercano")
                    if precio_venta <= costo_unit:
                        precio_venta = round(costo_unit * factor_utilidad, 2)

                prod_existente = Producto.objects.filter(codigo__iexact=codigo).first()
                if not prod_existente:
                    prod_existente = Producto.objects.filter(nombre__iexact=nombre).first()

                if prod_existente:
                    prod_existente.codigo = codigo
                    prod_existente.nombre = nombre
                    prod_existente.tipo_item = tipo_item
                    prod_existente.categoria = categorias_cache.get(tipo_item, prod_existente.categoria)
                    prod_existente.proveedor = prov_obj
                    prod_existente.medida_bulto = medida_bulto
                    prod_existente.merma_kg = merma_kg
                    prod_existente.factor_utilidad = factor_utilidad
                    if costo_bulto > 0:
                        prod_existente.costo_bulto = costo_bulto
                        prod_existente.costo_compra = costo_unit
                    if costo_ant > 0:
                        prod_existente.costo_bulto_anterior = costo_ant
                    if precio_final_k > 0:
                        prod_existente.precio_venta_unitario = precio_venta
                        prod_existente.modo_redondeo = modo_redondeo
                    if precio_ant_l > 0:
                        prod_existente.precio_venta_anterior = precio_ant_l
                    prod_existente.save()
                    actualizados += 1
                else:
                    Producto.objects.create(
                        codigo=codigo,
                        nombre=nombre,
                        tipo_item=tipo_item,
                        categoria=categorias_cache[tipo_item],
                        proveedor=prov_obj,
                        medida_bulto=medida_bulto,
                        merma_kg=merma_kg,
                        factor_utilidad=factor_utilidad,
                        costo_bulto=costo_bulto,
                        costo_bulto_anterior=costo_ant,
                        costo_compra=costo_unit,
                        precio_venta_unitario=max(precio_venta, costo_unit + Decimal("100.00")),
                        precio_venta_anterior=precio_ant_l,
                        modo_redondeo=modo_redondeo,
                        stock_actual=Decimal("25.000"),
                        stock_minimo=Decimal("5.000"),
                        unidad_medida="kg" if medida_bulto > 1 else "unidad",
                        estado="Disponible",
                    )
                    creados += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Importación Excel completada ({ruta_excel.name}): "
                f"{creados} productos creados, {actualizados} productos actualizados, "
                f"{proveedores_creados} proveedores nuevos."
            )
        )
