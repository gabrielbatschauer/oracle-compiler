"""Settings tab: folders, SQL*Plus, locks, logins, Save / Export / Import."""
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import settings
from core import Config, ConfigError, Login

TITLE = 'Oracle Compiler'


class LoginDialog(simpledialog.Dialog):
    def __init__(self, parent, login=None):
        self.login, self.result = login, None
        super().__init__(parent, 'Login')

    def body(self, f):
        self.vars = [tk.StringVar(value=getattr(self.login, k, '')) for k in ('user', 'password', 'database')]
        for i, (text, var) in enumerate(zip(('User:', 'Password:', 'Database (TNS alias):'), self.vars)):
            ttk.Label(f, text=text).grid(row=i, column=0, sticky='w', pady=2)
            e = ttk.Entry(f, textvariable=var, width=32, show='*' if i == 1 else '')
            e.grid(row=i, column=1, pady=2)
            if i == 0:
                first = e
        return first

    def validate(self):
        user, password, database = (v.get().strip() if i != 1 else v.get() for i, v in enumerate(self.vars))
        if not (user and password and database):
            messagebox.showwarning(TITLE, 'User, password and database are required.', parent=self)
            return False
        if '"' in password:
            messagebox.showwarning(TITLE, 'The password cannot contain double quotes (").', parent=self)
            return False
        self.result = Login(user, password, database.upper())
        return True


def ask_password(parent, action, twice=False):
    p = simpledialog.askstring(TITLE, f'Password for the {action} file:', show='*', parent=parent)
    if not p:
        return None
    if twice and p != simpledialog.askstring(TITLE, 'Type the password again:', show='*', parent=parent):
        messagebox.showwarning(TITLE, 'The passwords do not match.', parent=parent)
        return None
    return p


