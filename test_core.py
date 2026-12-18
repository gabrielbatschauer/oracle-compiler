"""Core tests. Run: python test_core.py  (prints OK)"""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import core
from core import Config, ConfigError, Login, Result

HERE = Path(__file__).parent


DEV = Login('scott', 'x', 'DEVDB')
PROD = Login('scott', 'y', 'PRODDB')


def make_cfg(**kw):
    base = dict(root_folder='C:\\oracle\\src', sqlplus='sqlplus', allow_root_folder=False,
                allow_production=False, logins=[DEV, PROD], production_databases={'PRODDB'})
    base.update(kw)
    return Config(**base)




# ---------------------------------------------------------------- .env, files, locks

def test_read_env(tmp):
    text = (HERE / '.env.example').read_text(encoding='utf-8')
    env = tmp / '.env'
    env.write_text(text, encoding='utf-8')
    cfg = core.read_env(env)
    assert [l.label for l in cfg.logins] == ['scott@DEVDB', 'hr@DEVDB', 'scott@PRODDB'], cfg.logins
    assert cfg.production_databases == {'PRODDB'}
    assert cfg.allow_production is False and cfg.allow_root_folder is False

    env.write_text('\n'.join(l for l in text.splitlines() if not l.startswith('LOGIN')), encoding='utf-8')
    try:
        core.read_env(env)
        assert False, 'LOGIN should be missing'
    except ConfigError as e:
        assert 'LOGIN' in str(e)

    for key in ['ROOT_FOLDER', 'PRODUCTION_DATABASES']:
        env.write_text(text.replace(f'{key}=', '#'), encoding='utf-8')
        try:
            core.read_env(env)
            assert False, f'{key} should be missing'
        except ConfigError as e:
            assert key in str(e)

    env.write_text(text.replace('ALLOW_PRODUCTION=N', 'ALLOW_PRODUCTION=Y'), encoding='utf-8')
    assert core.read_env(env).allow_production is True

    # .env saved as ANSI by Notepad
    env.write_bytes(text.replace('scott/change_me@DEVDB', 'scott/p\xe1ss@DEVDB').encode('cp1252'))
    assert core.read_env(env).logins[0].password == 'p\xe1ss'

    try:
        core.read_env(tmp / 'missing.env')
        assert False
    except ConfigError:
        pass

    env.write_text(text, encoding='utf-8')
    assert core.read_env(env).script_folder == ''
    env.write_text(text + '\nSCRIPT_FOLDER=D:\\scripts\n', encoding='utf-8')
    assert core.read_env(env).script_folder == 'D:\\scripts'


def test_list_and_names(tmp):
    folder = tmp / 'src'
    (folder / 'sub').mkdir(parents=True)
    for n in ['b.trg', 'a.sql', 'z.pck', 'c.prc', 'x.txt']:
        (folder / n).write_text('x')
    assert [p.name for p in core.list_sources(folder)] == ['c.prc', 'z.pck', 'a.sql', 'b.trg']

    found, missing = core.resolve_names(folder, ' Z.PCK; a.sql;;missing.pck ')
    assert [p.name for p in found] == ['z.pck', 'a.sql'], found
    assert missing == ['missing.pck']

    (folder / 'scripts').mkdir()
    for n in ['B.sql', 'a.SQL', 'c.pck']:
        (folder / 'scripts' / n).write_text('x')
    assert [p.name for p in core.list_scripts(folder / 'scripts')] == ['a.SQL', 'B.sql']


def test_parse_login():
    assert core.parse_login(' scott/p/a@ss@w@devdb ') == Login('scott', 'p/a@ss@w', 'DEVDB')
    for bad in ['scott@DEV', 'scott/SECRET', '/SECRET@DEV', 'scott/@DEV', 'scott/SECRET@', 'scott/SEC"RET@X']:
        try:
            core.parse_login(bad)
            assert False, bad
        except ConfigError as e:
            assert 'SECRET' not in str(e), str(e)


