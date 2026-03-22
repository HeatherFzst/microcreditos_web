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
                   url_for, session, flash, jsonify)
from datetime import date, datetime
from werkzeug.utils import secure_filename
import sqlite3, os, shutil

# ── Configuración ─────────────────────────────────────────────────
app = Flask(__name__)
app.secret_key = "unitec_microcreditos_2026_s210"   # clave para sesiones

BASE_DIR    = os.path.dirname(os.path.abspath(__file__))
DB_PATH     = os.path.join(BASE_DIR, "microcreditos.db")
UPLOADS_DIR = os.path.join(BASE_DIR, "static", "uploads")
os.makedirs(UPLOADS_DIR, exist_ok=True)

EXTENSIONES_OK = {"jpg", "jpeg", "png", "pdf"}

# ── Credenciales del administrador (TÚ) ───────────────────────────
ADMIN_USER = "admin"
ADMIN_PASS = "unitec2026"          # ← cámbiala antes de usar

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

    errores = []

    # ── Datos solicitante ──────────────────────────────────────────
    nombre_sol    = request.form.get("nombre_sol", "").strip()
    id_sol        = request.form.get("id_sol", "").strip()
    fecha_nac_str = request.form.get("fecha_nac", "").strip()
    telefono_sol  = request.form.get("telefono_sol", "").strip()
    direccion_sol = request.form.get("direccion_sol", "").strip()

    if not nombre_sol:    errores.append("El nombre del solicitante es obligatorio.")
    if not id_sol:        errores.append("El número de identidad es obligatorio.")
    if not telefono_sol:  errores.append("El teléfono es obligatorio.")
    if not direccion_sol: errores.append("La dirección es obligatoria.")

    # Validar fecha y edad
    edad = None
    fecha_nac = None
    try:
        fecha_nac = datetime.strptime(fecha_nac_str, "%d-%m-%Y").date()
        edad = (date.today() - fecha_nac).days // 365
        if edad < EDAD_MIN:
            errores.append(f"Debe tener al menos {EDAD_MIN} años. Tu edad: {edad} años.")
        elif edad > EDAD_MAX:
            errores.append(f"El límite de edad es {EDAD_MAX} años. Tu edad: {edad} años.")
    except ValueError:
        errores.append("Formato de fecha inválido. Use DD-MM-AAAA (ejemplo: 25-07-2001).")

    # ── Datos préstamo ─────────────────────────────────────────────
    try:
        monto  = float(request.form.get("monto_solicitado", "0").replace(",", "."))
        plazo  = int(request.form.get("meses_plazo", "0"))
        ingr   = float(request.form.get("ingresos", "0").replace(",", "."))
        egr    = float(request.form.get("egresos", "0").replace(",", "."))
    except ValueError:
        errores.append("Los valores numéricos del préstamo no son válidos.")
        monto = plazo = ingr = egr = 0

    if monto and not (MONTO_MIN <= monto <= MONTO_MAX):
        errores.append(f"El monto debe estar entre L.{MONTO_MIN:,.2f} y L.{MONTO_MAX:,.2f}.")
    if plazo and not (PLAZO_MIN <= plazo <= PLAZO_MAX):
        errores.append(f"El plazo debe ser entre {PLAZO_MIN} y {PLAZO_MAX} meses.")

    # ── Datos aval ─────────────────────────────────────────────────
    nombre_aval   = request.form.get("nombre_aval", "").strip()
    id_aval       = request.form.get("id_aval", "").strip()
    telefono_aval = request.form.get("telefono_aval", "").strip()
    direccion_aval= request.form.get("direccion_aval", "").strip()
    firma         = request.form.get("firma", "").strip()

    if not nombre_aval:    errores.append("El nombre del aval es obligatorio.")
    if not id_aval:        errores.append("El No. de identidad del aval es obligatorio.")
    if not telefono_aval:  errores.append("El teléfono del aval es obligatorio.")
    if not direccion_aval: errores.append("La dirección del aval es obligatoria.")
    if not firma:          errores.append("La firma electrónica es obligatoria.")

    if errores:
        return render_template("solicitud.html", errores=errores,
                               datos=request.form)

    # ── Cálculos financieros ───────────────────────────────────────
    tasa, interes_total, total_pagar, cuota_mensual = calcular_prestamo(monto, plazo)
    dinero_actual = ingr - egr
    puede_pagar   = (dinero_actual - cuota_mensual) > 0
    res_final     = "En Revisión" if puede_pagar else "Rechazado"

    # ── Guardar archivos ───────────────────────────────────────────
    foto_sol  = guardar_archivo("foto_dni_sol",  f"sol_{id_sol}")
    foto_aval = guardar_archivo("foto_dni_aval", f"aval_{id_aval}")

    # ── Insertar en BD ─────────────────────────────────────────────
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
            nombre_sol, id_sol, fecha_nac_str, edad,
            telefono_sol, direccion_sol, foto_sol,
            monto, plazo, tasa,
            interes_total, total_pagar, cuota_mensual,
            ingr, egr, dinero_actual,
            nombre_aval, id_aval, telefono_aval, direccion_aval,
            foto_aval, firma, res_final,
            datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        ))
        nuevo_id = cur.lastrowid

    return redirect(url_for("confirmacion", id=nuevo_id))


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
        if (request.form.get("usuario") == ADMIN_USER and
                request.form.get("password") == ADMIN_PASS):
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
if __name__ == "__main__":
    init_db()
    print("\n" + "="*60)
    print("  SISTEMA DE MICROCRÉDITOS — UNITEC")
    print("="*60)
    print("  Servidor corriendo en: http://127.0.0.1:5000")
    print("  Para que tu amigo acceda usa tu IP local:")
    print("  Busca tu IP con: ipconfig (Windows) / ifconfig (Mac/Linux)")
    print("  Ejemplo: http://192.168.1.X:5000/solicitud")
    print("-"*60)
    print("  Panel admin: http://127.0.0.1:5000/admin")
    print(f"  Usuario: {ADMIN_USER}  |  Contraseña: {ADMIN_PASS}")
    print("="*60 + "\n")
    import os
port = int(os.environ.get("PORT", 5000))
app.run(debug=False, host="0.0.0.0", port=port)
