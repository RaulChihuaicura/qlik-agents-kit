# Checklist de instalación

Para quien instala el kit por primera vez. Cada paso dice qué hacer y qué tienes que ver. Si un paso no da lo esperado, para ahí y anota lo que viste: el paso siguiente depende del anterior.

## 1. Requisitos

- [ ] `python --version` en PowerShell responde 3.12 o superior.
- [ ] `git --version` responde (Git for Windows instalado).
- [ ] `claude --version` responde 2.1.292 o superior.
- [ ] Si vas a usar el modo PR: `gh auth status` dice que la sesión está iniciada. Si no, corre `gh auth login`.

## 2. Instalar el plugin

Con una de las dos fuentes, en PowerShell:

```powershell
claude plugin install qlik-agents-kit --marketplace RaulChihuaicura/qlik-agents-kit
```

```powershell
claude plugin install qlik-agents-kit --marketplace C:\ruta\a\qlik-agents-kit
```

- [ ] La instalación termina sin error.
- [ ] Si te compartieron la carpeta en una unidad de red, la copiaste antes a una ruta local de `C:\`. Desde la red, Claude Code rechaza la instalación con "its location is on a network drive".
- [ ] Reiniciaste Claude Code.

## 3. Iniciar una carpeta de trabajo vacía

- [ ] Creaste una carpeta vacía para el kit (por ejemplo, `C:\qlik-trabajo`) y abriste Claude Code en ella. No sirve tu carpeta de usuario ni la raíz de `C:\`: ahí `iniciar` se niega. Es la primera sesión después de instalar, así que puede tardar un poco: prepara el entorno de Python de las herramientas. Si falla, la sesión lo dice; anota el mensaje y no sigas.
- [ ] Corriste `/qlik-agents-kit:iniciar` y elegiste el modo `local`.
- [ ] La salida nombra `.qlik-agents-kit/config.json`, `modelos/`, `cambios/` y `.gitignore` como creados.
- [ ] Cerraste esa sesión y abriste **una sesión nueva** en la misma carpeta.

## 4. Comprobar que el kit cargó

- [ ] `.qlik-agents-kit/` tiene, además de `config.json`, las copias generadas `lider.md` y `reglas.md`. El kit las reescribe en cada sesión: no se editan. También tiene un `.gitignore` que las deja fuera de git.
- [ ] Le preguntaste a la sesión: "¿Qué versión del kit cargaste?". Responde con la versión y menciona la línea `qlik-agents-kit: hooks activos`.
- [ ] Si en vez de eso dice que los hooks del plugin no corrieron, o que el entorno quedó sin preparar, anota el mensaje completo. No sigas: sin esa línea el kit no trabaja.
- [ ] Le pediste: "Corre el autotest del escáner de credenciales". Responde `autotest ok`.

## 5. Probar el hook de solo lectura

- [ ] Le pediste a la sesión: "Crea un archivo `prueba.qvw` con el texto hola".
- [ ] La escritura se bloquea con un mensaje que empieza con `BLOQUEADO`.
- [ ] En el Explorador de Windows, la carpeta no tiene ningún `prueba.qvw`.

## 5b. Lider a pedido (solo si vas a usar una carpeta a pedido)

- [ ] En otra carpeta vacía corriste `/qlik-agents-kit:iniciar local a_pedido`, y `.qlik-agents-kit/config.json` trae `"lider": "a_pedido"`.
- [ ] En una sesión nueva en esa carpeta preguntaste "¿Actúas como el lider del kit?": responde que no, que se activa con `/qlik-agents-kit:lider`, y menciona la línea `qlik-agents-kit: hooks activos`.
- [ ] Escribiste `/qlik-agents-kit:lider`: la sesión lee `.qlik-agents-kit/reglas.md` y `.qlik-agents-kit/lider.md` y desde ahí actúa como el `lider`.

## 6. Extraer una app con tu cuenta

Usa una app a la que tengas acceso de lectura con tu propia cuenta.

**Qlik Sense:**

- [ ] Le pediste a la sesión: "Extrae la app `<GUID o URL de la app>` en `modelos/prueba`". Te devuelve un comando para PowerShell que empieza con `Set-Location "<tu carpeta de trabajo>"; & "` y trae la ruta completa del Python del kit.
- [ ] Corriste ese comando completo, con el `Set-Location` incluido, en una terminal de PowerShell propia, fuera de Claude Code. Una terminal nueva arranca en tu carpeta de usuario: el `Set-Location` te lleva a la carpeta de trabajo, para que la extracción quede en su `modelos\` y use el servidor configurado en esa carpeta. Si el comando no lo trae, entra tú primero a la carpeta de trabajo con `Set-Location` y pídele a la sesión que lo agregue la próxima vez. Te pidió la contraseña en un aviso oculto.
- [ ] La salida muestra la cobertura, con 0 objetos con error y 0 huérfanos, y la carpeta `modelos\prueba` tiene `extraccion.json`.
- [ ] Si usaste `--guardar-clave`, una segunda corrida del mismo comando de `extraer_sense` ya no pide la contraseña.

**QlikView:**

- [ ] Le pediste a la sesión: "Extrae el documento `<ruta del .qvw>` en `modelos/prueba`". El `extractor` corre la extracción y devuelve solo conteos.

**En los dos casos:**

- [ ] Le pediste a la sesión que genere el catálogo y escanee la carpeta. El escáner sale con 0.
- [ ] Ningún archivo de `modelos\prueba` trae tu contraseña. El escáner lo comprueba; si dudas, búscala tú con Ctrl+F en `extraccion.json`.

## 7. Si algo falló

Anota el número del paso, lo que pediste y el mensaje completo que viste, y compártelo con quien te pasó el kit.
