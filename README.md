# Sistema de Microcréditos

Aplicación web para solicitar y gestionar microcréditos para jóvenes emprendedores de 18 a 35 años. Proyecto de clase en UNITEC.

![Pantalla del sistema de microcréditos](docs/captura.png)

## Qué hace

**Para quien solicita**
- Formulario de solicitud con datos personales, monto (L. 3,000 a L. 50,000) y plazo (1 a 24 meses).
- Cálculo de cuota en vivo: tasa fija mensual de 5.75 % hasta L. 10,000 y 8.75 % por encima.
- Vista previa antes de enviar y contrato generado en PDF para descargar.
- Consulta del estado de la solicitud con el número de identidad.

**Para el administrador**
- Inicio de sesión protegido y panel con todas las solicitudes.
- Expediente completo de cada solicitud, con documentos adjuntos.
- Aprobar o rechazar solicitudes.

## Tecnologías

Python, Flask, SQLite, plantillas Jinja2, ReportLab (PDF) y Gunicorn para despliegue.

## Cómo correrlo

```
pip install -r requirements.txt
cp .env.example .env    # y pon tus valores en .env
python app.py
```

La clave de sesión y el usuario y la contraseña del administrador se leen de variables de entorno (`SECRET_KEY`, `ADMIN_USER`, `ADMIN_PASS`), nunca del código. En local puedes exportarlas en la terminal o, si instalas `python-dotenv`, ponerlas en un archivo `.env`. En la nube (Railway u otro), defínelas en las variables del servicio. Si `ADMIN_PASS` no está definida, el panel de administrador queda cerrado.

Luego abre http://localhost:5000. La base de datos se crea sola al arrancar.

## Estructura

```
app.py          Rutas, lógica del préstamo, base de datos y PDF
templates/      Páginas (inicio, solicitud, previa, consulta y panel admin)
Procfile        Arranque con Gunicorn en la nube
```
