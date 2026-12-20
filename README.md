# 🌿 El Paso Frutería — Sistema de Gestión Comercial y Tienda Virtual

[![Django](https://img.shields.io/badge/Django-6.1.1-092E20?style=for-the-badge&logo=django&logoColor=white)](https://www.djangoproject.com/)
[![Python](https://img.shields.io/badge/Python-3.14-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Bootstrap](https://img.shields.io/badge/Bootstrap-5.2-7952B3?style=for-the-badge&logo=bootstrap&logoColor=white)](https://getbootstrap.com/)
[![SENA](https://img.shields.io/badge/SENA-ADSO_3321349-39A900?style=for-the-badge)](https://www.sena.edu.co/)

> **Proyecto Formativo Institucional**  
> **Servicio Nacional de Aprendizaje (SENA)** — Centro Minero, Regional Boyacá  
> **Programa:** Tecnólogo en Análisis y Desarrollo de Software (ADSO)  
> **Ficha de Caracterización:** 3321349  
> **Instructor Técnico:** Antony Reynel Botello Herrera  

**Qué es:** el sistema de una frutería campesina de Sogamoso con dos partes: la **tienda virtual** (catálogo y canasta que envía el pedido por WhatsApp) y el **panel del personal** (caja para cobrar en el mostrador, inventario, bodega con lotes y vencimientos, ventas, proveedores, cierre del día, usuarios y copias de seguridad).

📘 **Documentación:** [Manual de usuario](docs/manual_usuario.md) (para el personal de la tienda) · [Diagrama entidad-relación](docs/diagrama_er.md) (tablas y relaciones de la base de datos).

---

## 👥 Equipo de Desarrollo (GAES)

* 👑 **Jhon Mario Guamanzar Sierra** — *Líder de Proyecto & Desarrollador Principal* ([@jhonmariog102015-a11y](https://github.com/jhonmariog102015-a11y))
* 💻 **Juan Carlos Merchán** — *Desarrollador Backend & Base de Datos* ([@juanc29mb-creator](https://github.com/juanc29mb-creator))
* 🎨 **Jhon Exander Gutiérrez Moreno** — *Desarrollador Frontend & UI* ([@jhonexander](https://github.com/))

---

## 🚀 Características Principales del Sistema

1. **Arquitectura MVT Desacoplada:**
   * Implementación de controladores basados en funciones (FBV) con inyección de diccionario de contexto y motor DTL (*Django Template Language*).
2. **Modelo Entidad-Relación (MER Guía G-03):**
   * Persistencia relacional mediante Django ORM con las entidades: `Categoria`, `Proveedor`, `Producto` y `Cliente`.
   * Integridad referencial protegida mediante relaciones foráneas (`models.CASCADE` / `models.PROTECT`).
3. **Tienda Virtual Campesina (Diseño 4: Mercado Multi):**
   * Página de aterrizaje (*Landing Page*) moderna y responsiva con banner principal, llamado a la acción y tablero de categorías agrícolas.
4. **Catálogo Interactivo con Filtrado Reactivo (`/catalogo-frutas/`):**
   * Explorador visual de productos frutícolas por categorías (Cítricas, Tropicales, Berries, Exóticas, Importadas) con búsqueda y actualización dinámica.
5. **Panel Administrativo Especializado (`/dashboard/`):**
   * Resumen con alertas accionables (agotados, stock bajo, pedidos por recibir), indicadores por período (hoy, mes, año) comparados con el período anterior y gráficas de ventas y productos más rentables.
   * Inventario, ventas, proveedores y usuarios con tablas filtrables, ordenables y paginadas; datos actualizados automáticamente cada 10 segundos.
   * **Caja** con lector de código de barras, etiquetas de balanza, cambio, ticket de 58/80 mm y ventas sin conexión que se envían solas sin duplicarse.
   * **Bodega** con lotes y fechas de vencimiento, mermas, conteo físico y sugerencia de qué pedir.
   * **Cierre del día** en pantalla, PDF y Excel.
6. **Panel Administrativo Django Nativo (`/admin/`):**
   * Registro completo de modelos con `list_display`, filtros por categoría y edición rápida en línea (`list_editable`).

---

## 📂 Estructura del Proyecto

```text
fruteria/
├── config/                         # Configuración del proyecto Django
│   ├── settings.py                 # Apps, base de datos, idioma (es-co), seguridad
│   └── urls.py                     # Rutas de la tienda, panel, API y cuentas
│
├── principal/                      # App de la frutería
│   ├── models.py                   # Categoria, Producto, Proveedor, PedidoProveedor, Venta, DetalleVenta…
│   ├── forms.py                    # ModelForms con validaciones de negocio
│   ├── admin.py                    # Configuración del Django Admin
│   ├── backends.py                 # Login con usuario o correo
│   ├── permisos.py                 # Roles: personal_requerido, admin_requerido
│   ├── views/                      # Vistas agrupadas por área
│   │   ├── tienda.py               #   Inicio, catálogo y páginas de error
│   │   ├── cuentas.py              #   Login y logout del personal (sin registro de clientes)
│   │   ├── panel.py                #   Dashboard, productos, categorías, CSV de inventario
│   │   ├── usuarios.py             #   Personal y roles
│   │   ├── pedidos.py              #   Proveedores y pedidos de mercado por sede
│   │   ├── ventas.py               #   Ventas del panel, recibo y CSV
│   │   ├── operacion.py            #   Caja, habladores y cierre del día (Excel y PDF)
│   │   ├── api.py                  #   Endpoints JSON (pedido WhatsApp, tiempo real)
│   │   └── gestion.py              #   CRUD de /gestion/ (FBV y CBV)
│   ├── servicios/                  # Lógica reutilizable sin vistas
│   │   ├── metricas.py             #   Cálculo de métricas del panel
│   │   ├── navegacion.py           #   Redirecciones seguras al panel
│   │   ├── numeros.py              #   Conversión numérica segura
│   │   └── respaldos.py            #   Copias de seguridad cifradas (AES-256)
│   ├── templatetags/
│   │   ├── formato.py              #   Filtros |cop, |cop_signo, |porcentaje
│   │   └── roles.py                #   Filtro |es_personal (menú de la tienda)
│   ├── management/commands/        # poblar_bd, importar_excel, copia_seguridad, restaurar_copia
│   ├── fixtures/datos_iniciales.json
│   ├── migrations/
│   ├── tests/                      # Pruebas por área (test_panel.py, test_ventas.py…)
│   ├── templates/principal/
│   │   ├── tienda/                 #   base.html, inicio.html, catalogo.html
│   │   ├── cuentas/                #   login del personal y recuperación de contraseña
│   │   ├── panel/                  #   dashboard.html, partials/modales.html, recibo y orden de pedido
│   │   ├── gestion/                #   base.html, productos/, categorias/
│   │   └── errores/                #   404.html, 500.html
│   └── static/
│       ├── css/  tienda/ cuentas/ panel/ admin/   (sin estilos dentro del HTML)
│       ├── js/   tienda/ cuentas/ panel/ gestion/
│       └── assets/ e img/          # Logo, íconos e imágenes de productos
│
├── docs/
│   ├── manual_usuario.md           # Manual para el personal (con capturas en docs/img/)
│   ├── diagrama_er.md              # Diagrama entidad-relación (Mermaid), se regenera con manage.py diagrama_er
│   └── evidencia/                  # Entregables de la Guía G-03
├── scripts/pruebas.bat / .sh       # Pruebas con cobertura (mínimo 85 %)
├── manage.py
├── requirements.txt
├── requirements-dev.txt            # + coverage y playwright (solo para pruebas)
├── .coveragerc                     # Configuración de la cobertura (fail_under = 85)
└── .env.example                    # Variables de entorno (copiar a .env)
```

---

## 🛠️ Instrucciones de Instalación y Ejecución Local

Para clonar y poner en marcha el proyecto en cualquier entorno de desarrollo:

### 1. Clonar el Repositorio
```bash
git clone https://github.com/jhonmariog102015-a11y/proyecto-fruteria-final.git
cd proyecto-fruteria-final
```

### 2. Crear y Activar el Entorno Virtual
```bash
# En Windows (PowerShell):
python -m venv venv
.\venv\Scripts\Activate.ps1
```

### 3. Instalar Dependencias
```bash
pip install -r requirements.txt
```

### 4. Variables de entorno
Copie `.env.example` como `.env`. Para trabajar en su computador deje `DJANGO_DEBUG=True`: si la
variable no existe, el proyecto arranca en **modo producción** (`DEBUG=False`) y entonces exige una
`SECRET_KEY` propia y HTTPS.
```bash
copy .env.example .env
```
Si olvida este paso, `manage.py` se detiene con el aviso «No se encontró el archivo .env» y estas
mismas instrucciones. Las variables más usadas:

* `DJANGO_DEBUG`: `True` en su computador, `False` (o sin definir) en el servidor.
* `SECRET_KEY`: obligatoria en el servidor.
* `TIENDA_WHATSAPP` y `TIENDA_TELEFONO`: el contacto de la tienda. Mientras estén vacíos, la tienda no
  muestra el botón de WhatsApp ni el número.
* `DJANGO_DB_NAME`: el archivo de la base (por defecto `fruteria.sqlite3`).
* `DESCUENTO_MAXIMO_PERSONAL_PCT`: descuento máximo que pueden dar cajeros y bodegueros (10 %).

### 5. Base de Datos
La base de datos (`fruteria.sqlite3` en la carpeta del proyecto) no se sube al repositorio. Para usar otro
archivo defina `DJANGO_DB_NAME` en el `.env` (ruta absoluta o relativa al proyecto). Créela y cargue los datos
de ejemplo:
```bash
python manage.py migrate
python manage.py loaddata datos_iniciales
python manage.py createsuperuser
```

### 6. Iniciar el Servidor de Desarrollo
```bash
python manage.py runserver
```

El aplicativo estará disponible en: **`http://127.0.0.1:8000/`**

> `runserver` es solo para desarrollo. Para publicar el sitio siga la sección siguiente.

### 7. Pruebas automáticas y cobertura

Instale las herramientas de desarrollo (una sola vez):
```bash
venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

* **Todas las pruebas con cobertura** (falla si alguna prueba falla o si la cobertura baja del **85 %**; el detalle queda en `htmlcov/index.html`):
  ```bash
  scripts\pruebas.bat        # Windows
  sh scripts/pruebas.sh      # Linux, macOS o Git Bash
  ```
* **Solo las pruebas, sin cobertura:** `python manage.py test principal --exclude-tag navegador`
* **Pruebas en un navegador real** (Playwright): usan el **Microsoft Edge** de Windows o, si no está, Google Chrome; no hace falta `playwright install`. Si no hay ninguno, se omiten con un aviso.
  ```bash
  python manage.py test principal --tag navegador
  ```
  Con la variable `CAPTURAS_MANUAL=1` también actualizan las imágenes del manual (`docs/img/`).
* **Diagrama entidad-relación:** después de cambiar un modelo, `python manage.py diagrama_er --archivo docs/diagrama_er.md` (una prueba avisa si quedó desactualizado).

---

## 🌐 Publicar en Producción (Windows)

Sigue la [lista de despliegue de Django](https://docs.djangoproject.com/en/6.1/howto/deployment/checklist/).

1. **Configurar `.env`** (copiar desde `.env.example`):
   * `DJANGO_DEBUG=False` (también es el valor por defecto si la variable no existe)
   * `SECRET_KEY=` una clave nueva y larga (el servidor no arranca sin ella en producción).
   * `DJANGO_ALLOWED_HOSTS=` el dominio del sitio.
   * `EMAIL_HOST_PASSWORD=` la contraseña de aplicación del correo (si falta, los correos se imprimen en la terminal).
   * `DJANGO_ADMINS=` los correos que recibirán el detalle de cada error.
2. **Preparar la base de datos y los archivos estáticos.** Si el servidor ya tenía datos en
   `db_prueba.sqlite3` (el nombre anterior), con el sitio detenido **copie** ese archivo como
   `fruteria.sqlite3` (deje el original como respaldo) o defina `DJANGO_DB_NAME=db_prueba.sqlite3`.
   Antes de `migrate`, guarde el kardex si lo quiere conservar: la migración `0018_quitar_kardex`
   borra esa tabla (las mermas y los lotes de cada venta sí se conservan):
   ```bash
   copy db_prueba.sqlite3 fruteria.sqlite3
   sqlite3 -header -csv fruteria.sqlite3 "select * from movimientos_inventario" > respaldos\kardex.csv
   ```
   Vea qué categorías repetidas va a unir `migrate` (la migración `0021` une las que tienen el
   mismo nombre y luego no deja crear repetidas):
   ```bash
   python manage.py unir_categorias
   ```
   Luego:
   ```bash
   python manage.py migrate
   python manage.py collectstatic --noinput
   ```
   Por último, la línea de cada producto (P, G, E…) según su categoría. Primero revise la propuesta
   (queda en `respaldos/clasificacion_productos_FECHA.csv`) y después aplíquela:
   ```bash
   python manage.py clasificar_productos
   python manage.py clasificar_productos --aplicar
   ```
3. **Revisar la configuración** (no debe mostrar errores):
   ```bash
   python manage.py check --deploy
   ```
   Solo pueden quedar los avisos `security.W005` y `security.W021` (HSTS para subdominios y precarga). Se activan con `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS=True` y `DJANGO_SECURE_HSTS_PRELOAD=True` cuando todo el dominio funcione por HTTPS.
4. **Iniciar el servidor de producción** (WhiteNoise sirve el CSS, JS e imágenes):
   ```bash
   waitress-serve --listen=*:8000 config.wsgi:application
   ```
   El HTTPS lo pone el hosting o un proxy (IIS, Nginx). Si el proxy atiende el HTTPS, defina `DJANGO_DETRAS_DE_PROXY=True`.

---

## 💾 Copias de Seguridad Cifradas

Todas las copias van cifradas con **AES-256** (la clave se deriva con scrypt y no se guarda en ningún lado). **Si se pierde la clave, la copia no se puede abrir.**

* **Desde el panel** (solo superusuarios, menú *Copias de seguridad*): descargar una copia con una clave propia, restaurar subiendo el archivo (primero muestra qué contiene y guarda una copia de lo actual) y ver las copias guardadas en el servidor.
* **Automática:** defina `RESPALDO_CLAVE` y, para la nube, `RESPALDO_CARPETA_NUBE` (una carpeta de OneDrive o Google Drive) en `.env`, y programe en el Programador de tareas de Windows:
  ```bash
  venv\Scripts\python.exe -X utf8 manage.py copia_seguridad
  ```
* **Verificar o restaurar por consola:**
  ```bash
  python manage.py copia_seguridad --verificar respaldos\alpaso_AAAA-MM-DD_HHMMSS.respaldo
  python manage.py restaurar_copia respaldos\alpaso_AAAA-MM-DD_HHMMSS.respaldo
  ```

## 🔑 Recuperación de Contraseñas

* **Con internet y correo configurado** (`EMAIL_HOST_PASSWORD` en `.env`): «¿Olvidaste tu contraseña?» envía el enlace por correo.
* **Sin internet:** el administrador genera en el panel (*Usuarios → Enlace de clave*) un enlace de un solo uso que vence en 1 hora y se lo entrega a la persona. Para el personal también sirve `python manage.py changepassword usuario`.

## 🧾 Caja, ticket y cierre del día

* **Caja** (menú *Caja* del panel): busca por nombre o código (tecla **F2**), funciona con lector de código de barras USB (escribe el código y Enter) y con las etiquetas de la balanza (EAN-13 que empieza por 2: dígitos 2 a 6 = PLU, 7 a 12 = gramos o precio según `CAJA_BALANZA_MODO`). Calcula el cambio y abre el recibo.
* **Sin conexión:** si se cae internet al cobrar, la venta queda guardada en el equipo y se envía sola cuando vuelve la conexión, sin duplicarse.
* **Ticket** para impresoras térmicas de 58 u 80 mm (`CAJA_ANCHO_TICKET`, o el selector de la caja).
* **Cierre del día** (`/dashboard/op/cierre/`): ventas por medio de pago y cajero, productos, anuladas y mermas; se descarga en Excel o se guarda como PDF.

---

## 📌 Enlaces del Aplicativo en Ejecución

* **Página de Inicio:** `http://127.0.0.1:8000/`
* **Catálogo de Frutas:** `http://127.0.0.1:8000/catalogo-frutas/`
* **Dashboard Administrativo:** `http://127.0.0.1:8000/dashboard/`
* **Inicio de Sesión:** `http://127.0.0.1:8000/accounts/login/` *(con el usuario creado con `createsuperuser`)*
* **Django Admin:** `http://127.0.0.1:8000/admin/`

### Modulo de Gestion CRUD (Guia de Aprendizaje 4)

El modulo de gestion administrativa con formularios ModelForm y control de acceso esta disponible en:

* **Productos (CRUD con vistas basadas en funciones - FBV):** `http://127.0.0.1:8000/gestion/productos/`
* **Categorias (CRUD con vistas basadas en clases - CBV):** `http://127.0.0.1:8000/gestion/categorias/`

Caracteristicas tecnicas implementadas:
* **Formularios Django ModelForm:** Integracion con validacion en servidor para consistencia de datos, campos estilizados con Bootstrap 5 y mensajes de validacion.
* **Componentes Frontend Interactivos:** Tablas paginadas con DataTables en espanol, campos selectores con Select2 y confirmacion reactiva con SweetAlert2 para borrado seguro con token CSRF.
* **Seguridad y Control de Acceso:** Proteccion de rutas mediante `@login_required` y `LoginRequiredMixin`. Manejo de cierre de sesion restringido exclusivamente a peticiones POST.
* **Pruebas Automatizadas:** más de 220 pruebas en `principal/tests/` que validan navegación, formularios, permisos, ventas, caja, bodega, stock y seguridad, más pruebas en navegador real con Playwright. Ver la sección *Pruebas automáticas y cobertura*.


---

## 📄 Documentación Académica Oficial (Normas APA 7ma Edición)
El informe técnico completo de 19 páginas que soporta el cumplimiento de las actividades 3.1, 3.2, 3.3 y 3.4 de la Guía G-03 se encuentra en el repositorio:
* [`docs/evidencia/Informe_Tecnico_Modelo_Datos_Fruteria_APA7.pdf`](docs/evidencia/Informe_Tecnico_Modelo_Datos_Fruteria_APA7.pdf)