def test_same_folder(tmp):
    assert core.same_folder('C:\\oracle\\src\\', 'c:/Oracle/SRC')
    assert not core.same_folder('C:\\oracle\\src', 'C:\\oracle\\src\\sub')
    for variant in ['C:\\oracle\\src\\.', 'C:\\oracle\\\\src', 'C:\\oracle\\src ', 'C:\\oracle\\src.']:
        assert core.same_folder(variant, 'C:\\oracle\\src'), variant
    root = tmp / 'root'
    root.mkdir()
    try:
        (tmp / 'link').symlink_to(root)
        other_name = str(tmp / 'link')
    except OSError:  # Windows without permission for links: use the long path (8.3 vs full name)
        other_name = os.path.realpath(root)
    assert core.same_folder(other_name, str(root))


def test_validate_batch():
    files = [Path('pkg_test.pck')]
    root = 'c:\\Oracle\\SRC\\'
    assert 'root folder' in core.validate_batch(make_cfg(), root, 'folder', [DEV], files)
    assert core.validate_batch(make_cfg(allow_root_folder=True), root, 'folder', [DEV], files) is None
    assert core.validate_batch(make_cfg(), root, 'selected', [DEV], files) is None
    assert core.validate_batch(make_cfg(), 'C:\\oracle\\src\\sub', 'folder', [DEV], files) is None
    assert 'scott@PRODDB' in core.validate_batch(make_cfg(), root, 'names', [DEV, PROD], files)
    assert core.validate_batch(make_cfg(allow_production=True), root, 'names', [PROD], files) is None
    assert core.validate_batch(make_cfg(), root, 'names', [], files)
    assert core.validate_batch(make_cfg(), root, 'names', [DEV], [])
    # script: the root folder lock does not apply; the production lock does
    assert core.validate_batch(make_cfg(), root, 'script', [DEV], [Path('x.sql')]) is None
    assert 'Production' in core.validate_batch(make_cfg(), 'D:\\x', 'script', [PROD], [Path('x.sql')])


# ---------------------------------------------------------------- sqlplus

PCK = '''create or replace package pkg_test as
  procedure x;
end;
/
create or replace package body PKG_TEST as
  procedure x is begin null; end;
end;
/
'''


def test_objects_in_file():
    assert core.objects_in_file(PCK) == ['PKG_TEST']
    assert core.objects_in_file('create or replace force view scott."V_X" as select 1 from dual') == ['V_X']
    assert core.objects_in_file('CREATE MATERIALIZED VIEW mv_x as select 1 from dual') == ['MV_X']
    assert core.objects_in_file('create or replace trigger aud_country\n before insert on country') == ['AUD_COUNTRY']
    dynamic = PCK.replace('procedure x is begin null; end;',
                          "procedure x is begin execute immediate 'create or replace view v_dyn as select 1 from dual'; end;")
    assert core.objects_in_file(dynamic) == ['PKG_TEST']


def test_prepare_text():
    body_without_slash = PCK.rstrip()[:-1]
    assert core.prepare_text(body_without_slash.encode('latin-1')).rstrip().endswith('end;\n/')
    assert core.prepare_text(PCK.encode('latin-1')) == PCK
    assert core.prepare_text(b'create or replace view v_x as\nselect 1 x\nfrom dual\n').rstrip().endswith('from dual\n/')
    view = 'create or replace view v_x as select 1 x from dual;\n'
    assert core.prepare_text(view.encode()) == view
    seq = 'create sequence s_x;\n'
    assert core.prepare_text(seq.encode()) == seq
    trg = 'create or replace trigger aud_country before insert on country for each row\nbegin\n  null;\nend aud_country;\n'
    assert core.prepare_text(trg.encode()).rstrip().endswith('end aud_country;\n/')
    with_comment = PCK + '-- end\n\n'
    assert core.prepare_text(with_comment.encode()) == with_comment
    accent = "create or replace view v_x as select 'Informática' x from dual;\n"
    assert 'Informática' in core.prepare_text(accent.encode('utf-8'))
    assert 'Informática' in core.prepare_text(accent.encode('latin-1'))

    # SQL*Plus 8.0 has no sqlblanklines: a blank line inside SQL (view) is removed; inside PL/SQL it stays
    view_blank = 'create or replace view v_x as\nselect 1 x\n\n   \nfrom dual;\n'
    assert core.prepare_text(view_blank.encode()) == 'create or replace view v_x as\nselect 1 x\nfrom dual;\n'
    pck_blank = PCK.replace('  procedure x;', '  procedure x;\n\n')
    assert '\n\n' in core.prepare_text(pck_blank.encode())
    assert core.prepare_text(b'create sequence s_x;\n/').endswith('\n')  # no line break at the end

    # script: begin...end block without / at the end gets the /
    block = 'alter table t add (c number);\nbegin\n  null;\nend;\n'
    assert core.prepare_text(block.encode()).endswith('end;\n/\n')
    assert core.prepare_text(b'BEGIN\n  NULL;\nEND;\n').endswith('END;\n/\n')
    assert core.prepare_text(b'declare x number;\nbegin\n  null;\nend blk;\n-- end\n').rstrip().endswith('/')
    assert core.prepare_text(b'alter table t add (c number);\n') == 'alter table t add (c number);\n'
    # PL/SQL already closed with / and SQL after it: the last command must not run twice
    proc_update = 'create or replace procedure p is begin null; end;\n/\nupdate t set n = n + 1;\n'
    assert core.prepare_text(proc_update.encode()) == proc_update
    trg_alter = 'create or replace trigger tr before insert on t begin null; end;\n/\nalter table t add (c number);\n'
    assert core.prepare_text(trg_alter.encode()) == trg_alter
    typ = 'create or replace type t_x as object (a number);\n'  # type without / still gets /
    assert core.prepare_text(typ.encode()).endswith(';\n/\n')
    # a /* */ comment at the end is not a command
    with_block_comment = 'begin\n  null;\nend;\n/\n/* end */\n'
    assert core.prepare_text(with_block_comment.encode()) == with_block_comment
    upd_comment = 'update t set n = n + 1;\n/*\n end\n*/\n'
    assert core.prepare_text(upd_comment.encode()) == upd_comment


