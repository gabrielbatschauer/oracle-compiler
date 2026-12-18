"""oracle-compiler logic, no window."""
import os
import re
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

GROUPS = {'.pck': 0, '.spc': 0, '.bdy': 0, '.prc': 0, '.fnc': 0, '.tps': 0, '.tpb': 0, '.typ': 0,
          '.sql': 1, '.trg': 2}
NLS_LANG = 'AMERICAN_AMERICA.WE8ISO8859P1'


class ConfigError(Exception):
    pass


@dataclass
class Login:
    user: str
    password: str
    database: str  # TNSNAMES.ORA alias (the "db" after the @)

    @property
    def label(self):
        return f'{self.user}@{self.database}'


@dataclass
class Config:
    root_folder: str
    sqlplus: str
    allow_root_folder: bool
    allow_production: bool
    logins: list  # Login, in .env order
    production_databases: set
    script_folder: str = ''  # optional: folder the Script tab opens first


@dataclass
class Result:
    login: str  # login label (user@DATABASE)
    file: str
    status: str  # OK | ERROR | NOT RUN
    message: str


# ---------------------------------------------------------------- .env, files, locks

def parse_login(text):
    """'user/password@DATABASE' — split at the first / and the last @ (the password may contain / and @)."""
    user, slash, rest = text.strip().partition('/')
    password, at, database = rest.rpartition('@')
    if not (slash and at and user.strip() and password and database.strip()):
        raise ConfigError(f'Invalid LOGIN (use user/password@DATABASE): {text.split("/")[0]}/...')
    if '"' in password:
        raise ConfigError(f'LOGIN {user.strip()}@{database.strip()}: the password cannot contain double quotes (")')
    return Login(user.strip(), password, database.strip().upper())


def read_env(path):
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f'.env file not found: {path}')
    values, logins = {}, []
    try:
        content = path.read_text(encoding='utf-8-sig')
    except UnicodeDecodeError:  # saved as ANSI by Notepad
        content = path.read_text(encoding='cp1252')
    for line in content.splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            key = key.strip().upper()
            if key == 'LOGIN':
                logins.append(parse_login(value))
            else:
                values[key] = value.strip()
    if not logins:
        raise ConfigError(f'No LOGIN=user/password@DATABASE line in .env ({path})')

    def get(key):
        if not values.get(key):
            raise ConfigError(f'Missing {key} in .env ({path})')
        return values[key]

    def as_list(text):
        return [b.strip().upper() for b in text.split(',') if b.strip()]

    return Config(
        root_folder=get('ROOT_FOLDER'),
        sqlplus=get('SQLPLUS'),
        allow_root_folder=get('ALLOW_ROOT_FOLDER').upper() == 'Y',
        allow_production=get('ALLOW_PRODUCTION').upper() == 'Y',
        logins=logins,
        production_databases=set(as_list(get('PRODUCTION_DATABASES'))),
        script_folder=values.get('SCRIPT_FOLDER', ''),
    )


def sort_files(files):
    return sorted(files, key=lambda p: (GROUPS.get(p.suffix.lower(), 9), p.name.lower()))


def list_sources(folder):
    return sort_files([p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in GROUPS])


def list_scripts(folder):
    return sorted((p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() == '.sql'),
                  key=lambda p: p.name.lower())


def resolve_names(folder, text):
    by_name = {p.name.lower(): p for p in list_sources(folder)}
    found, missing = [], []
    for name in (n.strip() for n in text.split(';')):
        if not name:
            continue
        p = by_name.get(name.lower())
        if p is None:
            missing.append(name)
        elif p not in found:
            found.append(p)
    return sort_files(found), missing


