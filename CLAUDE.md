# qlik-agents-kit: reglas para desarrollar el plugin

Este repo es la herramienta del kit Qlik y no es una carpeta de trabajo: aquí no se extraen modelos, no hay `modelos/` ni `cambios/` y no entra ningún dato de quien lo usa. El servidor de Qlik Sense de cada instalación va en `config/kit.json`, que está en `.gitignore`; el repo solo trae `config/kit.ejemplo.json`. Este archivo no viaja a quienes instalan el plugin.

- **Términos prohibidos en 0 antes de cada versión.** La lista vive en la carpeta de trabajo y nunca entra a este repo: `python <carpeta de trabajo>/scripts/terminos_prohibidos.py <raíz de este repo>` tiene que salir con 0.
- **La `version` de `plugin.json` sube en cada PR que cambia comportamiento.** Un PR que solo toca pruebas o documentación no la mueve.
- **Pruebas y escaneo con el `.venv` de desarrollo:** `.venv/Scripts/python -m pytest` y `.venv/Scripts/python -m herramientas.escanear_credenciales`, los dos en 0 antes de cada commit.
- **Ejemplos ficticios.** Un ejemplo en un agente, una prueba o el README usa datos inventados (`qs.ejemplo.test`, `10.0.0.1`, `servidor-qlik`, `aprobador-ejemplo`) que enseñen lo mismo que el caso real.
- **Qlik es de solo lectura.** Ninguna herramienta escribe un `.qvw` o un `.qvf`, recarga ni publica.