def test_build_script():
    files = [Path('D:/folder with space/ação.pck'), Path('D:/x/v.sql')]
    s = core.build_script('scott', 'p#ss@', 'DEV', files)
    assert 'connect scott/"p#ss@"@DEV' in s
    assert 'sqlblanklines' not in s and 'set sqlprefix ~' in s  # SQL*Plus 8.0 has no sqlblanklines
    assert 'connect scott/abc_123@DEV' in core.build_script('scott', 'abc_123', 'DEV', files)
    assert s.index('set define off') < s.index('connect ') < s.index("select '##CONNECTED' from dual;")
    assert "attribute = 'ERROR'" in s
    assert s.index('##FILE ação.pck') < s.index('##FILE v.sql')
    # name only: sqlplus runs inside the copies folder (SQL*Plus 8.0 accepts at most 79 characters after @)
    assert '@"ação.pck"' in s and str(files[0]) not in s
    assert s.rstrip().endswith('prompt ##END\nexit')
    s.encode('latin-1')

    # script: user_errors only for objects the script creates, never by file name
    d = Path(tempfile.mkdtemp())
    (d / 'ddl.sql').write_text('alter table t add (c number);\n')
    (d / 'v.sql').write_text('create or replace view v_new as select 1 x from dual;\n')
    s = core.build_script('scott', 'x', 'DEV', [d / 'ddl.sql', d / 'v.sql'], script=True)
    assert "'DDL'" not in s
    assert "name in ('V_NEW')" in s
    assert "'DDL'" in core.build_script('scott', 'x', 'DEV', [d / 'ddl.sql'])


