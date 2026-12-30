# qlik-agents-kit

[English](README.md) | **Español**

Plugin de Claude Code con agentes y herramientas en Python para trabajar modelos Qlik con acceso de solo lectura: extraer apps a un JSON común, catalogarlas, compararlas y llevar un cambio de punta a punta sin que ningún agente escriba en Qlik. El kit extrae apps de **Qlik Sense en servidor** y documentos **QlikView** (`.qvw`). Los archivos `.qvf` todavía no.

El plugin es la herramienta. Tu trabajo vive en otra parte, en una **carpeta de trabajo** que tú eliges: ahí quedan `modelos/`, `cambios/` y la configuración de la carpeta. Una actualización del plugin no toca tu trabajo en esa carpeta; solo se renuevan las dos copias generadas de `.qlik-agents-kit/` (ver [Cómo corre el plugin](#cómo-corre-el-plugin)).

## Requisitos

- Windows y PowerShell.
- **Python 3.12** o superior, invocable como `python` desde PowerShell (el kit se probó con 3.12.10).
- Git for Windows: Claude Code corre los hooks del plugin con su Bash.
- **Claude Code v2.1.292** o posterior, con una cuenta de Claude.
- GitHub CLI (`gh`), con la sesión iniciada una vez con `gh auth login`. Hace falta para instalar desde GitHub y para el modo PR, que la usa para abrir el PR y leer su aprobación. En modo local, si instalaste desde una carpeta, no la necesitas.

## Instalación

**Desde GitHub.** Dentro de Claude Code, agrega el marketplace (una sola vez) e instala el plugin:

```
/plugin marketplace add RaulChihuaicura/qlik-agents-kit
/plugin install qlik-agents-kit@qlik-agents-kit
```

O en una sola línea, desde PowerShell:

```powershell
claude plugin install qlik-agents-kit --marketplace RaulChihuaicura/qlik-agents-kit
```

**Desde una carpeta.** Si te compartieron la carpeta del repo (o un zip), cópiala primero a una ruta local de `C:\`. Claude Code rechaza instalar desde una unidad de red o una ruta `\\servidor\...` ("its location is on a network drive"), así que la ruta compartida no sirve tal cual:

```powershell
claude plugin install qlik-agents-kit --marketplace C:\ruta\a\qlik-agents-kit
```

Después de instalar, reinicia Claude Code: los agentes se registran al abrir la sesión. La primera sesión después de instalar, en cualquier carpeta, tarda un poco más, porque prepara el entorno de Python de las herramientas (y lo mismo después de una actualización que cambie las dependencias). Si pip falla, lo vas a ver ahí, incluso antes de iniciar una carpeta de trabajo (ver [Cómo corre el plugin](#cómo-corre-el-plugin)).

El [checklist de instalación](docs/checklist-instalacion.md) recorre la instalación y comprueba, paso a paso, que el plugin quedó funcionando.

## Iniciar una carpeta de trabajo

Abre Claude Code en la carpeta que quieras usar (vacía o no) y corre:

```
/qlik-agents-kit:iniciar
```

Te pregunta el modo de aprobación y crea el marcador `.qlik-agents-kit/config.json`, `modelos/`, `cambios/` y un `.gitignore` sugerido. No pisa nada que ya exista: si algo estaba, lo dice. No crea ni toca un `CLAUDE.md`; si tienes uno en la carpeta, sigue siendo tuyo.

No inicia en tu carpeta de usuario, en la raíz de una unidad (`C:\`) ni dentro de otra carpeta de trabajo: el marcador marcaría todo lo que cuelga de ahí. En esos casos sale sin crear nada y te pide crear una carpeta para el kit.

Después abre **una sesión nueva** en esa carpeta. Desde ahí, cada sesión carga las reglas del kit y actúa como el `lider`.

Los comandos de las herramientas se corren siempre desde la raíz de la carpeta de trabajo: ahí escriben `modelos/` y `cambios/`, y ahí leen la configuración de la carpeta. Una terminal de PowerShell nueva arranca en tu carpeta de usuario, así que el comando que te da el `lider` empieza con `Set-Location "<carpeta de trabajo>"; `. Si corres uno a mano, entra primero a la carpeta.

### Los dos modos

- **`local`** (por omisión). Tú apruebas cada cambio en la sesión, con palabras claras, y lo aplicas en Qlik. No hace falta GitHub ni git. El `lider` no abre ramas, no commitea ni pushea.
- **`pr`**. Los cambios se aprueban en un pull request de GitHub. `iniciar` te pide el login de quien aprueba, lo deja en `config/aprobadores.json` y escribe en `.claude/settings.json` de la carpeta los permisos de [`plantillas/settings-modo-pr.json`](plantillas/settings-modo-pr.json): Claude Code se niega a hacer `git push` a `main` y te pide confirmación antes de cualquier otro `git push` y antes de `gh pr merge`, `gh pr ready`, `gh pr review`, `gh pr comment` y `gh api graphql`. Cuando aparezca la pregunta, la respuesta es tuya: un agente nunca aprueba ni mergea por su cuenta. Si la carpeta ya tenía un `.claude/settings.json`, no se toca y `iniciar` te avisa para que revises esos permisos.

### Lider a pedido

Si la carpeta también la usas para otras cosas (por ejemplo, un vault de notas), no conviene que cada sesión actúe como el `lider`. Iníciala con `/qlik-agents-kit:iniciar local a_pedido`: el marcador queda con `"lider": "a_pedido"` y la sesión arranca sin el `lider` ni las reglas del kit. Lo activas cuando lo necesitas con `/qlik-agents-kit:lider`, que puede llevar lo que quieres trabajar (`/qlik-agents-kit:lider trabajemos con ventas`). Los hooks de solo lectura protegen igual en todas las sesiones, actives o no el `lider`. Sin `a_pedido`, la carpeta queda como siempre.

Si la carpeta es un repo git, conviene instalar además el pre-commit que escanea credenciales en lo que preparas antes de cada commit (`iniciar` te da el comando con la ruta exacta). Los hooks de git no viajan con un clone: se instalan una vez en cada copia.

## Actualizar

```powershell
claude plugin update qlik-agents-kit
```

Después reinicia Claude Code. Una actualización cambia los agentes, las herramientas y las reglas para todos, porque las reglas viajan con el plugin.

No toca:

- tu carpeta de trabajo: `modelos/`, `cambios/`, el marcador `.qlik-agents-kit/config.json`, `config/aprobadores.json`, `.claude/settings.json` ni tu `CLAUDE.md`;
- el entorno de Python de las herramientas, que vive en la carpeta de datos del plugin. Solo reinstala las dependencias si cambió `requirements.txt`.

## Cómo corre el plugin

- **Al abrir cada sesión**, un hook prepara el entorno de Python de las herramientas en la carpeta de datos del plugin (`${CLAUDE_PLUGIN_DATA}/venv`). Si la sesión está dentro de una carpeta de trabajo, escribe en `.qlik-agents-kit/` dos copias generadas, `lider.md` (las instrucciones del `lider`) y `reglas.md`, con las rutas ya resueltas: el plugin vive fuera de tu carpeta y leerlo desde la sesión pediría permiso. Se reescriben en cada sesión (solo si cambiaron) y no se editan. El hook deja además `.qlik-agents-kit/.gitignore` con esas dos copias, así que git las ignora aunque tu carpeta no use el `.gitignore` sugerido; `config.json` sí se commitea. Además le entrega el contexto: la línea `qlik-agents-kit: hooks activos` con la versión del kit, el modo de aprobación, las rutas y las [reglas del kit](reglas.md). En una carpeta [a pedido](#lider-a-pedido) el contexto no trae el `lider` ni las reglas, solo dice que se activan con `/qlik-agents-kit:lider`; las copias se escriben igual. Si algo falla (sin internet, pip con error), la sesión arranca igual y el contexto dice qué faltó; la sesión siguiente reintenta.
- **El `lider` comprueba esa línea antes de trabajar.** Si falta, se niega y explica por qué: una política de tu organización desactiva los hooks de plugin, el plugin está desactivado, o la sesión no está en una carpeta de trabajo.
- **Hook de solo lectura.** Antes de cada escritura y de cada comando, un hook bloquea escribir, borrar, mover o copiar un `.qvw` o un `.qvf`, en cualquier carpeta. Dentro de una carpeta de trabajo bloquea además el contenido y los comandos que nombran un método de escritura de la API de Qlik, y los comandos `gh` que registrarían una aprobación. Dentro de una carpeta de trabajo falla cerrado: si no puede correr, bloquea.
- **Ese hook no es un sandbox.** Es una lista de verbos y de métodos prohibidos. Un intérprete que escribe o borra por su cuenta (por ejemplo, `python -c` con `os.remove` sobre un `.qvw`) no nombra nada de la lista y no lo atrapa. La garantía real es otra: las escrituras en Qlik las haces tú a mano, y el código del kit solo lee.

### Correr una herramienta a mano

Todas las herramientas se invocan con el Python del entorno del plugin, desde la raíz de la carpeta de trabajo:

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.<modulo>
```

En tu PowerShell esa variable no existe por sí sola. La ruta te la da la sesión (pregúntale "¿cuál es la ruta de CLAUDE_PLUGIN_DATA?"), y la defines una vez por terminal, con barras normales:

```powershell
$CLAUDE_PLUGIN_DATA = "<la ruta que te dio la sesión>"
```

Con eso, los comandos de este README se pegan tal cual. Cuando el `lider` te da un comando para correr, ya viene con la ruta escrita entera.

## Uso de las herramientas

### Extraer una app de Qlik Sense

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.extraer_sense "<GUID de la app o URL del hub>" --salida modelos\<nombre-del-modelo>
```

- Acepta el GUID solo o la URL de la app o de una de sus hojas.
- Usa el servidor de `.qlik-agents-kit/config.json` de tu carpeta de trabajo (se fija con `iniciar --servidor`) o, si no hay, el `servidor_sense` de `config/kit.json` del plugin (se copia de `config/kit.ejemplo.json`; el kit no trae ningún servidor propio), y tu usuario de Windows (`DOMINIO\usuario`). El de la carpeta manda sobre el del plugin. Se cambian en la corrida con `--servidor` y `--usuario`.
- La contraseña se pide en un aviso oculto. Con `--guardar-clave` queda en el Administrador de credenciales de Windows y las corridas siguientes no la piden. Nunca la pases por la línea de comandos ni la escribas en un archivo. Por eso esta extracción la corres tú, en una terminal propia, y no un agente.
- Escribe `extraccion.json` en la carpeta de salida. Antes de escribir redacta las credenciales y vuelve a escanear: si todavía queda algo que parece una credencial, no escribe el archivo y nombra los campos.
- Imprime la cobertura (hojas, objetos leídos, con error, huérfanos, ids ambiguos), las redacciones y la cantidad de objetos por tipo (`qType`).
- **Modelo de datos.** Las tablas, campos y llaves salen de una sesión aparte, con datos, que solo pide la estructura: abre la app y llama `GetTablesAndKeys`, nada más, y copia la respuesta por una lista blanca de claves, así que ningún valor de datos llega al inventario. Es la única excepción a la regla de abrir siempre sin datos (ver las [reglas del kit](reglas.md)). Con `--sin-modelo` no se abre esa sesión y `modelo_datos` queda vacío. Si la sesión falla (sin permiso, app pesada, tiempo agotado), la extracción termina igual y deja escrita la razón.
- **Linaje y conexiones.** Las lecturas salen de `GetLineage`. Las escrituras también, porque `GetLineage` trae cada `STORE` que se ejecutó en la última recarga con la sentencia completa. Si el linaje no trae ninguna, salen de los `STORE` del script, y `linaje.origen.escribe` dice de cuál de las dos fuentes salieron. De las conexiones de la QRS solo se guardan las que el script nombra en una referencia `lib://` (si la QRS no devuelve ese nombre, queda con tipo `desconocido`), y el `connectionstring` únicamente en las de tipo carpeta, que es una ruta. Una fuente web se guarda reducida a esquema y host.
- No lee los marcadores ni las instantáneas, porque guardan selecciones y datos: solo se cuentan en `cobertura.objetos_excluidos`. Tampoco guarda páginas de datos de los hipercubos.

### Recorrido de inventario de un modelo

Cada modelo vive en `modelos/<nombre-del-modelo>/`, siempre con la extracción de la app **publicada**. El recorrido completo:

1. Copiar la plantilla de ficha del plugin (`plantillas/ficha.md`) a `modelos/<nombre-del-modelo>/ficha.md` y llenar plataforma, app publicada, copia de trabajo, dueño técnico y área de negocio. `tipo_modelo` queda vacío hasta que alguien lo confirme.
2. Extraer la app publicada con `extraer_sense` (arriba) o `extraer_qlikview` (abajo) hacia esa carpeta, y revisar lo que imprime: 0 objetos con error y 0 huérfanos es lo esperado. Si hay errores o huérfanos, se miran antes de seguir.
3. Generar el catálogo con `generar_catalogo`.
4. Escanear los archivos de la carpeta (debe salir 0) y poner la fecha en `ultima_extraccion`. PowerShell no expande `*` para el escáner, así que se le pasan los archivos con `Get-ChildItem`:
   ```powershell
   & "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.escanear_credenciales (Get-ChildItem modelos\<nombre-del-modelo> -File).FullName
   ```
5. En modo PR, commit en una rama `inventario/<nombre-del-modelo>` (nunca en `main`) y pull request contra `main`, que aprueba el aprobador de `config/aprobadores.json`. En modo local el inventario queda cerrado ahí.

### Extraer un documento QlikView

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.extraer_qlikview "<ruta del .qvw>" --salida modelos\<nombre-del-modelo>
```

- Lee el `.qvw` y su `.qvw.log` con lectura binaria. No abre QlikView y no escribe nada junto al `.qvw`: `--salida` no puede ser la carpeta del documento ni ninguna subcarpeta de ella.
- Entrega hojas, objetos, expresiones, variables, linaje de fuentes y las tablas que el script guarda con `STORE`. No entrega campos ni llaves: el log no los trae.
- De una variable nunca se guarda el valor que dejó la recarga. `<ShownValue>` no se lee nunca, y `<RawValue>`, que en una variable creada con `LET` también es el resultado de la última recarga, se descarta cuando el script trae la asignación. La definición sale del texto del script: la última asignación `LET` o `SET` de esa variable, con `origen_definicion` en `script-let` o `script-set`. Si el script no la asigna, la regla falla cerrado: la variable queda `sin dato`, con la definición en null, cuando el script tiene `$(Include=` o `$(Must_Include=` (la asignación pudo quedar en el archivo incluido), cuando asigna algún nombre armado con `$(...)` (`LET v$(i) = ...`), o cuando nombra a la variable en cualquier parte (la de un `FOR` o un `FOR EACH`, o una asignación que el lector no reconoce). Solo si no pasa nada de eso la variable es de la interfaz y conserva su `<RawValue>` (`interfaz`). En Qlik Sense decide `qIsScriptCreated`: sin él es `interfaz`, con él es `sin dato`. El extractor imprime cuántas variables quedaron de cada origen y el catálogo lo muestra en la columna `Origen`.
- Imprime el linaje, las tablas guardadas y los datos que no se pudieron obtener, cada uno con su razón.
- **Límite conocido: rutas con letra de unidad en el linaje.** Las rutas absolutas que trae el documento (`e:\modelos qlikview\qvd\...`) son rutas locales del servidor que recargó el `.qvw`, no del equipo de quien extrae, así que se guardan tal cual y no se traducen a UNC. Traducirlas exige el mapa de unidades del servidor. Las rutas relativas sí quedan en UNC: se resuelven contra la carpeta del `.qvw`.
- **Límite conocido: `DIRECTORY`.** Una ruta relativa se resuelve siempre contra la carpeta del documento. Si el script cambia esa base con `DIRECTORY`, las rutas relativas que vienen después quedan resueltas contra la carpeta equivocada.

### Generar el catálogo

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.generar_catalogo modelos\<nombre-del-modelo>
```

Lee `extraccion.json` de esa carpeta y escribe al lado `script.qvs`, `catalogo-medidas.md`, `catalogo-por-hoja.md`, `modelo-datos.md` y `linaje.md`. No se conecta a Qlik.

### Cruzar campos

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.cruzar_campos modelos\<nombre-del-modelo>
```

Lee `extraccion.json` y cuenta los campos sin uso, los campos llave y las referencias `[nombre]` que no existen en el modelo. Solo trae nombres y ubicaciones, nunca el texto de una expresión. En un `.qvw` no aplica, porque no hay campos, y lo dice.

### Comparar dos extracciones

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.comparar <antes>\extraccion.json <despues>\extraccion.json -o comparacion.md
```

Compara script, variables, medidas maestras, objetos, modelo de datos y linaje de dos extracciones de la misma app. Sin `-o`, imprime el Markdown en la consola.

### Escanear credenciales

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.escanear_credenciales                 # todos los archivos que git versiona
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.escanear_credenciales --staged        # lo preparado para el commit (lo usa el pre-commit)
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.escanear_credenciales <archivo> ...   # archivos puntuales, versionados o no
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.escanear_credenciales --autotest
```

- Sale con `0` si no encuentra nada, `1` si encuentra algo y `2` si no pudo leer un archivo. Sin argumentos ni `--staged` necesita que la carpeta sea un repo git.
- Cada hallazgo sale como `<ruta>:<línea> <regla>`. Un `.json` se escanea por sus valores, no por su texto, y el hallazgo sale como `<ruta>:<camino en el JSON> credencial`. Nunca imprime el valor.
- Busca contraseñas y usuarios en cadenas de conexión, URLs con usuario y clave, tokens `Bearer`, encabezados `Authorization` y parámetros como `api_key` o `access_token`. En la carpeta `cambios/` además bloquea listas de identificadores, salvo en la extracción de la copia de trabajo (`cambios/NNN-*/extraccion-<lado>/`), que trae el script tal cual, igual que `modelos/`.
- **Límite conocido:** si el valor de una contraseña lleva una comilla simple (por ejemplo, la contraseña `it's fine`), la redacción puede dejar visible la parte que sigue a la comilla. Revisa a mano cualquier cadena de conexión con contraseñas que tengan comillas.

### Validar un script de carga

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.validar_script cambios\<NNN-modelo-cambio>\bloque.qvs
```

- Busca dos clases de error que cortan la recarga y se ven sin los datos: SQL escrito dentro de un `LOAD` (`HAVING`, `Count(*)`, `IS NULL`, `BETWEEN`, `CASE WHEN`, `IN (...)`, `LIMIT`) y bloques `IF`, `FOR`, `SUB`, `DO` o `SWITCH` sin cerrar. Marca además un `ErrorMode = 0` que el script deja puesto, porque desde ahí la recarga ignora cualquier falla.
- Sale con `0` si no encuentra nada, `1` si encuentra algo y `2` si no pudo leer un archivo. Cada hallazgo sale como `<ruta>:<línea> <regla>: <qué usar>`, y al final dice cuántos `LOAD` revisó.
- No marca lo que va en un `SQL SELECT`, en un comentario, entre comillas o corchetes, ni en una tabla `Inline`.
- **Límites conocidos:** no reemplaza una recarga. No comprueba que existan los campos ni las tablas, ni revisa paréntesis, comas o `;` faltantes. Un fragmento sin la palabra `LOAD` no se revisa por SQL, y no expande `$(...)` ni `$(Include=...)`.

### Validar expresiones de front

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.validar_expresiones cambios\<NNN-modelo-cambio>\propuesta.md --modelo modelos\<nombre-del-modelo>
```

- De una `propuesta.md` revisa los bloques ```` ```qlik ```` de `## Cambios de front`. De un `extraccion.json` revisa las expresiones de objetos, medidas maestras y variables: sirve para auditar una app completa.
- Busca agregaciones anidadas sin `Aggr()` ni `TOTAL`, dimensiones de `Aggr()` que no son un campo, `TOTAL` fuera de una agregación, comas de un set analysis dentro del parámetro de una variable, comillas y paréntesis sin par, SQL, y `RoundUp` o `RoundDown`, que en Qlik son `Ceil` y `Floor`.
- Con `--modelo` busca además campos y variables que no existen, y salta las expresiones que la app publicada ya traía. Acepta los campos de `bloque.qvs` y lo que la propuesta declara como `Variable nueva:`, `Medida maestra nueva:` o `Dimensión maestra nueva:`. Un `extraccion.json` trae sus propios campos, así que ahí `--modelo` solo sirve para revisar lo que cambió.
- Sale con `0`, `1` o `2` igual que el anterior, y nunca imprime la expresión.
- **Límites conocidos:** no evalúa nada en Qlik, así que no dice si la cifra está bien: eso lo cubren los ítems 14 a 17 del `revisor` y las cifras de control. No mira qué contiene una variable expandida con `$(...)`. En una propuesta, un paréntesis o una comilla sin par sale como aviso y no como hallazgo, porque puede ser un fragmento.

## Cómo se trabaja con los agentes

La sesión de Claude Code abierta en una carpeta de trabajo actúa como el `lider` (en una carpeta a pedido, desde que escribes `/qlik-agents-kit:lider`): las reglas del kit, que llegan con el plugin al abrir la sesión, lo exigen. Se le habla en lenguaje natural. Los agentes se cargan al abrir la sesión: después de instalar o actualizar el plugin, reinicia Claude Code.

### Inventario de un modelo

- "Trabajemos con <nombre del modelo>" y, si no hay ficha, el GUID, la URL de la app o la ruta del `.qvw`: el `lider` deduce la plataforma y pregunta lo que falte.
- "Extrae el modelo": en Qlik Sense te da el comando para que lo corras tú, porque pide contraseña. En QlikView lo corre el `extractor`.
- "Confirma el tipo de modelo como <tipo>": queda anotado quién lo confirmó.
- En modo PR, el `lider` trabaja el inventario en una rama `inventario/<slug>` que abre desde un `main` actualizado.
- "Cierra el inventario": se escanean los archivos y, con tu confirmación del inventario, el `lider` escribe `ultima_extraccion` en la ficha con la fecha de hoy y la valida con `herramientas.ficha`. En modo PR, después prepara el PR chico.

### Un cambio

En los dos modos:

- "Quiero un cambio en <modelo>: <qué necesitas>": el `lider` crea la carpeta del cambio, te entrevista, el `analista` lee el script, el `verificador` mide los supuestos, el `redactor-cambio` escribe `propuesta.md` y `bloque.qvs`, el `lider` escanea los dos y valida la sintaxis del bloque y de las expresiones de front, y el `revisor` corre el checklist.
- Si el bloque crea o une tablas, el `redactor-cambio` le agrega trazas: cuántas filas quedaron, si un `Left Join` duplicó y si faltó una fuente opcional. Se leen en el log de la recarga, avisan y no la detienen. Dejan en la app hasta tres variables, `vTrazaFilas`, `vTrazaAntes` y `vTrazaErrores`.
- El `analista` busca, y el `redactor-cambio` evita, cuatro trampas que no dan error al recargar: tablas que se unen solas por tener los mismos campos, `Not Exists` que descarta filas sin avisar, llaves con `AutoNumber` usadas entre recargas y el mismo QVD leído varias veces.
- El `revisor` corre el checklist antes de aprobar, y `cambio avanzar … aprobado` no pasa con un ítem en `FALLA` ni con el veredicto `NO APLICAR`. Un supuesto refutado que aceptaste como limitación va en `## Limitaciones conocidas` de la propuesta, y el `revisor` lo marca `PASA CON LIMITACIÓN`.
- "Ya apliqué el cambio en mi copia y recargué": solo tú lo dices. Antes de avanzar, el `lider` te pide una cifra de la parte nueva (la fila, la rama o el campo que agrega el cambio), porque las cifras de lo que no cambió no prueban que lo nuevo quedó puesto. Después pide la reextracción de la copia de trabajo, que corres tú en una terminal de PowerShell, y la compara.
- Si en Claude Code tienes un servidor MCP llamado `qlik-consulta`, el `lider` lee él mismo las cifras de control en la copia de trabajo y tú confirmas una contra tu pantalla. Es opcional y no viene con el kit. A diferencia de las herramientas del kit, ese servidor abre la app con sus datos, y lo que lee entra a la conversación: cada app la habilitas tú.
- "Confirmo las cifras en el front": cierra la verificación.
- "Ya publiqué": solo tú lo dices, y el `lider` te pide la reextracción de la app publicada con el comando exacto, lanza al `extractor` y después al `documentador`, que escribe `ultima_extraccion`, `observaciones.md` y `## Reextracción publicada`.

**En modo local**, la aprobación es tuya: "apruebo la propuesta" lleva el cambio a `aprobado`, y el Historial anota quién lo confirmó. No hay ramas, commits, push ni PR. Si usas git en la carpeta, los commits los haces tú.

**En modo PR:**

- El `lider` abre la rama `cambio/NNN-<modelo>-<cambio>` desde un `main` actualizado (con `git switch -c cambio/...`) y crea ahí la carpeta del cambio. Nunca commitea ni pushea estando en `main`.
- "Sube la rama y abre el PR": solo lo hace si se lo pides, y el PR queda con su número en la propuesta. Se abre **como borrador**, porque se mergea recién al final del ciclo, y GitHub no deja mergear un borrador. El PR es el que aprueba el aprobador de `config/aprobadores.json`, a mano en GitHub, con un comentario que diga exactamente `Aprobado <sha>`, sin punto ni texto extra. Si el comentario no vale, `cambio aprobacion` dice por qué. Ningún agente escribe un comentario `Aprobado` ni aprueba un PR, y un hook bloquea los comandos `gh` que lo harían.
- La numeración `NNN` sale de las carpetas de `cambios/` en tu rama, así que dos ramas abiertas en paralelo pueden sacar el mismo número. El que mergea segundo renumera su carpeta (y su rama) antes del merge.
- "Haz el merge": hay dos aprobaciones. La primera es la del bloque, al pasar a `aprobado`, y su sha queda en el Historial de la propuesta. Cada estado siguiente se commitea en la rama y mueve el último commit del PR, así que después de `archivado` el aprobador aprueba de nuevo ese último commit. El `lider` vuelve a correr `herramientas.cambio aprobacion <pr> --cambio cambios\<NNN-modelo-cambio>`, que exige un PR abierto contra `main`, que toque la carpeta del cambio y con la aprobación sobre su último commit. Si sale con 0 y tú se lo pides, pasa el PR a listo con `gh pr ready` y hace el merge.

## Agentes

| Agente | Rol | Escribe | Modelo |
|---|---|---|---|
| `lider` | Identifica plataforma y modelo, decide el paso, conversa, se detiene en cada puerta | La línea `PR:` del cambio; el estado solo con `cambio avanzar`. De la ficha, lo que la persona confirma y `ultima_extraccion` al cerrar un inventario | la sesión |
| `extractor` | Corre el extractor de la plataforma, el escaneo y el generador; reporta cobertura | `modelos/<slug>/` o `cambios/NNN/extraccion-*` | haiku |
| `analista` | Lee el script sobre un eje (modelo de datos, cifras, rendimiento...) | Nada; devuelve hallazgos | opus en modelo de datos y cifras, sonnet en el resto |
| `redactor-cambio` | Escribe `propuesta.md` y `bloque.qvs` | Esos dos archivos | opus |
| `verificador` | Mide supuestos contra los QVD con `qvd.py` | `supuestos.md` | haiku |
| `revisor` | Revisa el bloque antes de aprobar y la reextracción contra la propuesta después | `verificacion.md` | sonnet |
| `documentador` | Al archivar, sobre la reextracción ya hecha, regenera el catálogo y actualiza `ultima_extraccion`, `observaciones.md` y `verificacion.md` | `modelos/<slug>/` | sonnet |

Los subagentes vienen con el plugin y se lanzan con el prefijo, como `qlik-agents-kit:extractor`. El modelo de cada uno lo fija el `lider` en la llamada, no el archivo del agente. Ningún agente escribe en Qlik: `bloque.qvs` lo aplica una persona.

## Reglas

Las reglas de uso están en [reglas.md](reglas.md) y llegan a cada sesión con el plugin. En modo PR, nada llega a `main` sin aprobación registrada en el PR.

Para desarrollar el plugin, [CLAUDE.md](CLAUDE.md) es la guía de este repo.

## Licencia

[MIT](LICENSE).
