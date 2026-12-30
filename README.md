# qlik-agents-kit

**English** | [Español](README.es.md)

A Claude Code plugin with agents and Python tools for working on Qlik models with read-only access: extract apps to a common JSON format, catalog them, compare them and take a change from start to finish without any agent writing to Qlik. The kit extracts **Qlik Sense server** apps and **QlikView** documents (`.qvw`). `.qvf` files are not supported yet.

The plugin is the tool. Your work lives somewhere else, in a **work folder** you choose: that is where `modelos/`, `cambios/` and the folder's configuration are kept. Updating the plugin does not touch your work in that folder; it only refreshes the two generated copies in `.qlik-agents-kit/` (see [How the plugin runs](#how-the-plugin-runs)).

> **Language.** The kit itself is in Spanish: the agents' instructions, the rules, the tools' messages and the files they generate. Commands, file names, statuses and section titles therefore appear here exactly as the kit uses them, in Spanish.

## Requirements

- Windows and PowerShell.
- **Python 3.12** or later, callable as `python` from PowerShell (the kit was tested with 3.12.10).
- Git for Windows: Claude Code runs the plugin's hooks with its Bash.
- **Claude Code v2.1.292** or later, with a Claude account.
- GitHub CLI (`gh`), signed in once with `gh auth login`. You need it to install from GitHub and for PR mode, which uses it to open the PR and read its approval. In local mode, if you installed from a folder, you don't need it.

## Installation

**From GitHub.** Inside Claude Code, add the marketplace (only once) and install the plugin:

```
/plugin marketplace add RaulChihuaicura/qlik-agents-kit
/plugin install qlik-agents-kit@qlik-agents-kit
```

Or in a single line, from PowerShell:

```powershell
claude plugin install qlik-agents-kit --marketplace RaulChihuaicura/qlik-agents-kit
```

**From a folder.** If someone shared the repo folder (or a zip) with you, copy it to a local path on `C:\` first. Claude Code refuses to install from a network drive or a `\\server\...` path ("its location is on a network drive"), so the shared path won't work as is:

```powershell
claude plugin install qlik-agents-kit --marketplace C:\path\to\qlik-agents-kit
```

After installing, restart Claude Code: agents are registered when the session opens. The first session after installing, in any folder, takes a little longer because it prepares the Python environment for the tools (the same happens after an update that changes the dependencies). If pip fails, you will see it there, even before you initialize a work folder (see [How the plugin runs](#how-the-plugin-runs)).

The [installation checklist](docs/checklist-instalacion.md) (in Spanish) walks through the installation and checks, step by step, that the plugin works.

## Initialize a work folder

Open Claude Code in the folder you want to use (empty or not) and run:

```
/qlik-agents-kit:iniciar
```

It asks you for the approval mode and creates the marker `.qlik-agents-kit/config.json`, `modelos/`, `cambios/` and a suggested `.gitignore`. It does not overwrite anything that already exists: if something was there, it says so. It does not create or touch a `CLAUDE.md`; if you have one in the folder, it remains yours.

It will not initialize your user folder, the root of a drive (`C:\`) or a folder inside another work folder: the marker would apply to everything below it. In those cases it exits without creating anything and asks you to create a folder for the kit.

Then open **a new session** in that folder. From then on, every session loads the kit's rules and acts as the `lider` (the lead agent).

Always run the tools' commands from the root of the work folder: that is where they write `modelos/` and `cambios/`, and where they read the folder's configuration. A new PowerShell terminal starts in your user folder, so the command the `lider` gives you begins with `Set-Location "<work folder>"; `. If you run one by hand, go to the folder first.

### The two modes

- **`local`** (default). You approve each change in the session, in clear words, and apply it in Qlik. Neither GitHub nor git is needed. The `lider` does not open branches, commit or push.
- **`pr`**. Changes are approved in a GitHub pull request. `iniciar` asks you for the approver's login, saves it in `config/aprobadores.json` and writes the permissions from [`plantillas/settings-modo-pr.json`](plantillas/settings-modo-pr.json) to the folder's `.claude/settings.json`: Claude Code refuses to `git push` to `main` and asks you for confirmation before any other `git push` and before `gh pr merge`, `gh pr ready`, `gh pr review`, `gh pr comment` and `gh api graphql`. When the question appears, the answer is yours: an agent never approves or merges on its own. If the folder already had a `.claude/settings.json`, it is left untouched and `iniciar` tells you to review those permissions.

### On-demand lider

If you also use the folder for other things (a notes vault, for example), you probably don't want every session to act as the `lider`. Initialize it with `/qlik-agents-kit:iniciar local a_pedido`: the marker is saved with `"lider": "a_pedido"` and the session starts without the `lider` or the kit's rules. Activate it when you need it with `/qlik-agents-kit:lider`, which can include what you want to work on (`/qlik-agents-kit:lider let's work on ventas`). The read-only hooks protect every session equally, whether or not you activate the `lider`. Without `a_pedido`, the folder behaves as usual.