def test_parse_output():
    a, b = Path('pkg_test.pck'), Path('v.sql')
    ok = '##CONNECTED\n##FILE pkg_test.pck\n\nPackage created.\n\nPackage body created.\n\n##ERR\n\nno rows selected\n\n##END\n'
    r = core.parse_output('DEV', ok, [a])
    assert r == [Result('DEV', 'pkg_test.pck', 'OK', '')], r

    error = ('##CONNECTED\n##FILE pkg_test.pck\nPackage created.\n\nWarning: Package Body created with compilation errors.\n'
             '##ERR\nERROR PKG_TEST line 10: PLS-00201: identifier X must be declared\n##END\n')
    r = core.parse_output('DEV', error, [a])
    assert r[0].status == 'ERROR' and 'line 10' in r[0].message, r

    empty = '##CONNECTED\n##FILE pkg_test.pck\n##ERR\nno rows selected\n##END\n'
    assert core.parse_output('DEV', empty, [a])[0].status == 'NOT RUN'

    connection = ('ERROR:\nORA-01017: invalid username/password; logon denied\n\n##FILE pkg_test.pck\n'
                  'SP2-0640: Not connected\n##ERR\nSP2-0640: Not connected\n##FILE v.sql\n##ERR\n##END\n')
    r = core.parse_output('DEV', connection, [a, b])
    assert [x.status for x in r] == ['ERROR', 'ERROR'] and all('ORA-01017' in x.message for x in r), r
    assert r[0].message.startswith('could not connect: '), r

    cut = '##CONNECTED\n##FILE pkg_test.pck\nPackage created.\n##ERR\nno rows selected\n'
    r = core.parse_output('DEV', cut, [a, b])
    assert r[0].status == 'OK' and r[1].status == 'NOT RUN' and 'ended early' in r[1].message, r

    expiring = 'ERROR:\nORA-28002: the password will expire within 5 days\n\n##CONNECTED\n' + ok.split('##CONNECTED\n')[1]
    assert core.parse_output('DEV', expiring, [a])[0].status == 'OK'

    view = '##CONNECTED\n##FILE v.sql\nfrom table_x\n     *\nERROR at line 3:\nORA-00942: table or view does not exist\n##ERR\n##END\n'
    r = core.parse_output('DEV', view, [b])
    assert r[0].status == 'ERROR' and 'line 3' in r[0].message and 'ORA-00942' in r[0].message, r

    # SQL*Plus 8.0 messages come without an SP2- code
    for msg in ['string beginning ""C:\\Users\\..." is too long. maximum size is 79 characters.',
                'unable to open file "v.sql"', 'unknown command beginning "16/08/2022..." - rest of line ignored.',
                'Not connected', 'string ""C:" missing terminating quote (").']:
        r = core.parse_output('DEV', f'##CONNECTED\n##FILE v.sql\n{msg}\n##ERR\n##END\n', [b])
        assert r[0].status == 'ERROR' and msg in r[0].message, (msg, r)

    # sqlplus that does not even start: show what it wrote and the exit code
    r = core.parse_output('DEV', 'Error 57 initializing SQL*Plus\nError loading message shared library\n',
                          [a], code=1)
    assert 'Error 57 initializing SQL*Plus' in r[0].message and '(exit code 1)' in r[0].message, r
    assert 'no response from sqlplus (exit code 3)' in core.parse_output('DEV', '', [a], code=3)[0].message

    warning = '##CONNECTED\n##FILE v.sql\nWarning: Procedure created with compilation warnings.\n##ERR\n##END\n'
    assert core.parse_output('DEV', warning, [b])[0].status == 'OK'

    for msg in ['PL/SQL procedure successfully completed.', 'Grant succeeded.', 'Table altered.', 'Table dropped.',
                'Table renamed.', 'Table truncated.', 'Table analyzed.', 'Commit complete.', '1 row updated.',
                '2 rows deleted.', '1 row merged.']:
        r = core.parse_output('DEV', f'##CONNECTED\n##FILE v.sql\n{msg}\n##ERR\n##END\n', [b])
        assert r[0].status == 'OK', (msg, r)


FAKE = '''#!/usr/bin/env python3
import os, re, sys
stdin = sys.stdin.buffer.read().decode('latin-1')
assert os.environ.get('NLS_LANG') == 'AMERICAN_AMERICA.WE8ISO8859P1'
assert 'connect scott/x@DEVDB' in stdin
copy = re.search(r'^@"(.*)"$', stdin, re.M).group(1)
assert open(copy, encoding='latin-1').read().rstrip().endswith('end;\\n/'), 'copy without / at the end'
sys.stdout.write('##CONNECTED\\n##FILE pkg_test.pck\\nPackage created.\\n##ERR\\nno rows selected\\n##END\\n')
'''

STUCK = '''#!/usr/bin/env python3
import sys, time
sys.stdin.buffer.read()
sys.stdout.write('##CONNECTED\\n##FILE pkg_test.pck\\n')
sys.stdout.flush()
time.sleep(30)
'''


def test_sqlplus_command():
    assert core.sqlplus_command(make_cfg(sqlplus='C:\\oracle\\bin\\sqlplus.exe')) == \
        ['C:\\oracle\\bin\\sqlplus.exe', '-s', '/nolog']  # SQL*Plus 8.0 does not accept -L


