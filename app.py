"""
╔══════════════════════════════════════════════════════════════════╗
║   SISTEMA DE MICROCRÉDITOS — Servidor Flask                      ║
║   Universidad Tecnológica de Centroamérica — UNITEC Sección 210  ║
╠══════════════════════════════════════════════════════════════════╣
║  RUTAS PÚBLICAS  (cualquiera puede acceder)                      ║
║    /               → Página de inicio                            ║
║    /solicitud      → Formulario de solicitud                     ║
║    /consultar      → Consultar estado por No. Identidad          ║
║                                                                  ║
║  RUTAS PRIVADAS  (solo el administrador)                         ║
║    /admin/login    → Iniciar sesión                              ║
║    /admin          → Panel con todas las solicitudes             ║
║    /admin/detalle/<id> → Ver expediente completo                 ║
║    /admin/estado   → Cambiar estado (Aprobar / Rechazar)         ║
╚══════════════════════════════════════════════════════════════════╝
"""

from flask import (Flask, render_template, request, redirect,
                   url_for, session, flash, jsonify, send_file)
from datetime import date, datetime
from werkzeug.utils import secure_filename
import sqlite3, os, shutil, io, hmac, secrets

# Carga un archivo .env si python-dotenv está instalado (opcional)
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                 Table, TableStyle, HRFlowable)
from reportlab.lib.enums import TA_CENTER, TA_LEFT

# ── Configuración ─────────────────────────────────────────────────
app = Flask(__name__)
# La clave de sesión viene de la variable de entorno SECRET_KEY.
# Si no existe, se genera una al azar (las sesiones se pierden al reiniciar).
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

BASE_DIR    = os.path.dirname(os.path.abspath(__file__))
DB_PATH     = os.path.join(BASE_DIR, "microcreditos.db")
UPLOADS_DIR = os.path.join(BASE_DIR, "static", "uploads")
os.makedirs(UPLOADS_DIR, exist_ok=True)

EXTENSIONES_OK = {"jpg", "jpeg", "png", "pdf"}

# ── Credenciales del administrador (TÚ) ───────────────────────────
# Vienen de las variables de entorno ADMIN_USER y ADMIN_PASS (ver .env.example).
# Si ADMIN_PASS no está definida, el panel de administrador queda cerrado.
ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "")

# ── Constantes del préstamo ────────────────────────────────────────
EDAD_MIN, EDAD_MAX   = 18, 35
MONTO_MIN, MONTO_MAX = 3_000.0, 50_000.0
PLAZO_MIN, PLAZO_MAX = 1, 24
LIMITE_TASA          = 10_000.0
TASA_BAJA, TASA_ALTA = 0.0575, 0.0875

