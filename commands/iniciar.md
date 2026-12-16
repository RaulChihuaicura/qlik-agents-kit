---
description: Crea la carpeta de trabajo del kit Qlik en la carpeta actual, sin pisar nada
argument-hint: "[local|pr] [a_pedido]"
---

Prepara la carpeta actual como carpeta de trabajo del kit Qlik.

1. Si no vino el modo en los argumentos, pregunta en una sola pregunta corta y propone `local` por omisión:
   - `local`: tú apruebas los cambios y los aplicas; no hace falta GitHub.
   - `pr`: los cambios se aprueban en un pull request de GitHub por quien tú indiques.
2. Si el modo es `pr`, pide además el login de GitHub de quien aprueba (uno o varios).
3. Corre, una `--aprobador` por cada login y sin ellas en modo `local` (agrega `--servidor HOST` solo si te lo dieron, y `--lider a_pedido` solo si los argumentos traen `a_pedido`; si no vino, no preguntes por el lider: el equipo usa el de siempre):

```
"${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.iniciar --modo <modo> --aprobador <login>
```

4. Muestra la salida tal cual, sin resumirla. Si se negó (carpeta de usuario, raíz de una unidad o dentro de otra carpeta de trabajo), no lo reintentes en otra carpeta por tu cuenta: dile a la persona que cree una carpeta para el kit y abra ahí la sesión.
5. Cierra diciendo que abra una sesión nueva en esta carpeta para que el kit cargue sus reglas. Si fue `a_pedido`, agrega que en esta carpeta la sesión no actúa como el `lider` por su cuenta: se activa escribiendo `/qlik-agents-kit:lider`, y los hooks de solo lectura protegen igual.
