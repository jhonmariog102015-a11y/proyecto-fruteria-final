"""
Pruebas en un navegador real (Playwright + Microsoft Edge o Google Chrome ya instalados).

Se corren solas con:      venv\\Scripts\\python.exe manage.py test principal --tag navegador
y se excluyen con:        venv\\Scripts\\python.exe manage.py test principal --exclude-tag navegador

No se descarga ningún navegador ("playwright install" no hace falta): se usa el Edge de
Windows y, si no está, Chrome. Si no hay ninguno (o Playwright no está instalado) las
pruebas se omiten con un mensaje, sin romper la suite normal.

Con la variable CAPTURAS_MANUAL=1 también guardan las capturas de docs/img/ que usa el
manual de usuario (docs/manual_usuario.md), siempre con estos datos de prueba.
"""

import os
import re
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.servers.basehttp import WSGIServer
from django.test import tag
from django.test.testcases import LiveServerThread
from django.utils import timezone

from principal.models import Categoria, MovimientoInventario as Mov, Producto, Venta

try:
    from playwright.sync_api import Error as ErrorPlaywright, expect, sync_playwright
except ImportError:  # pragma: no cover - depende de lo instalado en el equipo
    sync_playwright = None

CLAVE = 'ClaveNavegador-2026'
CARPETA_CAPTURAS = Path(__file__).resolve().parents[2] / 'docs' / 'img'
GUARDAR_CAPTURAS = os.environ.get('CAPTURAS_MANUAL') == '1'
ESPERA_MS = 10000


class _ServidorDeUnHilo(WSGIServer):
    """Atiende una petición a la vez: la base SQLite en memoria de las pruebas es una sola
    conexión, y el panel pide varias cosas al mismo tiempo (Bodega, datos en vivo)."""

    def __init__(self, *args, connections_override=None, **kwargs):
        super().__init__(*args, **kwargs)


class _HiloServidor(LiveServerThread):
    server_class = _ServidorDeUnHilo


def _comprimir(ruta, limite=150_000):
    """Las capturas pesadas (fotos de fondo) se guardan con 256 colores para que el repo no crezca."""
    from PIL import Image

    imagen = Image.open(ruta).convert('RGB')
    if ruta.stat().st_size > limite:
        imagen = imagen.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    imagen.save(ruta, optimize=True)


def _abrir_navegador(pw):
    """Edge primero, luego Chrome. Devuelve (navegador, nombre) o (None, motivo)."""
    motivos = []
    for canal in ('msedge', 'chrome'):
        try:
            return pw.chromium.launch(channel=canal, headless=True), canal
        except ErrorPlaywright as error:
            motivos.append(f'{canal}: {str(error).splitlines()[0]}')
    return None, '; '.join(motivos)