# ══════════════════════════════════════════════════════════════════
#  BASE DE DATOS
# ══════════════════════════════════════════════════════════════════

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS solicitudes (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre_sol        TEXT    NOT NULL,
                id_sol            TEXT    NOT NULL,
                fecha_nac         TEXT    NOT NULL,
                edad              INTEGER NOT NULL,
                telefono_sol      TEXT    NOT NULL,
                direccion_sol     TEXT    NOT NULL,
                foto_dni_sol      TEXT,
                monto_solicitado  REAL    NOT NULL,
                meses_plazo       INTEGER NOT NULL,
                tasa_interes      REAL    NOT NULL,
                interes_total     REAL    NOT NULL,
                total_pagar       REAL    NOT NULL,
                cuota_mensual     REAL    NOT NULL,
                ingresos          REAL    NOT NULL,
                egresos           REAL    NOT NULL,
                dinero_actual     REAL    NOT NULL,
                nombre_aval       TEXT    NOT NULL,
                id_aval           TEXT    NOT NULL,
                telefono_aval     TEXT    NOT NULL,
                direccion_aval    TEXT    NOT NULL,
                foto_dni_aval     TEXT,
                firma             TEXT    NOT NULL,
                res_final         TEXT    NOT NULL DEFAULT 'En Revisión',
                fecha_registro    TEXT    NOT NULL
            )
        """)

# ══════════════════════════════════════════════════════════════════
#  HELPERS
# ══════════════════════════════════════════════════════════════════

def archivo_permitido(nombre):
    return ("." in nombre and
            nombre.rsplit(".", 1)[1].lower() in EXTENSIONES_OK)

def guardar_archivo(file_field, prefijo):
    """Guarda el archivo subido y devuelve el nombre guardado."""
    f = request.files.get(file_field)
    if f and f.filename and archivo_permitido(f.filename):
        ext      = f.filename.rsplit(".", 1)[1].lower()
        nombre   = f"{prefijo}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{ext}"
        f.save(os.path.join(UPLOADS_DIR, nombre))
        return nombre
    return None

def calcular_prestamo(monto, plazo):
    tasa          = TASA_BAJA if monto <= LIMITE_TASA else TASA_ALTA
    interes_total = monto * tasa * plazo
    total_pagar   = monto + interes_total
    cuota_mensual = total_pagar / plazo
    return tasa, interes_total, total_pagar, cuota_mensual

def admin_requerido(f):
    """Decorador: redirige al login si no hay sesión activa."""
    from functools import wraps
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapper

def lempiras(valor):
    return f"L. {valor:,.2f}"

app.jinja_env.filters["lempiras"] = lempiras

# ══════════════════════════════════════════════════════════════════
#  RUTAS PÚBLICAS
# ══════════════════════════════════════════════════════════════════

@app.route("/")
def inicio():
    return render_template("inicio.html")


# ── Formulario de solicitud ────────────────────────────────────────
@app.route("/solicitud", methods=["GET", "POST"])
def solicitud():
    if request.method == "GET":
        return render_template("solicitud.html")
    # POST → redirige a previa (validación + PDF)
    return redirect(url_for("previa"), code=307)


@app.route("/enviar_final", methods=["POST"])
def enviar_final():
    """Paso final: recibe la foto del documento firmado y guarda en BD."""
    datos = session.get("datos_solicitud")
    if not datos:
        return redirect(url_for("solicitud"))

    # Guardar fotos DNI y documento firmado
    foto_sol   = guardar_archivo("foto_dni_sol",       f"sol_{datos['id_sol']}")
    foto_aval  = guardar_archivo("foto_dni_aval",      f"aval_{datos['id_aval']}")
    foto_firma = guardar_archivo("foto_doc_firmado",   f"firma_{datos['id_sol']}")

    if not foto_firma:
        return render_template("previa.html", datos=datos,
                               error_firma="Debes subir la foto del documento firmado.")

    res_final = "En Revisión" if datos["puede_pagar"] else "Rechazado"

    with get_db() as conn:
        cur = conn.execute("""
            INSERT INTO solicitudes (
                nombre_sol, id_sol, fecha_nac, edad,
                telefono_sol, direccion_sol, foto_dni_sol,
                monto_solicitado, meses_plazo, tasa_interes,
                interes_total, total_pagar, cuota_mensual,
                ingresos, egresos, dinero_actual,
                nombre_aval, id_aval, telefono_aval, direccion_aval,
                foto_dni_aval, firma, res_final, fecha_registro
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            datos["nombre_sol"], datos["id_sol"], datos["fecha_nac"], datos["edad"],
            datos["telefono_sol"], datos["direccion_sol"], foto_sol,
            datos["monto_solicitado"], datos["meses_plazo"], datos["tasa_interes"],
            datos["interes_total"], datos["total_pagar"], datos["cuota_mensual"],
            datos["ingresos"], datos["egresos"], datos["dinero_actual"],
            datos["nombre_aval"], datos["id_aval"], datos["telefono_aval"],
            datos["direccion_aval"], foto_aval,
            foto_firma,   # la foto del doc firmado ES la firma
            res_final,
            datos["fecha_registro"]
        ))
        nuevo_id = cur.lastrowid

    session.pop("datos_solicitud", None)
    return redirect(url_for("confirmacion", id=nuevo_id))


