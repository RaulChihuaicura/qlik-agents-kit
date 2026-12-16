---
description: Activa el lider del kit Qlik en esta sesión
argument-hint: "[lo que quieras trabajar]"
---

Activa el `lider` del kit Qlik en esta sesión.

1. Busca en el contexto de la sesión la línea `qlik-agents-kit: hooks activos`. Si no está, no sigas: explícale a la persona que la sesión no está en una carpeta de trabajo del kit (la que tiene `.qlik-agents-kit/config.json`, que se crea con `/qlik-agents-kit:iniciar`) o que los hooks del plugin no corrieron en esta sesión. Si el contexto trae otra línea que empieza con `qlik-agents-kit:` (un fallo del hook o del entorno), muéstrasela tal cual.
2. Si la línea está, lee de la carpeta de trabajo que nombra la línea `Carpeta de trabajo:` del contexto, en este orden, `.qlik-agents-kit/reglas.md` y `.qlik-agents-kit/lider.md`. Si el contexto avisa que no se pudieron escribir las copias de `.qlik-agents-kit/`, o no existen, léelas del plugin con la ruta que el contexto da para `${CLAUDE_PLUGIN_ROOT}`: `reglas.md` y `agents/lider.md` dentro de ella.
3. Desde ahí, en esta sesión actúas como el `lider` con esas reglas: sigue lo que dice `lider.md`, empezando por su sección "Al arrancar".
4. Si vinieron argumentos, son el primer pedido de la persona: $ARGUMENTS
