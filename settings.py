"""Settings in %APPDATA%\\Oracle Compiler: settings.json with DPAPI-protected passwords, encrypted export/import."""
import base64
import json
import os
import sys
from pathlib import Path

import core
from core import Config, Login

EXPORT_FORMAT = 'oracle-compiler-export'


def settings_dir():
    return Path(os.environ.get('APPDATA') or Path.home()) / 'Oracle Compiler'


# ---------------------------------------------------------------- DPAPI (Windows, current user)

def _dpapi(data, encrypt):
    if sys.platform != 'win32':
        raise OSError('password protection needs Windows (DPAPI)')
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), buf), Blob()
    crypt32 = ctypes.windll.crypt32
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError('DPAPI could not ' + ('encrypt' if encrypt else 'decrypt'))
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def protect(data):
    return _dpapi(data, True)


def unprotect(data):
    return _dpapi(data, False)


# ---------------------------------------------------------------- settings.json

def _to_dict(cfg, password):
    return {'root_folder': cfg.root_folder, 'script_folder': cfg.script_folder, 'sqlplus': cfg.sqlplus,
            'allow_root_folder': cfg.allow_root_folder, 'allow_production': cfg.allow_production,
            'production_databases': sorted(cfg.production_databases),
            'logins': [{'user': l.user, 'database': l.database, 'password': password(l.password)} for l in cfg.logins]}


def _from_dict(d, password):
    return Config(d['root_folder'], d['sqlplus'], bool(d['allow_root_folder']), bool(d['allow_production']),
                  [Login(l['user'], password(l), l['database'].upper()) for l in d['logins']],
                  {b.upper() for b in d['production_databases']}, d.get('script_folder', ''))


def save(path, cfg):
    data = _to_dict(cfg, lambda p: base64.b64encode(protect(p.encode('utf-8'))).decode('ascii'))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding='utf-8')


def load(path):
    """-> (Config, labels of logins whose password could not be decrypted: they come with an empty password)."""
    needs = []

    def password(l):
        try:
            return unprotect(base64.b64decode(l['password'])).decode('utf-8')
        except (OSError, ValueError):
            needs.append(f"{l['user']}@{l['database'].upper()}")
            return ''
    try:
        return _from_dict(json.loads(Path(path).read_text(encoding='utf-8')), password), needs
    except (KeyError, TypeError, json.JSONDecodeError) as e:
        raise ValueError(f'settings file is damaged: {e}')


def validate(cfg):
    for value, name in ((cfg.root_folder, 'Root folder'), (cfg.sqlplus, 'SQL*Plus'),
                        (cfg.production_databases, 'Production databases')):
        if not value:
            return f'{name} is required.'
    for l in cfg.logins:
        if '"' in l.password:
            return f'{l.label}: the password cannot contain double quotes (")'
    return None


def import_env(path):
    return core.read_env(path)


# ---------------------------------------------------------------- export / import (password + AES-GCM)

def _key(password, salt):
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(password.encode('utf-8'))


def export_file(path, cfg, password):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, nonce = os.urandom(16), os.urandom(12)
    plain = json.dumps(_to_dict(cfg, lambda p: p)).encode('utf-8')
    data = AESGCM(_key(password, salt)).encrypt(nonce, plain, None)
    b64 = lambda b: base64.b64encode(b).decode('ascii')
    Path(path).write_text(json.dumps({'format': EXPORT_FORMAT, 'version': 1, 'kdf': 'scrypt', 'salt': b64(salt),
                                      'nonce': b64(nonce), 'data': b64(data)}), encoding='utf-8')


def import_file(path, password):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        d = json.loads(Path(path).read_text(encoding='utf-8'))
        if d.get('format') != EXPORT_FORMAT:
            raise ValueError
        salt, nonce, data = (base64.b64decode(d[k]) for k in ('salt', 'nonce', 'data'))
        plain = AESGCM(_key(password, salt)).decrypt(nonce, data, None)
        return _from_dict(json.loads(plain), lambda l: l['password'])
    except (InvalidTag, ValueError, KeyError, TypeError):
        raise ValueError('wrong password or damaged file')
