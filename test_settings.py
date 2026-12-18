"""Settings tests. Run: python test_settings.py  (prints OK). DPAPI is replaced by a reversible fake."""
import json
import tempfile
from pathlib import Path

import settings
from core import Config, Login

HERE = Path(__file__).parent
settings.protect = lambda b: b'FAKE' + b[::-1]


def fake_unprotect(b):
    if not b.startswith(b'FAKE'):
        raise OSError('DPAPI could not decrypt')
    return b[4:][::-1]


settings.unprotect = fake_unprotect


def make_cfg(logins=None):
    return Config('C:\\src', 'C:\\bin\\sqlplus.exe', False, True,
                  logins if logins is not None else [Login('scott', 'tiger/@x', 'DEVDB')], {'PRODDB'}, 'C:\\scripts')


def test_round_trip(tmp):
    path = tmp / 'settings.json'
    settings.save(path, make_cfg())
    assert 'tiger' not in path.read_text(encoding='utf-8')
    cfg, needs = settings.load(path)
    assert cfg == make_cfg() and needs == [], (cfg, needs)


def test_password_needed(tmp):
    path = tmp / 'settings.json'
    settings.save(path, make_cfg([Login('scott', 'a', 'DEVDB'), Login('hr', 'b', 'DEVDB')]))
    data = json.loads(path.read_text(encoding='utf-8'))
    data['logins'][1]['password'] = 'Z2FyYmFnZQ=='  # "garbage": DPAPI fails
    path.write_text(json.dumps(data), encoding='utf-8')
    cfg, needs = settings.load(path)
    assert [l.label for l in cfg.logins] == ['scott@DEVDB', 'hr@DEVDB'] and needs == ['hr@DEVDB'], (cfg, needs)
    assert cfg.logins[1].password == ''


def test_corrupt(tmp):
    path = tmp / 'settings.json'
    path.write_text('{not json', encoding='utf-8')
    try:
        settings.load(path)
        assert False
    except ValueError:
        pass


def test_export_import(tmp):
    path = tmp / 'x.ocexport'
    settings.export_file(path, make_cfg(), 'secret')
    assert 'tiger' not in path.read_text(encoding='utf-8')
    assert json.loads(path.read_text())['format'] == 'oracle-compiler-export'
    assert settings.import_file(path, 'secret') == make_cfg()
    try:
        settings.import_file(path, 'wrong')
        assert False
    except ValueError as e:
        assert 'wrong password' in str(e)


def test_validate():
    assert settings.validate(make_cfg()) is None
    assert settings.validate(make_cfg([])) is None  # zero logins OK
    bad = make_cfg()
    bad.root_folder = ''
    assert 'Root folder' in settings.validate(bad)
    bad = make_cfg()
    bad.production_databases = set()
    assert 'Production databases' in settings.validate(bad)
    assert '"' in settings.validate(make_cfg([Login('a', 'p"w', 'X')]))


def test_import_env():
    cfg = settings.import_env(HERE / '.env.example')
    assert [l.label for l in cfg.logins] == ['scott@DEVDB', 'hr@DEVDB', 'scott@PRODDB']


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as d:
        for name, f in list(globals().items()):
            if name.startswith('test_'):
                folder = Path(d) / name
                folder.mkdir()
                f(folder) if f.__code__.co_argcount else f()
    print('OK')