def test_compile_login(tmp):
    """The fake sqlplus is a Python script run by the same Python as the tests (works on Windows and Linux)."""
    original = core.sqlplus_command
    try:
        fake = tmp / 'fake_sqlplus.py'
        fake.write_text(FAKE, encoding='utf-8')
        core.sqlplus_command = lambda cfg: [sys.executable, str(fake)]
        source = tmp / 'pkg_test.pck'
        source.write_text(PCK.rstrip()[:-1], encoding='latin-1')  # body without / at the end
        seen = []
        r = core.compile_login(make_cfg(), DEV, [source], on_file_start=seen.append)
        assert r == [Result('scott@DEVDB', 'pkg_test.pck', 'OK', '')], r
        assert seen == ['pkg_test.pck'], seen

        stuck = tmp / 'stuck_sqlplus.py'
        stuck.write_text(STUCK, encoding='utf-8')
        core.sqlplus_command = lambda cfg: [sys.executable, str(stuck)]
        cancel = threading.Event()
        threading.Timer(1, cancel.set).start()
        start = time.time()
        r = core.compile_login(make_cfg(), DEV, [source, source], cancel=cancel)
        assert time.time() - start < 10, 'did not cancel'
        assert [x.status for x in r] == ['NOT RUN', 'NOT RUN'] and 'cancelled' in r[1].message, r
    finally:
        core.sqlplus_command = original

    r = core.compile_login(make_cfg(sqlplus='/does/not/exist'), DEV, [Path('pkg_test.pck')])
    assert r[0].status == 'ERROR' and 'sqlplus not found' in r[0].message, r


def test_compile_with_retry():
    a, b = Path('a.pck'), Path('b.pck')
    original = core.compile_login
    calls = []

    def fake(fail_first_only=True, status='ERROR', message='PLS-00201'):
        def compile_login(cfg, login, files, on_file_start=None, cancel=None, script=False):
            calls.append([p.name for p in files])
            bad = status if (len(calls) == 1 or not fail_first_only) else 'OK'
            return [Result(login.label, p.name, bad if p.name == 'b.pck' else 'OK', message if p.name == 'b.pck' else '')
                    for p in files]
        return compile_login

    def run(retries, **kw):
        calls.clear()
        retried = []
        cancel = kw.pop('cancel', None)
        core.compile_login = fake(**kw)
        r = core.compile_with_retry(make_cfg(), DEV, [a, b], retries, cancel=cancel,
                                    on_retry=lambda n, k: retried.append((n, k)))
        return r, retried

    try:
        r, retried = run(2)
        assert calls == [['a.pck', 'b.pck'], ['b.pck']], calls
        assert [(x.file, x.status) for x in r] == [('a.pck', 'OK'), ('b.pck', 'OK')], r
        assert retried == [(1, 1)], retried

        r, _ = run(5, fail_first_only=False)  # no improvement: stop
        assert calls == [['a.pck', 'b.pck'], ['b.pck']], calls
        assert r[1].status == 'ERROR', r

        run(0)
        assert calls == [['a.pck', 'b.pck']], calls

        run(2, status='NOT RUN')
        assert calls == [['a.pck', 'b.pck']], calls

        run(2, message=core.NOT_CONNECTED + 'ORA-01017')  # never reconnect with a wrong password
        assert calls == [['a.pck', 'b.pck']], calls

        cancel = threading.Event()
        cancel.set()
        run(2, cancel=cancel)
        assert calls == [['a.pck', 'b.pck']], calls

        # retry pass cancelled (or ended early): the file keeps the ERROR of its last real run
        calls.clear()
        core.compile_login = lambda cfg, login, files, *a, **k: (
            calls.append(1) or [Result(login.label, p.name, 'ERROR' if len(calls) == 1 else 'NOT RUN',
                                       'PLS-00201' if len(calls) == 1 else 'cancelled by user') for p in files])
        r = core.compile_with_retry(make_cfg(), DEV, [a, b], 2)
        assert [(x.status, x.message) for x in r] == [('ERROR', 'PLS-00201')] * 2, r
    finally:
        core.compile_login = original


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        for name, f in list(globals().items()):
            if name.startswith('test_'):
                folder = tmp / name
                folder.mkdir()
                f(folder) if f.__code__.co_argcount else f()
    print('OK')