# ── Generar PDF del contrato ───────────────────────────────────────
def generar_pdf_contrato(datos):
    """Genera el PDF del contrato listo para imprimir y firmar."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter,
                            leftMargin=2*cm, rightMargin=2*cm,
                            topMargin=2*cm, bottomMargin=2*cm)

    styles = getSampleStyleSheet()
    titulo  = ParagraphStyle("titulo",  parent=styles["Title"],
                             fontSize=14, spaceAfter=4, alignment=TA_CENTER)
    subtit  = ParagraphStyle("subtit",  parent=styles["Normal"],
                             fontSize=10, spaceAfter=2, alignment=TA_CENTER,
                             textColor=colors.HexColor("#444444"))
    seccion = ParagraphStyle("seccion", parent=styles["Heading2"],
                             fontSize=11, spaceBefore=14, spaceAfter=4,
                             textColor=colors.HexColor("#003399"))
    normal  = ParagraphStyle("normal",  parent=styles["Normal"],
                             fontSize=9,  spaceAfter=2)
    legal   = ParagraphStyle("legal",   parent=styles["Normal"],
                             fontSize=8,  spaceAfter=4,
                             textColor=colors.HexColor("#333333"))

    def fila(etiq, val):
        return [Paragraph(f"<b>{etiq}</b>", normal),
                Paragraph(str(val), normal)]

    story = []

    # Encabezado
    story.append(Paragraph("Universidad Tecnológica de Centroamérica", subtit))
    story.append(Paragraph("UNITEC — Sección 210", subtit))
    story.append(Spacer(1, 6))
    story.append(Paragraph("CONTRATO DE MICROCRÉDITO PARA EMPRENDEDORES", titulo))
    story.append(Paragraph(f"Fecha: {datos['fecha_registro']}  |  No. Solicitud: {datos.get('id_temp','PENDIENTE')}", subtit))
    story.append(HRFlowable(width="100%", thickness=1.5,
                             color=colors.HexColor("#003399")))
    story.append(Spacer(1, 8))

    # Solicitante
    story.append(Paragraph("1. DATOS DEL SOLICITANTE", seccion))
    t1 = Table([
        fila("Nombre completo:", datos["nombre_sol"]),
        fila("No. Identidad:",   datos["id_sol"]),
        fila("Fecha nacimiento:", datos["fecha_nac"]),
        fila("Edad:",            f"{datos['edad']} años"),
        fila("Teléfono:",        datos["telefono_sol"]),
        fila("Dirección:",       datos["direccion_sol"]),
    ], colWidths=[5*cm, 12*cm])
    t1.setStyle(TableStyle([
        ("FONTSIZE",    (0,0),(-1,-1), 9),
        ("ROWBACKGROUNDS",(0,0),(-1,-1),
         [colors.HexColor("#EEF3FF"), colors.white]),
        ("GRID",        (0,0),(-1,-1), 0.3, colors.HexColor("#CCCCCC")),
        ("LEFTPADDING", (0,0),(-1,-1), 6),
        ("RIGHTPADDING",(0,0),(-1,-1), 6),
        ("TOPPADDING",  (0,0),(-1,-1), 4),
        ("BOTTOMPADDING",(0,0),(-1,-1), 4),
    ]))
    story.append(t1)

    # Préstamo
    story.append(Paragraph("2. CONDICIONES DEL PRÉSTAMO", seccion))
    t2 = Table([
        fila("Monto solicitado:",  f"L. {datos['monto_solicitado']:,.2f}"),
        fila("Tasa de interés:",   f"{datos['tasa_interes']*100:.2f}% mensual"),
        fila("Plazo:",             f"{datos['meses_plazo']} meses"),
        fila("Interés total:",     f"L. {datos['interes_total']:,.2f}"),
        fila("TOTAL A PAGAR:",     f"L. {datos['total_pagar']:,.2f}"),
        fila("Cuota mensual:",     f"L. {datos['cuota_mensual']:,.2f}"),
    ], colWidths=[5*cm, 12*cm])
    t2.setStyle(TableStyle([
        ("FONTSIZE",    (0,0),(-1,-1), 9),
        ("ROWBACKGROUNDS",(0,0),(-1,-1),
         [colors.HexColor("#EEF3FF"), colors.white]),
        ("GRID",        (0,0),(-1,-1), 0.3, colors.HexColor("#CCCCCC")),
        ("LEFTPADDING", (0,0),(-1,-1), 6),
        ("RIGHTPADDING",(0,0),(-1,-1), 6),
        ("TOPPADDING",  (0,0),(-1,-1), 4),
        ("BOTTOMPADDING",(0,0),(-1,-1), 4),
        ("FONTNAME",    (0,4),(1,4), "Helvetica-Bold"),
        ("TEXTCOLOR",   (1,4),(1,4), colors.HexColor("#003399")),
    ]))
    story.append(t2)

    # Aval
    story.append(Paragraph("3. DATOS DEL AVAL (GARANTE)", seccion))
    t3 = Table([
        fila("Nombre completo:", datos["nombre_aval"]),
        fila("No. Identidad:",   datos["id_aval"]),
        fila("Teléfono:",        datos["telefono_aval"]),
        fila("Dirección:",       datos["direccion_aval"]),
    ], colWidths=[5*cm, 12*cm])
    t3.setStyle(TableStyle([
        ("FONTSIZE",    (0,0),(-1,-1), 9),
        ("ROWBACKGROUNDS",(0,0),(-1,-1),
         [colors.HexColor("#EEF3FF"), colors.white]),
        ("GRID",        (0,0),(-1,-1), 0.3, colors.HexColor("#CCCCCC")),
        ("LEFTPADDING", (0,0),(-1,-1), 6),
        ("RIGHTPADDING",(0,0),(-1,-1), 6),
        ("TOPPADDING",  (0,0),(-1,-1), 4),
        ("BOTTOMPADDING",(0,0),(-1,-1), 4),
    ]))
    story.append(t3)

    # Cláusula legal
    story.append(Paragraph("4. TÉRMINOS Y CONDICIONES", seccion))
    story.append(Paragraph(
        "El solicitante y el aval declaran que toda la información proporcionada es verídica. "
        "Ambas partes aceptan los términos del microcrédito, incluyendo tasas de interés, "
        "plazos y responsabilidades financieras. El incumplimiento de pago podrá resultar "
        "en acciones legales según la legislación hondureña vigente. "
        "Este documento tiene validez legal una vez firmado por ambas partes.",
        legal))

    # Espacios para firmas
    story.append(Spacer(1, 20))
    story.append(HRFlowable(width="100%", thickness=0.5,
                             color=colors.HexColor("#999999")))
    story.append(Spacer(1, 6))

    firma_table = Table([
        [
            Paragraph("<b>FIRMA DEL SOLICITANTE</b>", normal),
            Paragraph("<b>FIRMA DEL AVAL</b>", normal),
        ],
        [
            Paragraph(f"Nombre: {datos['nombre_sol']}", normal),
            Paragraph(f"Nombre: {datos['nombre_aval']}", normal),
        ],
        [
            Paragraph(f"No. Identidad: {datos['id_sol']}", normal),
            Paragraph(f"No. Identidad: {datos['id_aval']}", normal),
        ],
        [Spacer(1, 40), Spacer(1, 40)],
        [
            Paragraph("_____________________________", normal),
            Paragraph("_____________________________", normal),
        ],
        [
            Paragraph("Firma y fecha", legal),
            Paragraph("Firma y fecha", legal),
        ],
    ], colWidths=[8.5*cm, 8.5*cm])
    firma_table.setStyle(TableStyle([
        ("FONTSIZE",     (0,0),(-1,-1), 9),
        ("ALIGN",        (0,0),(-1,-1), "CENTER"),
        ("VALIGN",       (0,0),(-1,-1), "MIDDLE"),
        ("LEFTPADDING",  (0,0),(-1,-1), 10),
        ("RIGHTPADDING", (0,0),(-1,-1), 10),
        ("TOPPADDING",   (0,0),(-1,-1), 4),
        ("BOTTOMPADDING",(0,0),(-1,-1), 4),
    ]))
    story.append(firma_table)

    story.append(Spacer(1, 10))
    story.append(Paragraph(
        "⚠ INSTRUCCIONES: Imprima este documento, fírmelo usted y haga que el aval también "
        "lo firme. Luego tome una FOTO CLARA del documento firmado y súbala en el paso siguiente.",
        ParagraphStyle("aviso", parent=styles["Normal"], fontSize=8,
                       textColor=colors.HexColor("#CC2200"),
                       borderColor=colors.HexColor("#CC2200"),
                       borderWidth=0.5, borderPadding=6,
                       alignment=TA_CENTER)))

    doc.build(story)
    buf.seek(0)
    return buf


# ── Vista previa / descarga del PDF antes de enviar ───────────────
@app.route("/previa", methods=["POST"])
def previa():
    """Recibe los datos del formulario, los guarda en sesión
       y muestra la página de descarga del PDF."""
    errores = []

    nombre_sol    = request.form.get("nombre_sol", "").strip()
    id_sol        = request.form.get("id_sol", "").strip()
    fecha_nac_str = request.form.get("fecha_nac", "").strip()
    telefono_sol  = request.form.get("telefono_sol", "").strip()
    direccion_sol = request.form.get("direccion_sol", "").strip()

    if not nombre_sol:    errores.append("El nombre del solicitante es obligatorio.")
    if not id_sol:        errores.append("El número de identidad es obligatorio.")
    if not telefono_sol:  errores.append("El teléfono es obligatorio.")
    if not direccion_sol: errores.append("La dirección es obligatoria.")

    edad = None
    fecha_nac = None
    try:
        fecha_nac = datetime.strptime(fecha_nac_str, "%d-%m-%Y").date()
        edad = (date.today() - fecha_nac).days // 365
        if edad < EDAD_MIN:
            errores.append(f"Debe tener al menos {EDAD_MIN} años. Edad: {edad}.")
        elif edad > EDAD_MAX:
            errores.append(f"El límite es {EDAD_MAX} años. Edad: {edad}.")
    except ValueError:
        errores.append("Formato de fecha inválido. Use DD-MM-AAAA.")

    try:
        monto  = float(request.form.get("monto_solicitado","0").replace(",","."))
        plazo  = int(request.form.get("meses_plazo","0"))
        ingr   = float(request.form.get("ingresos","0").replace(",","."))
        egr    = float(request.form.get("egresos","0").replace(",","."))
    except ValueError:
        errores.append("Valores numéricos inválidos.")
        monto = plazo = ingr = egr = 0

    if monto and not (MONTO_MIN <= monto <= MONTO_MAX):
        errores.append(f"Monto debe estar entre L.{MONTO_MIN:,.2f} y L.{MONTO_MAX:,.2f}.")
    if plazo and not (PLAZO_MIN <= plazo <= PLAZO_MAX):
        errores.append(f"Plazo debe ser entre {PLAZO_MIN} y {PLAZO_MAX} meses.")

    nombre_aval    = request.form.get("nombre_aval","").strip()
    id_aval        = request.form.get("id_aval","").strip()
    telefono_aval  = request.form.get("telefono_aval","").strip()
    direccion_aval = request.form.get("direccion_aval","").strip()

    if not nombre_aval:    errores.append("Nombre del aval obligatorio.")
    if not id_aval:        errores.append("Identidad del aval obligatoria.")
    if not telefono_aval:  errores.append("Teléfono del aval obligatorio.")
    if not direccion_aval: errores.append("Dirección del aval obligatoria.")

    if errores:
        return render_template("solicitud.html", errores=errores, datos=request.form)

    tasa, interes_total, total_pagar, cuota_mensual = calcular_prestamo(monto, plazo)
    dinero_actual = ingr - egr
    puede_pagar   = (dinero_actual - cuota_mensual) > 0

    # Guardar en sesión para el paso siguiente
    session["datos_solicitud"] = {
        "nombre_sol": nombre_sol, "id_sol": id_sol,
        "fecha_nac": fecha_nac_str, "edad": edad,
        "telefono_sol": telefono_sol, "direccion_sol": direccion_sol,
        "monto_solicitado": monto, "meses_plazo": plazo,
        "tasa_interes": tasa, "interes_total": interes_total,
        "total_pagar": total_pagar, "cuota_mensual": cuota_mensual,
        "ingresos": ingr, "egresos": egr, "dinero_actual": dinero_actual,
        "nombre_aval": nombre_aval, "id_aval": id_aval,
        "telefono_aval": telefono_aval, "direccion_aval": direccion_aval,
        "puede_pagar": puede_pagar,
        "fecha_registro": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
    }
    return render_template("previa.html",
                           datos=session["datos_solicitud"])


@app.route("/descargar_contrato")
def descargar_contrato():
    """Descarga el PDF del contrato generado con los datos en sesión."""
    datos = session.get("datos_solicitud")
    if not datos:
        return redirect(url_for("solicitud"))
    buf = generar_pdf_contrato(datos)
    return send_file(buf, as_attachment=True,
                     download_name="contrato_microcredito.pdf",
                     mimetype="application/pdf")


# ── Página de confirmación ─────────────────────────────────────────
@app.route("/confirmacion/<int:id>")
def confirmacion(id):
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, nombre_sol, id_sol, res_final, fecha_registro "
            "FROM solicitudes WHERE id=?", (id,)).fetchone()
    if not row:
        return redirect(url_for("inicio"))
    return render_template("confirmacion.html", s=dict(row))


# ── Consultar estado (página del solicitante) ──────────────────────
@app.route("/consultar", methods=["GET", "POST"])
def consultar():
    resultado = None
    if request.method == "POST":
        id_buscar = request.form.get("id_sol", "").strip()
        if id_buscar:
            with get_db() as conn:
                # Solo devuelve la info básica, NO el expediente completo
                row = conn.execute("""
                    SELECT id, nombre_sol, id_sol,
                           monto_solicitado, cuota_mensual,
                           res_final, fecha_registro
                    FROM solicitudes
                    WHERE id_sol = ?
                    ORDER BY id DESC LIMIT 1
                """, (id_buscar,)).fetchone()
            resultado = dict(row) if row else "no_encontrado"
    return render_template("consultar.html", resultado=resultado)


# ── API AJAX: calcular cuota en tiempo real ────────────────────────
@app.route("/api/calcular")
def api_calcular():
    try:
        monto = float(request.args.get("monto", 0))
        plazo = int(request.args.get("plazo", 0))
        ingr  = float(request.args.get("ingresos", 0))
        egr   = float(request.args.get("egresos", 0))

        if not (MONTO_MIN <= monto <= MONTO_MAX) or not (PLAZO_MIN <= plazo <= PLAZO_MAX):
            return jsonify({"ok": False})

        tasa, interes, total, cuota = calcular_prestamo(monto, plazo)
        dinero = ingr - egr
        saldo  = dinero - cuota

        return jsonify({
            "ok"      : True,
            "tasa"    : f"{tasa*100:.2f}%",
            "interes" : f"L. {interes:,.2f}",
            "total"   : f"L. {total:,.2f}",
            "cuota"   : f"L. {cuota:,.2f}",
            "dinero"  : f"L. {dinero:,.2f}",
            "saldo"   : f"L. {saldo:,.2f}",
            "ok_pago" : saldo > 0,
        })
    except Exception:
        return jsonify({"ok": False})


# ══════════════════════════════════════════════════════════════════
#  RUTAS DE ADMINISTRADOR  (solo TÚ)
# ══════════════════════════════════════════════════════════════════

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        usuario  = request.form.get("usuario", "")
        password = request.form.get("password", "")
        if (ADMIN_PASS and
                hmac.compare_digest(usuario, ADMIN_USER) and
                hmac.compare_digest(password, ADMIN_PASS)):
            session["admin"] = True
            return redirect(url_for("admin_panel"))
        flash("Usuario o contraseña incorrectos.", "error")
    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.pop("admin", None)
    return redirect(url_for("admin_login"))


@app.route("/admin")
@admin_requerido
def admin_panel():
    filtro = request.args.get("filtro", "todos")
    buscar = request.args.get("buscar", "").strip()

    query  = "SELECT * FROM solicitudes WHERE 1=1"
    params = []

    if filtro == "revision":
        query += " AND res_final = 'En Revisión'"
    elif filtro == "aprobado":
        query += " AND res_final = 'Aprobado'"
    elif filtro == "rechazado":
        query += " AND res_final = 'Rechazado'"

    if buscar:
        query += " AND (nombre_sol LIKE ? OR id_sol LIKE ?)"
        params += [f"%{buscar}%", f"%{buscar}%"]

    query += " ORDER BY id DESC"

    with get_db() as conn:
        rows    = conn.execute(query, params).fetchall()
        totales = conn.execute("""
            SELECT
                COUNT(*) as total,
                SUM(CASE WHEN res_final='En Revisión' THEN 1 ELSE 0 END) as revision,
                SUM(CASE WHEN res_final='Aprobado'    THEN 1 ELSE 0 END) as aprobado,
                SUM(CASE WHEN res_final='Rechazado'   THEN 1 ELSE 0 END) as rechazado
            FROM solicitudes
        """).fetchone()

    return render_template("admin_panel.html",
                           solicitudes=[dict(r) for r in rows],
                           totales=dict(totales),
                           filtro=filtro,
                           buscar=buscar)


@app.route("/admin/detalle/<int:id>")
@admin_requerido
def admin_detalle(id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM solicitudes WHERE id=?", (id,)).fetchone()
    if not row:
        flash("Solicitud no encontrada.", "error")
        return redirect(url_for("admin_panel"))
    return render_template("admin_detalle.html", s=dict(row))


@app.route("/admin/estado", methods=["POST"])
@admin_requerido
def admin_estado():
    id_sol  = request.form.get("id")
    estado  = request.form.get("estado")
    estados_validos = ("Aprobado", "Rechazado", "En Revisión")
    if id_sol and estado in estados_validos:
        with get_db() as conn:
            conn.execute("UPDATE solicitudes SET res_final=? WHERE id=?",
                         (estado, id_sol))
        flash(f"Solicitud #{id_sol} actualizada a '{estado}'.", "ok")
    return redirect(url_for("admin_panel"))


# ══════════════════════════════════════════════════════════════════
#  ARRANQUE
# ══════════════════════════════════════════════════════════════════
#  INICIO — init_db fuera del if __main__ para que Railway lo ejecute
import os
init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=False, host="0.0.0.0", port=port)
