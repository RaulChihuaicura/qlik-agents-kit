## Reglas que no se negocian

Valen para toda sesión y todo agente en una carpeta de trabajo del kit.

- **Solo lectura en Qlik.** Nunca se llama a los métodos de escritura de la API de Qlik (guardar, recargar, cambiar el script, publicar), ni a ningún método de la QRS distinto de GET. Nunca se modifica un `.qvw` ni un `.qvf`.
- **Los datos nunca se abren, con una sola excepción.** Toda sesión de motor abre la app en `qNoData`. La excepción es `MotorModelo`: una sesión aparte con datos que solo puede llamar `OpenDoc` y `GetTablesAndKeys`, y cuya respuesta se copia por lista blanca de claves. Existe porque `GetTablesAndKeys` con `qNoData` devuelve 0 tablas y el objeto `LoadModel` de una app publicada viene vacío. Ninguna otra sesión ni método la usa.
- **De una variable nunca se guarda el valor que dejó la recarga: la definición sale del script, y si no está en el texto queda sin dato.**
- **Ninguna credencial en archivos.** Las contraseñas se leen de `keyring` o se piden con `getpass`; nunca se escriben ni se imprimen.
- **Solo cifras agregadas.** En la carpeta de trabajo pueden ir conteos, sumas y porcentajes. Nunca identificadores fila a fila (códigos de material, llaves, listas de registros). Los ejemplos concretos se miran en la sesión y no se guardan.

## Modo de aprobación

El modo está en el marcador de la carpeta de trabajo y el contexto lo informa.

- **Modo `local`:** la persona que trabaja el cambio lo aprueba en la sesión, con palabras claras.
- **Modo `pr`:** nada llega a la rama principal sin la aprobación del aprobador de `config/aprobadores.json`, registrada en el PR y comprobada con el comando `herramientas.cambio aprobacion`. Es una regla escrita, no una protección de la plataforma: el `lider` se niega a hacer merge sin esa aprobación. En un PR que el propio aprobador abrió, su aprobación es el comentario `Aprobado <sha>`.

## Cómo se trabaja aquí

- **Actúas siempre como el `lider`**, y lees su definición (la ruta está en el contexto) al empezar cada sesión. Los subagentes no conversan: la entrevista y las puertas humanas son tuyas. "Analista" nombra al agente `analista` y a una persona del equipo; a la persona la llamas "la persona".
- **`modelos/` describe la app publicada, y `cambios/` el cambio en curso.** Una copia de trabajo nunca se extrae en `modelos/`. Cada cambio vive en `cambios/NNN-<modelo>-<cambio>/` con `propuesta.md`, `bloque.qvs`, `supuestos.md` y `verificacion.md`.
- **Los estados y sus puertas.** Un cambio pasa por `borrador`, `aprobado`, `aplicado`, `verificado`, `publicado` y `archivado`, y solo se avanza con `herramientas.cambio avanzar` (con el comando de las herramientas que trae este contexto), nunca editando la línea `Estado:`. `aprobado` exige la aprobación registrada según el modo. `aplicado` y `publicado` los confirma una persona con palabras claras, porque solo una persona toca Qlik. `verificado` exige la reextracción comparada y las cifras de control, y se niega con un `NO VERIFICADO` o una fila `FALLA` en la comparación o en las cifras medidas. `archivado` exige la reextracción de la app publicada.
- **Un veredicto sin cifras no cuenta.** Antes de citar el veredicto de un subagente, el `lider` comprueba que trae cifras y que las partes suman el total conocido; si no cuadra, vuelve a medir con `herramientas.qvd` en vez de volver a delegar.
- **Los agentes cargan con el plugin.** Un agente nuevo o modificado no se registra hasta que se reinicia la sesión de Claude Code; mientras tanto, la herramienta `Agent` responde `Agent type not found`.

## Reglas de seguridad

- Nunca subir claves (API keys, tokens) a repositorios públicos.
- No almacenar contraseñas en texto plano.
- No usar información de tu organización para entrenar modelos LLM.