class SettingsTab:
    def __init__(self, notebook, app):
        self.app = app
        self.frame = f = ttk.Frame(notebook, padding=4)
        cfg = app.cfg
        self.root_folder = tk.StringVar(value=cfg.root_folder)
        self.script_folder = tk.StringVar(value=cfg.script_folder)
        self.sqlplus = tk.StringVar(value=cfg.sqlplus)
        self.allow_root = tk.BooleanVar(value=cfg.allow_root_folder)
        self.allow_prod = tk.BooleanVar(value=cfg.allow_production)
        self.prod_dbs = tk.StringVar(value=','.join(sorted(cfg.production_databases)))
        self.logins = list(cfg.logins)
        self.needs = set(app.needs_password)

        rows = (('Root folder:', self.root_folder, 'folder'), ('Script folder:', self.script_folder, 'folder'),
                ('SQL*Plus:', self.sqlplus, 'file'), ('Production DBs:', self.prod_dbs, None))
        for text, var, kind in rows:
            r = ttk.Frame(f, padding=(0, 3))
            r.pack(fill='x')
            ttk.Label(r, text=text, width=14).pack(side='left')
            ttk.Entry(r, textvariable=var).pack(side='left', fill='x', expand=True, padx=4)
            if kind:
                ttk.Button(r, text='Choose', command=lambda v=var, k=kind: self.choose(v, k)).pack(side='left')
            elif var is self.prod_dbs:
                ttk.Label(r, text='comma separated, e.g. PRODDB,PRODDB2').pack(side='left')
        r = ttk.Frame(f, padding=(0, 3))
        r.pack(fill='x')
        ttk.Checkbutton(r, text='Allow "Whole folder" on the root folder', variable=self.allow_root).pack(side='left')
        ttk.Checkbutton(r, text='Allow production logins', variable=self.allow_prod).pack(side='left', padx=16)

        r = ttk.Frame(f, padding=(0, 3))
        r.pack(fill='both', expand=True)
        ttk.Label(r, text='Logins:', width=14).pack(side='left', anchor='n')
        self.listbox = tk.Listbox(r, height=6, exportselection=False)
        self.listbox.pack(side='left', fill='both', expand=True, padx=4)
        side = ttk.Frame(r)
        side.pack(side='left', anchor='n')
        for text, cmd in (('Add', self.add), ('Edit', self.edit), ('Remove', self.remove)):
            ttk.Button(side, text=text, command=cmd).pack(fill='x', pady=1)
        self.listbox.bind('<Double-1>', lambda _: self.edit())

        r = ttk.Frame(f, padding=(0, 6))
        r.pack(fill='x')
        self.buttons = []
        for text, cmd in (('Save', self.save), ('Export...', self.export), ('Import...', self.import_)):
            b = ttk.Button(r, text=text, command=cmd)
            b.pack(side='left', padx=(0, 6))
            self.buttons.append(b)
        ttk.Label(r, text=f'Saved in {settings.settings_dir()}').pack(side='left', padx=8)
        self.refresh_list()

    # ------------------------------------------------------------ fields

    def choose(self, var, kind):
        if kind == 'folder':
            value = filedialog.askdirectory(initialdir=var.get() or None, parent=self.frame)
        else:
            value = filedialog.askopenfilename(filetypes=[('Programs', '*.exe'), ('All files', '*.*')], parent=self.frame)
        if value:
            var.set(str(Path(value)))

    def refresh_list(self):
        self.listbox.delete(0, 'end')
        for l in self.logins:
            self.listbox.insert('end', l.label + ('   (password needed)' if l.label in self.needs else ''))

    def selected(self):
        sel = self.listbox.curselection()
        return sel[0] if sel else None

    def add(self):
        d = LoginDialog(self.frame)
        if d.result:
            self.logins.append(d.result)
            self.refresh_list()

    def edit(self):
        i = self.selected()
        if i is None:
            return
        old = self.logins[i]
        d = LoginDialog(self.frame, old)
        if d.result:
            self.logins[i] = d.result
            self.needs.discard(old.label)
            self.refresh_list()

    def remove(self):
        i = self.selected()
        if i is not None and messagebox.askyesno(TITLE, f'Remove {self.logins[i].label}?', parent=self.frame):
            del self.logins[i]
            self.refresh_list()

    def current(self):
        dbs = {b.strip().upper() for b in self.prod_dbs.get().split(',') if b.strip()}
        return Config(self.root_folder.get().strip(), self.sqlplus.get().strip(), self.allow_root.get(),
                      self.allow_prod.get(), list(self.logins), dbs, self.script_folder.get().strip())

    def show(self, cfg, needs=()):
        self.root_folder.set(cfg.root_folder)
        self.script_folder.set(cfg.script_folder)
        self.sqlplus.set(cfg.sqlplus)
        self.allow_root.set(cfg.allow_root_folder)
        self.allow_prod.set(cfg.allow_production)
        self.prod_dbs.set(','.join(sorted(cfg.production_databases)))
        self.logins, self.needs = list(cfg.logins), set(needs)
        self.refresh_list()

    # ------------------------------------------------------------ save / export / import

    def save(self, cfg=None):
        cfg = cfg or self.current()
        problem = settings.validate(cfg)
        if problem:
            messagebox.showwarning(TITLE, problem, parent=self.frame)
            return False
        try:
            settings.save(settings.settings_dir() / 'settings.json', cfg)
        except OSError as e:
            messagebox.showerror(TITLE, f'Could not save the settings:\n{e}', parent=self.frame)
            return False
        # logins still without a password stay marked until edited
        self.app.apply_settings(cfg, {l.label for l in cfg.logins if l.label in self.needs})
        return True

    def export(self):
        if self.needs:
            messagebox.showwarning(TITLE, 'Enter the missing passwords first: ' + ', '.join(sorted(self.needs)),
                                   parent=self.frame)
            return
        path = filedialog.asksaveasfilename(defaultextension='.ocexport', parent=self.frame,
                                            filetypes=[('Oracle Compiler export', '*.ocexport')])
        password = path and ask_password(self.frame, 'export', twice=True)
        if not password:
            return
        try:
            settings.export_file(path, self.current(), password)
        except OSError as e:
            messagebox.showerror(TITLE, f'Could not export:\n{e}', parent=self.frame)
            return
        messagebox.showinfo(TITLE, f'Exported to {path}.\nKeep the password: it is needed to import.', parent=self.frame)

    def import_(self):
        path = filedialog.askopenfilename(parent=self.frame, filetypes=[
            ('Oracle Compiler export', '*.ocexport'), ('.env file', '*.env'), ('All files', '*.*')])
        if not path:
            return
        is_env = not path.lower().endswith('.ocexport')
        try:
            if is_env:
                cfg = settings.import_env(path)
            else:
                password = ask_password(self.frame, 'import')
                if not password:
                    return
                cfg = settings.import_file(path, password)
        except (ValueError, ConfigError, OSError) as e:
            messagebox.showerror(TITLE, f'Could not import:\n{e}', parent=self.frame)
            return
        if not messagebox.askyesno(TITLE, 'Replace all current settings with the imported ones?', parent=self.frame):
            return
        self.show(cfg)
        if self.save(cfg) and is_env:
            messagebox.showwarning(TITLE, f'Imported. {path} has the passwords in plain text: '
                                   'delete it if you no longer need it.', parent=self.frame)