@tag('navegador')
class NavegadorTests(StaticLiveServerTestCase):
    """Flujos completos del panel como los usa el personal de la tienda."""

    server_thread_class = _HiloServidor

    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            raise unittest.SkipTest('Playwright no está instalado (pip install -r requirements-dev.txt).')
        # Playwright síncrono corre un bucle de eventos: Django lo ve como contexto asíncrono.
        os.environ['DJANGO_ALLOW_ASYNC_UNSAFE'] = 'true'
        cls._pw = sync_playwright().start()
        cls.navegador, cls.canal = _abrir_navegador(cls._pw)
        if cls.navegador is None:
            cls._pw.stop()
            raise unittest.SkipTest(f'No se encontró Microsoft Edge ni Google Chrome para las pruebas de navegador ({cls.canal}).')
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.navegador.close()
        cls._pw.stop()

    def setUp(self):
        User = get_user_model()
        self.usuario = User.objects.create_user(
            'cajera_prueba', 'cajera@example.invalid', CLAVE, is_staff=True, first_name='Lucía', last_name='Prueba',
        )
        frutas = Categoria.objects.create(nombre='Frutas')
        granos = Categoria.objects.create(nombre='Granos')
        self.mango = Producto.objects.create(
            nombre='Mango Tommy', codigo='M01', categoria=frutas, costo_compra=Decimal('2000'),
            precio_venta_unitario=Decimal('3500'), stock_actual=Decimal('20'), stock_minimo=Decimal('5'),
            unidad_medida='kg', estado='Disponible', vida_util_dias=5,
        )
        self.arroz = Producto.objects.create(
            nombre='Arroz Blanco 500 g', codigo='7701234567890', categoria=granos, costo_compra=Decimal('2100'),
            precio_venta_unitario=Decimal('3200'), stock_actual=Decimal('30'), unidad_medida='und', estado='Disponible',
        )
        self.lulo = Producto.objects.create(
            nombre='Lulo', codigo='L07', categoria=frutas, costo_compra=Decimal('3000'),
            precio_venta_unitario=Decimal('5200'), stock_actual=Decimal('3'), stock_minimo=Decimal('4'),
            unidad_medida='kg', estado='Disponible', vida_util_dias=4,
        )
        self.errores = []
        self.contexto = None

    def tearDown(self):
        if self.contexto:
            self.contexto.close()

    # ------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------
    def abrir(self, ancho=1366, alto=900):
        """Contexto nuevo; lo que no es del servidor de pruebas (fuentes, CDN) no se descarga."""
        self.contexto = self.navegador.new_context(viewport={'width': ancho, 'height': alto}, locale='es-CO',
                                                  accept_downloads=True)
        origen = self.live_server_url
        self.contexto.route(re.compile(r'^https?://'), lambda ruta: ruta.continue_() if ruta.request.url.startswith(origen) else ruta.abort())
        pagina = self.contexto.new_page()
        pagina.set_default_timeout(ESPERA_MS)

        def al_mensaje(msg):
            url = (msg.location or {}).get('url', '')
            if msg.type == 'error' and url.startswith(origen) and 'Failed to load resource' not in msg.text:
                self.errores.append(msg.text)

        pagina.on('console', al_mensaje)
        pagina.on('pageerror', lambda error: self.errores.append(f'Error de JavaScript: {error}'))
        pagina.on('response', lambda r: self.errores.append(f'Error {r.status} del servidor en {r.url}') if r.status >= 500 else None)
        return pagina

    def entrar(self, pagina, destino='/dashboard/'):
        pagina.goto(self.live_server_url + '/accounts/login/')
        pagina.fill('#id_username', 'cajera_prueba')
        pagina.fill('#id_password', CLAVE)
        pagina.click('button[type="submit"]')
        pagina.wait_for_url(re.compile(r'/dashboard/'))
        if destino != '/dashboard/':
            pagina.goto(self.live_server_url + destino)
        pagina.wait_for_load_state('domcontentloaded')
        return pagina

    def captura(self, pagina, nombre, **opciones):
        if GUARDAR_CAPTURAS:
            CARPETA_CAPTURAS.mkdir(parents=True, exist_ok=True)
            ruta = CARPETA_CAPTURAS / f'{nombre}.png'
            pagina.screenshot(path=str(ruta), **opciones)
            _comprimir(ruta)

    def sin_desborde(self, pagina, donde):
        anchos = pagina.evaluate('[document.documentElement.scrollWidth, window.innerWidth]')
        self.assertLessEqual(anchos[0], anchos[1] + 1, f'{donde}: la página se desborda a lo ancho ({anchos[0]} > {anchos[1]} px).')

    # ------------------------------------------------------------------
    # Flujos
    # ------------------------------------------------------------------
    def test_login_y_panel_sin_errores(self):
        pagina = self.abrir()
        pagina.goto(self.live_server_url + '/accounts/login/')
        expect(pagina.locator('#id_username')).to_be_visible()
        self.captura(pagina, 'login')
        self.entrar(pagina)
        expect(pagina.locator('#pnTitulo')).to_have_text('Resumen')
        expect(pagina.locator('.pn-user-info strong')).to_contain_text('Lucía')
        # La tarjeta de stock bajo avisa del lulo (3 kg con mínimo de 4).
        expect(pagina.locator('[data-valor="bajo_stock"]')).to_have_text('1')
        for seccion in ('caja', 'inventario', 'bodega', 'ventas', 'proveedores'):
            pagina.click(f'.pn-nav-item[data-section="{seccion}"]')
            expect(pagina.locator(f'#seccion-{seccion}')).to_be_visible()
        pagina.click('.pn-nav-item[data-section="resumen"]')
        pagina.wait_for_timeout(300)
        self.captura(pagina, 'panel_resumen')
        self.assertEqual(self.errores, [])

    def test_caja_cobra_con_busqueda_lector_y_cambio(self):
        pagina = self.entrar(self.abrir(), '/dashboard/#caja')
        buscar = pagina.locator('#cjBuscar')
        expect(buscar).to_be_focused()

        # Por nombre: las sugerencias aparecen y Enter agrega; el mango es por kg y pide el peso.
        buscar.type('mang')
        expect(pagina.locator('#cjSugerencias')).to_contain_text('Mango Tommy')
        buscar.press('Enter')
        cantidad = pagina.locator('.cj-linea [data-cantidad]').first
        expect(cantidad).to_be_focused()
        cantidad.fill('2')
        cantidad.press('Enter')
        expect(buscar).to_be_focused()

        # Lector de código de barras: escribe el código muy rápido y pulsa Enter.
        buscar.type('7701234567890', delay=5)
        buscar.press('Enter')
        expect(pagina.locator('.cj-linea')).to_have_count(2)
        # Un código que no existe se avisa y no se reemplaza por otro producto.
        buscar.type('7709999999999', delay=5)
        buscar.press('Enter')
        expect(pagina.locator('#cjErrorBusqueda')).to_contain_text('No hay ningún producto con el código')
        buscar.press('Escape')

        expect(pagina.locator('#cjTotal')).to_have_text('$10.200')   # 2 × 3.500 + 3.200
        pagina.click('[data-billete="20000"]')
        expect(pagina.locator('#cjCambio')).to_have_text('$9.800')
        self.captura(pagina, 'caja_venta')
        pagina.click('#cjCobrar')
        expect(pagina.locator('#cjListo')).to_be_visible()
        expect(pagina.locator('#cjListoCambio')).to_contain_text('$9.800')
        expect(pagina.locator('#cjRecibo')).to_have_attribute('href', re.compile(r'/recibo/\?ancho=80$'))
        self.captura(pagina, 'caja_cobrada')

        venta = Venta.objects.get()
        self.assertEqual((venta.total_neto, venta.medio_pago, venta.efectivo_recibido), (Decimal('10200'), 'Efectivo', Decimal('20000')))
        self.assertTrue(venta.ref_caja)
        self.mango.refresh_from_db()
        self.arroz.refresh_from_db()
        self.assertEqual((self.mango.stock_actual, self.arroz.stock_actual), (Decimal('18'), Decimal('29')))
        self.assertEqual(Mov.objects.filter(venta=venta, tipo=Mov.VENTA).count(), 2)

        # La venta aparece en el historial de Ventas sin recargar la página (datos en vivo).
        pagina.click('.pn-nav-item[data-section="ventas"]')
        expect(pagina.locator('#pnVentasBody')).to_contain_text(f'#{venta.pk}', timeout=15000)
        self.captura(pagina, 'ventas')
        self.assertEqual(self.errores, [])

    def test_caja_sin_conexion_guarda_y_envia_una_sola_vez(self):
        pagina = self.entrar(self.abrir(), '/dashboard/#caja')
        pagina.click(f'.cj-rapido[data-id="{self.arroz.pk}"]')
        pagina.click('input[name="cjMedio"][value="Nequi"] + span')

        # Sin conexión: la petición de cobro no llega al servidor.
        bloqueo = '**/dashboard/op/venta/'
        pagina.route(bloqueo, lambda ruta: ruta.abort('internetdisconnected'))
        pagina.click('#cjCobrar')
        expect(pagina.locator('#cjListoTexto')).to_contain_text('Sin conexión')
        expect(pagina.locator('#cjPendientesTexto')).to_have_text('1 venta por enviar')
        expect(pagina.locator('#pnNavCajaCount')).to_have_text('1')
        self.assertEqual(Venta.objects.count(), 0)
        # El cajero sigue con la siguiente venta: la caja quedó vacía.
        expect(pagina.locator('.cj-linea')).to_have_count(0)
        pagina.click('#cjPendientesBtn')
        self.captura(pagina, 'caja_sin_conexion')

        # Vuelve la conexión: la venta se envía sola y no se repite aunque se reintente.
        pagina.unroute(bloqueo)
        pagina.evaluate("window.dispatchEvent(new Event('online'))")
        expect(pagina.locator('#cjPendientesBtn')).to_be_hidden()
        expect(pagina.locator('#cjAviso')).to_contain_text('Se envió 1 venta guardada')
        cola = pagina.evaluate("localStorage.getItem('alpaso_caja_cola_cajera_prueba')")
        self.assertEqual(cola, '[]')
        pagina.evaluate("window.dispatchEvent(new Event('online'))")
        pagina.wait_for_timeout(500)
        venta = Venta.objects.get()
        self.assertEqual((venta.medio_pago, venta.total_neto), ('Nequi', Decimal('3200')))
        self.arroz.refresh_from_db()
        self.assertEqual(self.arroz.stock_actual, Decimal('29'))

    def test_recibo_de_58_mm(self):
        venta = Venta.objects.create(id_usuario_cajero=self.usuario, subtotal=Decimal('7000'), total_neto=Decimal('7000'),
                                     medio_pago='Efectivo', efectivo_recibido=Decimal('10000'))
        venta.detalles.create(producto=self.mango, cantidad=Decimal('2'), precio_unitario=Decimal('3500'))
        pagina = self.entrar(self.abrir(), f'/dashboard/venta/{venta.pk}/recibo/?ancho=58')
        expect(pagina.locator('.ticket')).to_be_visible()
        expect(pagina.locator('.ticket')).to_contain_text('2 kg x $3.500')
        expect(pagina.locator('.ticket')).to_contain_text('$3.000')   # cambio
        ancho_px = pagina.locator('.ticket').evaluate('el => el.getBoundingClientRect().width')
        self.assertAlmostEqual(ancho_px, 58 * 96 / 25.4, delta=2)
        hoja = pagina.locator('#ticketHoja').text_content()
        self.assertRegex(hoja, r'size: 58mm \d+mm')
        self.captura(pagina, 'recibo_58mm')
        self.assertEqual(self.errores, [])

    def test_bodega_entrada_lote_merma_y_kardex(self):
        pagina = self.entrar(self.abrir(), '/dashboard/#bodega')
        expect(pagina.locator('#seccion-bodega')).to_be_visible()

        # Entrada de mercancía que vence mañana: lote en rojo.
        pagina.click('[data-bd-accion="entrada"]')
        expect(pagina.locator('#modalBodega')).to_have_class(re.compile('open'))
        pagina.select_option('#bdCampoProducto', str(self.mango.pk))
        pagina.fill('#bdCampoCantidad', '6')
        pagina.fill('#bdCampoVence', (timezone.localdate() + timedelta(days=1)).isoformat())
        pagina.click('#bdFormGuardar')
        expect(pagina.locator('#bdAviso')).to_be_visible()
        fila_lote = pagina.locator('#bdTablaLotes tbody tr', has_text='Mango Tommy')
        expect(fila_lote).to_have_count(1)
        expect(fila_lote).to_contain_text('6')
        self.captura(pagina, 'bodega_vencimientos')

        # Merma de ese producto (sale del lote que vence primero).
        pagina.click('[data-bd-accion="merma"]')
        pagina.select_option('#bdCampoProducto', str(self.mango.pk))
        pagina.fill('#bdCampoCantidad', '1.5')
        pagina.select_option('#bdCampoMotivo', 'maduro')
        pagina.click('#bdFormGuardar')
        expect(pagina.locator('#modalBodega')).not_to_have_class(re.compile('open'))
        pagina.click('.pn-tab[data-tab="mermas"]')
        expect(pagina.locator('#bdTablaMermas tbody')).to_contain_text('Mango Tommy')
        self.captura(pagina, 'bodega_mermas')

        pagina.click('.pn-tab[data-tab="kardex"]')
        pagina.select_option('#bdKardexProducto', str(self.mango.pk))
        tabla = pagina.locator('#bdTablaKardex tbody')
        expect(tabla).to_contain_text('Merma')
        expect(tabla).to_contain_text('Entrada')
        self.captura(pagina, 'bodega_kardex')

        self.mango.refresh_from_db()
        self.assertEqual(self.mango.stock_actual, Decimal('24.5'))
        self.assertEqual(Mov.objects.filter(producto=self.mango, tipo=Mov.MERMA).count(), 1)
        self.assertEqual(self.errores, [])

    def test_inventario_editar_dias_en_buen_estado(self):
        pagina = self.entrar(self.abrir(), '/dashboard/#inventario')
        buscar = pagina.locator('#pnBuscarInventario')
        buscar.fill('Lulo')
        buscar.press('Escape')
        buscar.press('Enter')
        fila = pagina.locator('#pnTablaInventario tr.pn-row', has_text='Lulo')
        expect(fila).to_have_count(1)
        self.captura(pagina, 'inventario')
        fila.get_by_role('button', name='Editar').click()
        expect(pagina.locator('#modalEditarProducto')).to_be_visible()
        expect(pagina.locator('#edit_vida_util')).to_have_value('4')
        pagina.fill('#edit_vida_util', '9')
        self.captura(pagina, 'inventario_editar')
        with pagina.expect_navigation():
            pagina.locator('#formEditarProducto button[type="submit"]').click()
        expect(pagina.locator('.pn-message')).to_contain_text('actualizado')
        self.lulo.refresh_from_db()
        self.assertEqual(self.lulo.vida_util_dias, 9)
        self.assertEqual(self.errores, [])

    def test_cierre_del_dia_y_descarga_de_excel(self):
        venta = Venta.objects.create(id_usuario_cajero=self.usuario, subtotal=Decimal('7000'), total_neto=Decimal('7000'),
                                     medio_pago='Nequi')
        venta.detalles.create(producto=self.mango, cantidad=Decimal('2'), precio_unitario=Decimal('3500'))
        pagina = self.entrar(self.abrir(), '/dashboard/op/cierre/')
        expect(pagina.locator('h1')).to_contain_text(str(timezone.localdate().year))
        expect(pagina.locator('.hoja-cifras')).to_contain_text('$7.000')
        self.captura(pagina, 'cierre_dia', full_page=True)
        with pagina.expect_download() as descarga:
            pagina.click('text=Descargar Excel')
        self.assertEqual(descarga.value.suggested_filename, f'cierre_{timezone.localdate().isoformat()}.xlsx')
        self.assertEqual(self.errores, [])

    def test_celular_sin_desborde_horizontal(self):
        pagina = self.entrar(self.abrir(390, 844))
        expect(pagina.locator('#pnTitulo')).to_be_visible()
        self.sin_desborde(pagina, 'Resumen')
        pagina.click('#btnDashboardMenu')
        pagina.click('.pn-nav-item[data-section="caja"]')
        expect(pagina.locator('#seccion-caja')).to_be_visible()
        pagina.click(f'.cj-rapido[data-id="{self.mango.pk}"]')
        pagina.click(f'.cj-rapido[data-id="{self.arroz.pk}"]')
        expect(pagina.locator('.cj-linea')).to_have_count(2)
        self.sin_desborde(pagina, 'Caja')
        self.captura(pagina, 'caja_celular', full_page=True)
        for seccion in ('inventario', 'bodega', 'ventas'):
            pagina.evaluate(f"mostrarSeccion('{seccion}')")
            self.sin_desborde(pagina, seccion.capitalize())
        self.assertEqual(self.errores, [])
