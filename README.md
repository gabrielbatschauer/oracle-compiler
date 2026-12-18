# oracle-compiler

A small Windows tool (Python + tkinter) that compiles Oracle sources (`.pck`, `.sql`, `.trg`...) from a folder into one or more logins (`user@DATABASE`) through SQL*Plus, and runs SQL scripts.

- **Compile** tab: pick the files by selecting them in the list, by typing names separated by `;` (e.g. `pkg_orders.pck;v_orders.sql`) or the whole folder. Files that end in error can be compiled again automatically (**Retry errors**).
- **Script** tab: a separate folder for scripts (DDL, `begin ... end` blocks); select one or more `.sql` and click **Run script**.

Logins, the Cancel button and the output are shared by both tabs.

## Install
Download `OracleCompiler-Setup.exe` and run it. No administrator rights are needed: it installs to `%LOCALAPPDATA%\Programs\Oracle Compiler`, adds a desktop shortcut (optional) and a Start menu entry, and has an uninstaller.

Then open the **Settings** tab and fill in the folders, SQL*Plus, production databases and logins. Requirements on the PC: Windows, SQL*Plus (any version; SQL*Plus 8.0 works too) and a `TNSNAMES.ORA` with your databases.

## Settings
Saved per Windows user in `%APPDATA%\Oracle Compiler\settings.json` (logs in `%APPDATA%\Oracle Compiler\logs\`). Uninstalling keeps them.

| Field | What it does |
|---|---|
| Root folder | folder opened first; "Whole folder" is locked on it unless allowed |
| Script folder | optional: folder the Script tab opens first (empty = root folder) |
| SQL*Plus | path to the SQL*Plus executable |
| Production DBs | required: production database aliases (the name after `@`), comma separated; list every TNS alias pointing to production |
| Allow "Whole folder" on the root folder / Allow production logins | locks; production still asks for confirmation |
| Logins | `user`, `password`, `database` (TNS alias). The password cannot contain `"`. |

- **Passwords** are encrypted with Windows DPAPI: only the same Windows user on the same PC can read them. If `settings.json` is copied to another PC, those logins show `(password needed)` until edited.
- **Export...** writes every setting, passwords included, to a `.ocexport` file protected by a password you choose (AES-256-GCM, key from Scrypt). **Import...** asks for that password and replaces all current settings. Use it to move to another PC.
- **Import...** also reads an old `.env` file (see `.env.example`); after importing, delete the `.env`, since it has passwords in plain text.

## Development
In PowerShell, inside the project folder (Python 3.12; `.python-version` is read by [pyenv-win](https://github.com/pyenv-win/pyenv-win)):
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python test_core.py              # prints OK (no database needed: uses a fake sqlplus)
python test_settings.py          # prints OK
python oracle_compiler.py        # opens the program
```

## Build
Install [Inno Setup 6](https://jrsoftware.org/isinfo.php), then, inside the activated `.venv`:
```powershell
.\build.ps1
```
It runs the tests, builds `dist\oracle-compiler\` with PyInstaller (`--onedir`: starts fast, no unpacking on every launch; `--splash` shows `splash.png` while it starts) and then `dist\OracleCompiler-Setup.exe` from `installer\oracle-compiler.iss`. Change the version in that file.

A single portable `.exe` is also possible (slower to start, it unpacks on every launch):
```powershell
pyinstaller --onefile --windowed --name oracle-compiler --icon icon.ico --add-data "icon.ico;." --splash splash.png oracle_compiler.py
```

## How it compiles
- Order: PL/SQL sources (`.pck .spc .bdy .prc .fnc .tps .tpb .typ`) → `.sql` → `.trg`, alphabetical inside each group. Only the folder itself (no subfolders).
- One `sqlplus` per login, Latin-1 session (`NLS_LANG=AMERICAN_AMERICA.WE8ISO8859P1`), `set define off`. The password is not on the command line.
- A source does not need to end with `/` (or `;` in a view), as in PL/SQL Developer: a temporary copy with the terminator is compiled. UTF-8 sources are read correctly (the copy is Latin-1). The original file is never changed.
- Works with SQL*Plus 8.0 (no `-L`, no `set sqlblanklines`): in files without PL/SQL (view, sequence...) the copy has **no blank lines**, because in 8.0 a blank line ends the command.
- Result per file: **OK**; **ERROR** (Oracle message and `user_errors` lines); **NOT RUN** (sqlplus did not run it, the session ended early — e.g. a file with `exit` — or it was cancelled).
- **Retry errors** (0–10, default 2): after compiling, files in ERROR are compiled again, up to that many times, in a new sqlplus session each pass. Useful when a package depends on another changed package that sorts after it. Passes stop early when a pass does not lower the error count, on Cancel, or when the login did not connect (retrying a wrong password could lock the account). NOT RUN files are not retried. The output shows `retry n: k file(s) with errors`, and each file keeps the result of its last run.
- Progress (login, n/total, file) is shown while compiling; **Cancel** kills sqlplus and what is left ends as NOT RUN.
- An error does not stop the batch; a login that does not connect ends in ERROR and the next one runs.
- A log of each run goes to `%APPDATA%\Oracle Compiler\logs\YYYY-MM-DD_HHMMSS.log`.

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
| `core.py` | the logic (list, order, locks, sqlplus, results, retry, `.env` reading) |
| `settings.py` | settings file, DPAPI, export/import |
| `settings_tab.py` | the Settings tab |
| `test_settings.py` | settings tests |
| `build.ps1` | tests + PyInstaller + installer |
| `installer/oracle-compiler.iss` | Inno Setup script |
| `test_core.py` | tests (`python test_core.py`) |
| `.env.example` | old `.env` format, only for Import |
| `.python-version` | Python version for pyenv (3.12.10) |
| `requirements.txt` | dependencies (cryptography; PyInstaller to build) |
| `icon.ico` | icon of the `.exe` and the window |
| `splash.png` | image shown while the `.exe` starts (256 px version of the icon; replace it together with the icon) |