If the folder is a git repo, you should also install the pre-commit hook that scans what you staged for credentials before each commit (`iniciar` gives you the command with the exact path). Git hooks don't travel with a clone: install them once in each copy.

## Updating

```powershell
claude plugin update qlik-agents-kit
```

Then restart Claude Code. An update changes the agents, the tools and the rules for everyone, because the rules travel with the plugin.

It does not touch:

- your work folder: `modelos/`, `cambios/`, the marker `.qlik-agents-kit/config.json`, `config/aprobadores.json`, `.claude/settings.json` or your `CLAUDE.md`;
- the tools' Python environment, which lives in the plugin's data folder. It only reinstalls the dependencies if `requirements.txt` changed.

## How the plugin runs

- **When each session opens**, a hook prepares the tools' Python environment in the plugin's data folder (`${CLAUDE_PLUGIN_DATA}/venv`). If the session is inside a work folder, it writes two generated copies to `.qlik-agents-kit/`, `lider.md` (the `lider`'s instructions) and `reglas.md`, with the paths already resolved: the plugin lives outside your folder, and reading it from the session would ask for permission. They are rewritten in each session (only if they changed) and are not meant to be edited. The hook also leaves a `.qlik-agents-kit/.gitignore` listing those two copies, so git ignores them even if your folder doesn't use the suggested `.gitignore`; `config.json` does get committed. It also gives the session its context: the line `qlik-agents-kit: hooks activos` with the kit's version, the approval mode, the paths and the [kit's rules](reglas.md). In an [on-demand](#on-demand-lider) folder the context includes neither the `lider` nor the rules, it only says that they are activated with `/qlik-agents-kit:lider`; the copies are written all the same. If something fails (no internet, a pip error), the session still starts and the context says what was missing; the next session tries again.
- **The `lider` checks for that line before working.** If it is missing, it refuses to work and explains why: a policy in your organization disables plugin hooks, the plugin is disabled, or the session is not in a work folder.
- **Read-only hook.** Before each write and each command, a hook blocks writing, deleting, moving or copying a `.qvw` or `.qvf`, in any folder. Inside a work folder it also blocks content and commands that name a write method of the Qlik API, and `gh` commands that would record an approval. Inside a work folder it fails closed: if it can't run, it blocks.
- **That hook is not a sandbox.** It is a list of forbidden verbs and methods. An interpreter that writes or deletes on its own (for example, `python -c` with `os.remove` on a `.qvw`) names nothing on the list and is not caught. The real guarantee is a different one: you make the writes to Qlik by hand, and the kit's code only reads.

### Running a tool by hand

All the tools are called with the Python from the plugin's environment, from the root of the work folder:

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.<module>
```

That variable does not exist by itself in your PowerShell. The session gives you the path (ask it "what is the CLAUDE_PLUGIN_DATA path?"), and you define it once per terminal, with forward slashes:

```powershell
$CLAUDE_PLUGIN_DATA = "<the path the session gave you>"
```

With that, you can paste the commands in this README as they are. When the `lider` gives you a command to run, it already has the full path written out.

## Using the tools

### Extract a Qlik Sense app

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.extraer_sense "<app GUID or hub URL>" --salida modelos\<model-name>
```

- Accepts the GUID alone or the URL of the app or one of its sheets.
- Uses the server in your work folder's `.qlik-agents-kit/config.json` (set with `iniciar --servidor`) or, if there is none, the `servidor_sense` in the plugin's `config/kit.json` (copied from `config/kit.ejemplo.json`; the kit doesn't ship with a server of its own), and your Windows user (`DOMAIN\user`). The folder's server takes precedence over the plugin's. Change them for a single run with `--servidor` and `--usuario`.
- The password is requested in a hidden prompt. With `--guardar-clave` it is stored in Windows Credential Manager and later runs don't ask for it. Never pass it on the command line or write it in a file. That is why you run this extraction yourself, in your own terminal, and not an agent.
- Writes `extraccion.json` to the output folder. Before writing, it redacts credentials and scans again: if anything that looks like a credential remains, it does not write the file and names the fields.
- Prints the coverage (sheets, objects read, with errors, orphans, ambiguous ids), the redactions and the number of objects per type (`qType`).
- **Data model.** Tables, fields and keys come from a separate session, opened with data, that only asks for the structure: it opens the app and calls `GetTablesAndKeys`, nothing else, and copies the response through an allowlist of keys, so no data value reaches the inventory. It is the only exception to the rule of always opening without data (see the [kit's rules](reglas.md)). With `--sin-modelo` that session is not opened and `modelo_datos` is left empty. If the session fails (no permission, heavy app, timeout), the extraction still finishes and records the reason.
- **Lineage and connections.** Reads come from `GetLineage`. So do writes, because `GetLineage` returns each `STORE` executed in the last reload with its full statement. If the lineage has none, they come from the `STORE` statements in the script, and `linaje.origen.escribe` says which of the two sources they came from. Of the QRS connections, only those the script names in a `lib://` reference are saved (if the QRS doesn't return that name, its type is `desconocido`), and the `connectionstring` only for folder connections, where it is a path. A web source is saved reduced to scheme and host.
- Does not read bookmarks or snapshots, because they store selections and data: they are only counted in `cobertura.objetos_excluidos`. It doesn't save hypercube data pages either.

### Inventory of a model, step by step

Each model lives in `modelos/<model-name>/`, always with the extraction of the **published** app. The full sequence:

1. Copy the plugin's model sheet template (`plantillas/ficha.md`) to `modelos/<model-name>/ficha.md` and fill in platform, published app, working copy, technical owner and business area. `tipo_modelo` stays empty until someone confirms it.
2. Extract the published app with `extraer_sense` (above) or `extraer_qlikview` (below) into that folder, and review what it prints: 0 objects with errors and 0 orphans is what you should expect. If there are errors or orphans, look into them before continuing.
3. Generate the catalog with `generar_catalogo`.
4. Scan the folder's files (it must exit with 0) and enter the date in `ultima_extraccion`. PowerShell doesn't expand `*` for the scanner, so pass it the files with `Get-ChildItem`:
   ```powershell
   & "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.escanear_credenciales (Get-ChildItem modelos\<model-name> -File).FullName
   ```
5. In PR mode, commit on an `inventario/<model-name>` branch (never on `main`) and open a pull request against `main`, approved by the approver in `config/aprobadores.json`. In local mode the inventory is closed at this point.

### Extract a QlikView document

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.extraer_qlikview "<path to the .qvw>" --salida modelos\<model-name>
```

- Reads the `.qvw` and its `.qvw.log` as binary. It doesn't open QlikView and writes nothing next to the `.qvw`: `--salida` can't be the document's folder or any of its subfolders.
- Returns sheets, objects, expressions, variables, source lineage and the tables the script saves with `STORE`. It doesn't return fields or keys: the log doesn't contain them.
- The value a reload left in a variable is never saved. `<ShownValue>` is never read, and `<RawValue>`, which for a variable created with `LET` is also the result of the last reload, is discarded when the script contains the assignment. The definition comes from the script text: the last `LET` or `SET` assignment of that variable, with `origen_definicion` set to `script-let` or `script-set`. If the script doesn't assign it, the rule fails closed: the variable is marked `sin dato` (no data), with a null definition, when the script has `$(Include=` or `$(Must_Include=` (the assignment may be in the included file), when it assigns any name built with `$(...)` (`LET v$(i) = ...`), or when it names the variable anywhere (a `FOR` or `FOR EACH` variable, or an assignment the reader doesn't recognize). Only if none of that applies is the variable considered an interface variable and keeps its `<RawValue>` (`interfaz`). In Qlik Sense, `qIsScriptCreated` decides: without it, the variable is `interfaz`; with it, `sin dato`. The extractor prints how many variables came from each origin, and the catalog shows it in the `Origen` column.
- Prints the lineage, the saved tables and the data it could not obtain, each with its reason.
- **Known limit: drive-letter paths in the lineage.** The absolute paths in the document (`e:\qlikview models\qvd\...`) are local paths on the server that reloaded the `.qvw`, not on the computer of whoever runs the extraction, so they are saved as is and not translated to UNC. Translating them requires the server's drive map. Relative paths do end up as UNC: they are resolved against the `.qvw`'s folder.
- **Known limit: `DIRECTORY`.** A relative path is always resolved against the document's folder. If the script changes that base with `DIRECTORY`, the relative paths that follow are resolved against the wrong folder.

### Generate the catalog

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.generar_catalogo modelos\<model-name>
```

Reads `extraccion.json` from that folder and writes `script.qvs`, `catalogo-medidas.md`, `catalogo-por-hoja.md`, `modelo-datos.md` and `linaje.md` next to it. It does not connect to Qlik.

### Cross-check fields

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.cruzar_campos modelos\<model-name>
```

Reads `extraccion.json` and counts unused fields, key fields and `[name]` references that don't exist in the model. It only returns names and locations, never the text of an expression. It doesn't apply to a `.qvw`, because there are no fields, and it says so.

### Compare two extractions

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.comparar <before>\extraccion.json <after>\extraccion.json -o comparacion.md
```

Compares the script, variables, master measures, objects, data model and lineage of two extractions of the same app. Without `-o`, it prints the Markdown to the console.

### Scan for credentials

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.escanear_credenciales                 # every file tracked by git
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.escanear_credenciales --staged        # what is staged for the commit (used by the pre-commit hook)
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.escanear_credenciales <file> ...      # specific files, tracked or not
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.escanear_credenciales --autotest
```

- Exits with `0` if it finds nothing, `1` if it finds something and `2` if it could not read a file. Without arguments or `--staged`, the folder must be a git repo.
- Each finding is printed as `<path>:<line> <rule>`. A `.json` is scanned by its values, not its text, and the finding is printed as `<path>:<path within the JSON> credencial`. It never prints the value.
- Looks for passwords and users in connection strings, URLs with user and password, `Bearer` tokens, `Authorization` headers and parameters such as `api_key` or `access_token`. In the `cambios/` folder it also blocks lists of identifiers, except in the extraction of the working copy (`cambios/NNN-*/extraccion-<side>/`), which contains the script as is, just like `modelos/`.
- **Known limit:** if a password's value contains a single quote (for example, the password `it's fine`), the redaction may leave the part after the quote visible. Manually review any connection string whose password contains quotes.

### Validate a load script

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.validar_script cambios\<NNN-model-change>\bloque.qvs
```

- Looks for two kinds of error that stop the reload and can be spotted without the data: SQL written inside a `LOAD` (`HAVING`, `Count(*)`, `IS NULL`, `BETWEEN`, `CASE WHEN`, `IN (...)`, `LIMIT`) and unclosed `IF`, `FOR`, `SUB`, `DO` or `SWITCH` blocks. It also flags an `ErrorMode = 0` that the script leaves set, because from then on the reload ignores any failure.
- Exits with `0` if it finds nothing, `1` if it finds something and `2` if it could not read a file. Each finding is printed as `<path>:<line> <rule>: <what to use>`, and at the end it says how many `LOAD` statements it checked.
- Does not flag what is inside a `SQL SELECT`, a comment, quotes or brackets, or an `Inline` table.
- **Known limits:** it does not replace a reload. It doesn't check that the fields or tables exist, or look for missing parentheses, commas or `;`. A fragment without the word `LOAD` is not checked for SQL, and it doesn't expand `$(...)` or `$(Include=...)`.

### Validate front-end expressions

```powershell
& "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.validar_expresiones cambios\<NNN-model-change>\propuesta.md --modelo modelos\<model-name>
```

- In a `propuesta.md` it checks the ```` ```qlik ```` blocks under `## Cambios de front`. In an `extraccion.json` it checks the expressions of objects, master measures and variables, which is useful for auditing a whole app.
- Looks for nested aggregations without `Aggr()` or `TOTAL`, `Aggr()` dimensions that are not a field, `TOTAL` outside an aggregation, set analysis commas inside a variable's parameter, unmatched quotes and parentheses, SQL, and `RoundUp` or `RoundDown`, which in Qlik are `Ceil` and `Floor`.
- With `--modelo` it also looks for fields and variables that don't exist, and skips expressions the published app already had. It accepts the fields in `bloque.qvs` and what the proposal declares as `Variable nueva:`, `Medida maestra nueva:` or `Dimensión maestra nueva:`. An `extraccion.json` has its own fields, so there `--modelo` is only useful for checking what changed.
- Exits with `0`, `1` or `2` like the previous tool, and never prints the expression.
- **Known limits:** it evaluates nothing in Qlik, so it doesn't tell you whether the figure is right: items 14 to 17 of the `revisor`'s checklist and the control figures cover that. It doesn't look at the contents of a variable expanded with `$(...)`. In a proposal, an unmatched parenthesis or quote is reported as a warning and not as a finding, because it may be a fragment.

## Working with the agents

The Claude Code session open in a work folder acts as the `lider` (in an on-demand folder, from the moment you type `/qlik-agents-kit:lider`): the kit's rules, which arrive with the plugin when the session opens, require it. You talk to it in natural language. Agents are loaded when the session opens: after installing or updating the plugin, restart Claude Code.

### Inventory of a model

- "Let's work on <model name>" and, if there is no model sheet, the GUID, the app's URL or the path to the `.qvw`: the `lider` works out the platform and asks for whatever is missing.
- "Extract the model": for Qlik Sense it gives you the command to run yourself, because it asks for a password. For QlikView, the `extractor` runs it.
- "Confirm the model type as <type>": it records who confirmed it.
- In PR mode, the `lider` works on the inventory in an `inventario/<slug>` branch opened from an up-to-date `main`.
- "Close the inventory": the files are scanned and, once you confirm the inventory, the `lider` writes today's date to `ultima_extraccion` in the model sheet and validates it with `herramientas.ficha`. In PR mode, it then prepares the small PR.

### A change

In both modes:

- "I want a change in <model>: <what you need>": the `lider` creates the change folder and interviews you, the `analista` reads the script, the `verificador` measures the assumptions, the `redactor-cambio` writes `propuesta.md` and `bloque.qvs`, the `lider` scans both and validates the syntax of the block and the front-end expressions, and the `revisor` runs the checklist.
- If the block creates or joins tables, the `redactor-cambio` adds traces to it: how many rows resulted, whether a `Left Join` duplicated rows and whether an optional source was missing. You read them in the reload log; they warn and don't stop the reload. They leave up to three variables in the app: `vTrazaFilas`, `vTrazaAntes` and `vTrazaErrores`.
- The `analista` looks for, and the `redactor-cambio` avoids, four traps that raise no error on reload: tables that concatenate by themselves because they have the same fields, `Not Exists` silently discarding rows, `AutoNumber` keys used across reloads and the same QVD read several times.
- The `revisor` runs the checklist before approval, and `cambio avanzar … aprobado` does not go through with an item in `FALLA` (fail) or with the verdict `NO APLICAR` (do not apply). A refuted assumption that you accepted as a limitation goes under `## Limitaciones conocidas` in the proposal, and the `revisor` marks it `PASA CON LIMITACIÓN` (passes with a limitation).
- "I applied the change in my copy and reloaded": only you say this. Before moving on, the `lider` asks you for a figure from the new part (the row, branch or field the change adds), because figures for what didn't change don't prove that the new part is in place. It then asks for the re-extraction of the working copy, which you run in a PowerShell terminal, and compares it.
- If you have an MCP server named `qlik-consulta` in Claude Code, the `lider` reads the control figures in the working copy itself and you confirm one against your screen. It is optional and does not come with the kit. Unlike the kit's tools, that server opens the app with its data, and what it reads enters the conversation: you enable it for each app.
- "I confirm the figures in the front end": closes the verification.
- "I published it": only you say this. The `lider` asks you for the re-extraction of the published app with the exact command, launches the `extractor` and then the `documentador`, which writes `ultima_extraccion`, `observaciones.md` and `## Reextracción publicada`.

**In local mode**, the approval is yours: "I approve the proposal" moves the change to `aprobado` (approved), and the proposal's `Historial` section records who confirmed it. There are no branches, commits, pushes or PRs. If you use git in the folder, you make the commits.

**In PR mode:**

- The `lider` opens the branch `cambio/NNN-<model>-<change>` from an up-to-date `main` (with `git switch -c cambio/...`) and creates the change folder there. It never commits or pushes while on `main`.
- "Push the branch and open the PR": it only does this if you ask, and the PR number is recorded in the proposal. It is opened **as a draft**, because it is only merged at the end of the cycle, and GitHub doesn't allow merging a draft. The approver in `config/aprobadores.json` approves the PR, by hand on GitHub, with a comment that says exactly `Aprobado <sha>`, in Spanish, with no period or extra text. If the comment is not valid, `cambio aprobacion` says why. No agent writes an `Aprobado` comment or approves a PR, and a hook blocks the `gh` commands that would.
- The `NNN` number comes from the folders in `cambios/` on your branch, so two branches open in parallel can get the same number. Whoever merges second renumbers their folder (and their branch) before the merge.
- "Merge it": there are two approvals. The first is for the block, when it moves to `aprobado`, and its sha is recorded in the proposal's `Historial`. Each later status is committed on the branch and moves the PR's last commit, so after `archivado` (archived) the approver approves that last commit again. The `lider` runs `herramientas.cambio aprobacion <pr> --cambio cambios\<NNN-model-change>` again, which requires an open PR against `main` that touches the change folder and has the approval on its last commit. If it exits with 0 and you ask for it, the `lider` marks the PR as ready with `gh pr ready` and merges it.

## Agents

| Agent | Role | Writes | Model |
|---|---|---|---|
| `lider` | Identifies platform and model, decides the step, talks with you, stops at each gate | The change's `PR:` line; the status only with `cambio avanzar`. In the model sheet, what the person confirms and `ultima_extraccion` when closing an inventory | the session's |
| `extractor` | Runs the platform's extractor, the scan and the generator; reports coverage | `modelos/<slug>/` or `cambios/NNN/extraccion-*` | haiku |
| `analista` | Reads the script along one axis (data model, figures, performance...) | Nothing; returns findings | opus for data model and figures, sonnet for the rest |
| `redactor-cambio` | Writes `propuesta.md` and `bloque.qvs` | Those two files | opus |
| `verificador` | Measures assumptions against the QVDs with `qvd.py` | `supuestos.md` | haiku |
| `revisor` | Reviews the block before approval and, afterwards, the re-extraction against the proposal | `verificacion.md` | sonnet |
| `documentador` | On archiving, with the re-extraction already done, regenerates the catalog and updates `ultima_extraccion`, `observaciones.md` and `verificacion.md` | `modelos/<slug>/` | sonnet |

The subagents come with the plugin and are launched with the prefix, as in `qlik-agents-kit:extractor`. The `lider` sets each one's model in the call, not the agent's file. No agent writes to Qlik: a person applies `bloque.qvs`.

## Rules

The rules of use are in [reglas.md](reglas.md) (in Spanish) and reach every session with the plugin. In PR mode, nothing reaches `main` without an approval recorded in the PR.

To develop the plugin, [CLAUDE.md](CLAUDE.md) (in Spanish) is this repo's guide.

## License

[MIT](LICENSE).