def same_folder(a, b):
    """Compare on disk when both folders exist (link, 8.3 name, mapped drive); otherwise by text."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        pass

    def norm(x):
        x = os.path.normpath(str(x).replace('\\', '/').strip()).replace('\\', '/')
        return '/'.join(part.rstrip(' .') or part for part in x.split('/')).rstrip('/').casefold()
    return norm(a) == norm(b)


def validate_batch(cfg, folder, mode, logins, files):
    if not logins:
        return 'Select at least one login.'
    if not files:
        return 'No files to compile.'
    if mode == 'folder' and not cfg.allow_root_folder and same_folder(folder, cfg.root_folder):
        return 'Compiling the whole root folder is locked (ALLOW_ROOT_FOLDER=N in .env).'
    production = [l.label for l in logins if l.database in cfg.production_databases]
    if production and not cfg.allow_production:
        return f'Production locked: {", ".join(production)} (ALLOW_PRODUCTION=N in .env).'
    return None


# ---------------------------------------------------------------- sqlplus

RE_OBJECT = re.compile(
    r'^[ \t]*create\s+(?:or\s+replace\s+)?(?:(?:no)?force\s+|(?:non)?editionable\s+)*'
    r'(package\s+body|package|type\s+body|type|materialized\s+view|view|trigger|procedure|function|sequence)\s+'
    r'(?:"?\w+"?\s*\.\s*)?"?([\w$#]+)"?', re.IGNORECASE | re.MULTILINE)
PLSQL_TYPES = ('package', 'type', 'trigger', 'procedure', 'function')
RE_ERROR = re.compile(r'\b(?:ORA|SP2|PLS)-\d|^Warning:(?!.*compilation warnings)|^ERROR |^ERROR at line'
                      # SQL*Plus 8.0 messages, which come without an SP2- code
                      r'|is too long\. maximum size|^unable to open file|^unknown command|^Not connected'
                      r'|missing terminating quote')
RE_OK = re.compile(r'(?:created|altered|replaced|compiled|succeeded|successfully completed|dropped|renamed'
                   r'|truncated|analyzed|updated|deleted|merged|complete)(?: with compilation warnings)?\.$', re.IGNORECASE)
# Commands also accepted by SQL*Plus 8.0: no sqlblanklines and no -L.
SESSION_SETUP = ['set define off', 'set verify off', 'set sqlprefix ~',
                 'set feedback on', 'set echo off', 'set pagesize 0', 'set linesize 4000', 'set trimout on',
                 'whenever sqlerror continue']
NOT_CONNECTED = 'could not connect: '


def objects_in_file(text):
    names = []
    for _type, name in RE_OBJECT.findall(text):
        if name.upper() not in names:
            names.append(name.upper())
    return names


def prepare_text(raw):
    """Source text ready for sqlplus: UTF-8 or Latin-1 decoded correctly and a terminator at the end.
    Like PL/SQL Developer, the file does not need to end with / (or ; in a view).
    With no PL/SQL in the file (view, sequence...), blank lines are removed: in SQL*Plus 8.0 a blank
    line ends the command (there is no set sqlblanklines)."""
    try:
        text = raw.decode('utf-8') if any(b > 127 for b in raw) else raw.decode('latin-1')
    except UnicodeDecodeError:
        text = raw.decode('latin-1')
    types = [t.lower() for t, _ in RE_OBJECT.findall(text)]
    if not any(t.startswith(PLSQL_TYPES) for t in types):
        # ponytail: also removes blank lines inside quoted text in a view (rare)
        text = ''.join(l for l in text.splitlines(keepends=True) if l.strip())
    if not text.endswith('\n'):
        text += '\n'
    without_comments = re.sub(r'/\*.*?\*/', '', text, flags=re.DOTALL)
    useful = [l.strip() for l in without_comments.splitlines() if l.strip() and not l.strip().startswith('--')]
    if not useful or useful[-1] == '/':
        return text
    # last create is PL/SQL and not closed with / yet (once closed, the rest is plain SQL)
    created = list(RE_OBJECT.finditer(text))
    plsql = bool(created) and created[-1].group(1).lower().startswith(PLSQL_TYPES) \
        and not re.search(r'^[ \t]*/[ \t]*$', text[created[-1].end():], re.MULTILINE)
    # a begin...end block (script) at the end also gets /
    # ponytail: a view ending in an "end;" line (case) runs twice; create or replace survives it
    plsql = plsql or bool(re.fullmatch(r'end(\s+[\w$#"]+)?\s*;', useful[-1], re.IGNORECASE))
    if plsql or not useful[-1].endswith(';'):
        return text.rstrip() + '\n/\n'
    return text


def _objects(path, by_name=True):
    try:
        names = objects_in_file(Path(path).read_text(encoding='latin-1'))
    except OSError:
        names = []
    if names or not by_name:
        return names
    return [Path(path).stem.upper()]


def build_script(user, password, database, files, script=False):
    """script=True: user_errors only for the objects the file creates (no create, no query)."""
    # quotes only when the password has special characters (SQL*Plus 8.0 is picky about quotes)
    password_txt = password if re.fullmatch(r'[A-Za-z0-9_$#]+', password) else f'"{password}"'
    lines = SESSION_SETUP + [f'connect {user}/{password_txt}@{database}', "select '##CONNECTED' from dual;"]
    for p in files:
        names = ', '.join(f"'{n}'" for n in _objects(p, by_name=not script))
        lines += [f'prompt ##FILE {p.name}',
                  f'@"{p.name}"',  # relative: sqlplus runs in the copies folder (8.0: max 79 characters)
                  'prompt ##ERR']
        if names:
            lines.append(f"select 'ERROR '||name||' line '||line||': '||replace(text, chr(10), ' ') from user_errors "
                         f"where name in ({names}) and attribute = 'ERROR' order by name, type, sequence;")
        lines += SESSION_SETUP  # a file that changes the session does not affect the next ones
    lines += ['prompt ##END', 'exit']
    return '\n'.join(lines) + '\n'


def parse_output(login, output, files, cancelled=False, code=None):
    preamble, blocks = [], []
    for line in output.splitlines():
        s = line.strip()
        if s.startswith('##FILE '):
            blocks.append([])
        elif s in ('##ERR', '##END'):
            pass
        elif blocks:
            blocks[-1].append(s)
        else:
            preamble.append(s)

    connected = '##CONNECTED' in preamble
    reason = ' | '.join(l for l in preamble if RE_ERROR.search(l)) \
        or ' | '.join([l for l in preamble if l][:3]) or 'no response from sqlplus'
    if code:
        reason += f' (exit code {code})'
    results = []
    for i, p in enumerate(files):
        if not connected:
            results.append(Result(login, p.name, 'ERROR', NOT_CONNECTED + reason))
        elif i >= len(blocks):
            end = 'cancelled by user' if cancelled else 'sqlplus session ended early'
            results.append(Result(login, p.name, 'NOT RUN', end))
        else:
            errors = [l for l in blocks[i] if RE_ERROR.search(l)]
            if errors:
                results.append(Result(login, p.name, 'ERROR', ' | '.join(errors)))
            elif any(RE_OK.search(l) for l in blocks[i]):
                results.append(Result(login, p.name, 'OK', ''))
            elif cancelled and i == len(blocks) - 1:
                results.append(Result(login, p.name, 'NOT RUN', 'cancelled by user'))
            else:
                results.append(Result(login, p.name, 'NOT RUN', 'sqlplus did not run the file'))
    return results


def sqlplus_command(cfg):
    return [cfg.sqlplus, '-s', '/nolog']


def compile_login(cfg, login, files, on_file_start=None, cancel=None, script=False):
    """Compile the files in one login. Runs prepared temporary copies (prepare_text) with the same name.
    on_file_start(name) is called for each file; cancel (threading.Event) kills sqlplus."""
    label = login.label
    with tempfile.TemporaryDirectory(prefix='oracle-compiler-') as tmp:
        copies = []
        for p in files:
            copy = Path(tmp) / p.name
            try:
                copy.write_bytes(prepare_text(p.read_bytes()).encode('latin-1', errors='replace'))
            except OSError:
                pass  # without a copy the @ fails with SP2-0310 and the file is an ERROR
            copies.append(copy)
        stdin = build_script(login.user, login.password, login.database, copies, script=script)

        flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
        try:
            proc = subprocess.Popen(sqlplus_command(cfg), stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env=dict(os.environ, NLS_LANG=NLS_LANG), creationflags=flags, cwd=tmp)
        except OSError:
            return [Result(label, p.name, 'ERROR', f'sqlplus not found: {cfg.sqlplus}') for p in files]

        def write():
            try:
                proc.stdin.write(stdin.encode('latin-1', errors='replace'))
                proc.stdin.close()
            except OSError:
                pass

        def watch():
            while proc.poll() is None:
                if cancel.wait(0.2):
                    proc.kill()
                    return

        threading.Thread(target=write, daemon=True).start()
        if cancel is not None:
            threading.Thread(target=watch, daemon=True).start()
        output = []
        for raw in proc.stdout:
            line = raw.decode('latin-1')
            output.append(line)
            if on_file_start and line.startswith('##FILE '):
                on_file_start(line[7:].strip())
        proc.wait()
    return parse_output(label, ''.join(output), files, cancelled=bool(cancel and cancel.is_set()),
                        code=proc.returncode)


def compile_with_retry(cfg, login, files, retries, on_file_start=None, cancel=None, on_retry=None):
    """compile_login, then up to `retries` passes over the files that ended in ERROR (a package may need
    another changed package compiled first). Stops early when a pass does not lower the error count,
    on cancel, or when the login did not connect (a retry with a wrong password could lock the account).
    on_retry(pass_number, error_count) is called before each retry pass."""
    results = compile_login(cfg, login, files, on_file_start, cancel)
    for n in range(1, retries + 1):
        failed = [i for i, r in enumerate(results) if r.status == 'ERROR']
        if not failed or (cancel and cancel.is_set()) or any(r.message.startswith(NOT_CONNECTED) for r in results):
            break
        if on_retry:
            on_retry(n, len(failed))
        for i, r in zip(failed, compile_login(cfg, login, [files[i] for i in failed], on_file_start, cancel)):
            if r.status != 'NOT RUN':  # cancelled or cut pass: keep the ERROR of the last real run
                results[i] = r
        if sum(r.status == 'ERROR' for r in results) >= len(failed):
            break
    return results
