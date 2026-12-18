# oracle-compiler

A small Windows tool (Python + tkinter) that compiles Oracle sources (`.pck`, `.sql`, `.trg`...) from a folder into one or more logins (`user@DATABASE`) through SQL*Plus, and runs SQL scripts.

- **Compile** tab: pick the files by selecting them in the list, by typing names separated by `;` (e.g. `pkg_orders.pck;v_orders.sql`) or the whole folder. Files that end in error can be compiled again automatically (**Retry errors**).
- **Script** tab: a separate folder for scripts (DDL, `begin ... end` blocks); select one or more `.sql` and click **Run script**.

Logins, the Cancel button and the output are shared by both tabs.

## Requirements
- Windows
- SQL*Plus (any version; SQL*Plus 8.0 works too) and a `TNSNAMES.ORA` with your databases
- To develop or build the `.exe`: Python 3.12 (the `.python-version` file is read by [pyenv-win](https://github.com/pyenv-win/pyenv-win))

Users of the `.exe` do not need Python: just the `.exe` and a `.env` in the same folder.

## Development
In PowerShell, inside the project folder:
```powershell
python --version                 # 3.12.x
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env           # then edit .env
python test_core.py              # prints OK (no database needed: uses a fake sqlplus)
python oracle_compiler.py        # opens the program
```

## Build the `.exe`
```powershell
pyinstaller --onefile --windowed --name oracle-compiler --icon icon.ico --add-data "icon.ico;." --splash splash.png oracle_compiler.py
```
`--splash` shows `splash.png` in the middle of the screen while the `.exe` unpacks (the few seconds before the window opens); the program closes it when the window is ready.
`--icon` sets the `.exe` icon; `--add-data` bundles `icon.ico` so the window can use it (without it the `.exe` does not start). The output is `dist\oracle-compiler.exe`. Ship it with `.env.example`; each user creates their own `.env` next to the `.exe`.

## `.env`
The `.env` lives **in the program folder** (next to the `.exe` or `oracle_compiler.py`). Without it the program shows an error and exits.

| Key | What it does |
|---|---|
| `ROOT_FOLDER` | folder opened first; compiling the whole folder is locked on it |
| `SCRIPT_FOLDER` | optional: folder the Script tab opens first (empty = `ROOT_FOLDER`) |
| `SQLPLUS` | path to the SQL*Plus executable |
| `ALLOW_ROOT_FOLDER` | `Y` allows "Whole folder" on the root folder |
| `ALLOW_PRODUCTION` | `Y` allows production logins (a confirmation is still asked) |
| `PRODUCTION_DATABASES` | required: production database aliases (the name after `@`), comma separated; list every TNS alias pointing to production |
| `LOGIN` | one per line, same as sqlplus: `user/password@DATABASE` (DATABASE = `TNSNAMES.ORA` alias). Several users on the same database = several lines. The password may contain `/` and `@`, but not `"`. |

## How it compiles
- Order: PL/SQL sources (`.pck .spc .bdy .prc .fnc .tps .tpb .typ`) → `.sql` → `.trg`, alphabetical inside each group. Only the folder itself (no subfolders).
- One `sqlplus` per login, Latin-1 session (`NLS_LANG=AMERICAN_AMERICA.WE8ISO8859P1`), `set define off`. The password is not on the command line.
- A source does not need to end with `/` (or `;` in a view), as in PL/SQL Developer: a temporary copy with the terminator is compiled. UTF-8 sources are read correctly (the copy is Latin-1). The original file is never changed.
- Works with SQL*Plus 8.0 (no `-L`, no `set sqlblanklines`): in files without PL/SQL (view, sequence...) the copy has **no blank lines**, because in 8.0 a blank line ends the command.
- Result per file: **OK**; **ERROR** (Oracle message and `user_errors` lines); **NOT RUN** (sqlplus did not run it, the session ended early — e.g. a file with `exit` — or it was cancelled).
- **Retry errors** (0–10, default 2): after compiling, files in ERROR are compiled again, up to that many times, in a new sqlplus session each pass. Useful when a package depends on another changed package that sorts after it. Passes stop early when a pass does not lower the error count, on Cancel, or when the login did not connect (retrying a wrong password could lock the account). NOT RUN files are not retried. The output shows `retry n: k file(s) with errors`, and each file keeps the result of its last run.
- Progress (login, n/total, file) is shown while compiling; **Cancel** kills sqlplus and what is left ends as NOT RUN.
- An error does not stop the batch; a login that does not connect ends in ERROR and the next one runs.
- A log of each run goes to `logs\YYYY-MM-DD_HHMMSS.log`, next to the program.

## How it runs scripts
- Lists only the `.sql` files of the script folder (no subfolders); runs the selected ones in alphabetical order on the selected logins. Scripts are never retried.
- Same session settings, production lock and confirmation as compiling; the root folder lock does not apply.
- An error does not stop the script: the following commands run and every error is shown.
- A file ending in `end;` (or `end name;`) without `/` gets the `/` in the copy. A `begin ... end;` block without `/` **in the middle** of a script swallows the next command, as in SQL*Plus: put the `/` after it.
- Blank lines are removed from the copy (in SQL*Plus 8.0 they end the command), except when the script creates a package/trigger/procedure/function/type — then they stay, and a `create table` with a blank line in the same file breaks.
- OK when `... created/altered/dropped/renamed/truncated/succeeded.`, `n rows updated/deleted.`, `Commit complete.` or `PL/SQL procedure successfully completed.` shows up; `user_errors` is queried only for objects the script itself creates.

## Files
| File | What it is |
|---|---|
| `oracle_compiler.py` | the window |
| `core.py` | the logic (`.env`, list, order, locks, sqlplus, results, retry) |
| `test_core.py` | tests (`python test_core.py`) |
| `.env.example` | `.env` template |
| `.python-version` | Python version for pyenv (3.12.10) |
| `requirements.txt` | development dependencies (PyInstaller only) |
| `icon.ico` | icon of the `.exe` and the window |
| `splash.png` | image shown while the `.exe` starts (256 px version of the icon; replace it together with the icon) |
