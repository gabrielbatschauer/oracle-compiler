"""oracle-compiler — window. The logic lives in core.py, settings in settings.py."""
import datetime
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import core
import settings
from settings_tab import SettingsTab

TITLE = 'Oracle Compiler'
# inside the .exe (--onefile) icon.ico goes along (--add-data) and is unpacked to sys._MEIPASS
ICON = Path(getattr(sys, '_MEIPASS', Path(__file__).parent)) / 'icon.ico'
MAX_RETRIES = 10


class App:
    def __init__(self, root, cfg, needs_password=()):
        self.root, self.cfg = root, cfg
        self.needs_password = set(needs_password)
        self.folder = tk.StringVar(value=cfg.root_folder)
        self.names = tk.StringVar()
        self.mode = tk.StringVar(value='selected')
        self.retries = tk.StringVar(value='2')
        self.files, self.loaded_folder = [], ''
        self.script_folder = tk.StringVar(value=cfg.script_folder or cfg.root_folder)
        self.scripts, self.loaded_script_folder = [], ''
        self.logins = []  # (Login, BooleanVar)
        self.queue = queue.Queue()
        self.cancel = threading.Event()
        self.status = tk.StringVar()

        root.title(TITLE)
        root.geometry('950x700')

        f = ttk.Frame(root, padding=(8, 8, 8, 4))
        f.pack(fill='x')
        ttk.Label(f, text='Logins:', width=8).pack(side='left', anchor='n')
        self.boxes = ttk.Frame(f)
        self.boxes.pack(side='left', fill='x', expand=True)
        self.build_logins()

        self.tabs = tabs = ttk.Notebook(root)
        tabs.pack(fill='both', expand=True, padx=8, pady=4)
        compile_tab = ttk.Frame(tabs, padding=4)
        script_tab = ttk.Frame(tabs, padding=4)
        tabs.add(compile_tab, text='Compile')
        tabs.add(script_tab, text='Script')
        self.settings_tab = SettingsTab(tabs, self)
        tabs.add(self.settings_tab.frame, text='Settings')

        # ---- Compile tab
        self.folder_row(compile_tab, 'Folder:', self.folder, self.choose, self.load)

        f = ttk.Frame(compile_tab, padding=(0, 4))
        f.pack(fill='x')
        ttk.Label(f, text='Mode:', width=12).pack(side='left')
        for value, text in (('selected', 'Selected'), ('names', 'Names'), ('folder', 'Whole folder')):
            ttk.Radiobutton(f, text=text, value=value, variable=self.mode,
                            command=self.update_mode).pack(side='left', padx=(0, 12))

        f = ttk.Frame(compile_tab, padding=(0, 4))
        f.pack(fill='x')
        ttk.Label(f, text='Names:', width=12).pack(side='left')
        self.names_entry = ttk.Entry(f, textvariable=self.names)
        self.names_entry.pack(side='left', fill='x', expand=True, padx=4)
        ttk.Label(f, text='e.g. pkg_orders.pck;v_orders.sql').pack(side='left')

        self.listbox = self.create_list(compile_tab)

        f = ttk.Frame(compile_tab, padding=(0, 4))
        f.pack(fill='x')
        compile_button = ttk.Button(f, text='Compile', command=lambda: self.compile(self.mode.get()))
        compile_button.pack(side='left')
        ttk.Label(f, text='Retry errors:').pack(side='left', padx=(16, 4))
        ttk.Spinbox(f, from_=0, to=MAX_RETRIES, width=4, textvariable=self.retries).pack(side='left')
        ttk.Label(f, text='times').pack(side='left', padx=4)

        # ---- Script tab
        self.folder_row(script_tab, 'Script folder:', self.script_folder, self.choose_script, self.load_script)
        self.script_listbox = self.create_list(script_tab)
        f = ttk.Frame(script_tab, padding=(0, 4))
        f.pack(fill='x')
        script_button = ttk.Button(f, text='Run script', command=self.run_script)
        script_button.pack(side='left')
        self.buttons = [compile_button, script_button] + self.settings_tab.buttons

        # ---- shared: cancel, progress, output
        f = ttk.Frame(root, padding=(8, 4))
        f.pack(fill='x')
        self.cancel_button = ttk.Button(f, text='Cancel', command=self.cancel.set, state='disabled')
        self.cancel_button.pack(side='left', padx=(0, 6))
        ttk.Label(f, textvariable=self.status).pack(side='left', padx=6)

        f = ttk.Frame(root, padding=(8, 4, 8, 8))
        f.pack(fill='both', expand=True)
        self.output = tk.Text(f, height=12, wrap='none', state='disabled', font=('Consolas', 9))
        bar = ttk.Scrollbar(f, command=self.output.yview)
        self.output.configure(yscrollcommand=bar.set)
        self.output.tag_configure('error', foreground='red')
        self.output.pack(side='left', fill='both', expand=True)
        bar.pack(side='left', fill='y')

        self.load()
        self.load_script()
        self.update_mode()
        self.root.after(100, self.drain_queue)

    def build_logins(self):
        for w in self.boxes.winfo_children():
            w.destroy()
        self.logins = []
        if not self.cfg.logins:
            ttk.Label(self.boxes, text='none yet: add them in the Settings tab').grid(row=0, column=0, sticky='w')
        for i, login in enumerate(self.cfg.logins):
            checked = tk.BooleanVar()
            self.logins.append((login, checked))
            production = login.database in self.cfg.production_databases
            needs = login.label in self.needs_password
            text = login.label + (' (PRODUCTION)' if production else '') + (' (password needed)' if needs else '')
            box = ttk.Checkbutton(self.boxes, text=text, variable=checked)
            if needs or (production and not self.cfg.allow_production):
                box.state(['disabled'])
            box.grid(row=i // 4, column=i % 4, sticky='w', padx=4)

    def apply_settings(self, cfg, needs_password=()):
        """Called by the Settings tab after Save/Import."""
        self.cfg, self.needs_password = cfg, set(needs_password)
        self.build_logins()
        if not self.folder.get():
            self.folder.set(cfg.root_folder)
            self.load()
        if not self.script_folder.get():
            self.script_folder.set(cfg.script_folder or cfg.root_folder)
            self.load_script()

    def folder_row(self, parent, label, variable, choose, load):
        f = ttk.Frame(parent, padding=(0, 4))
        f.pack(fill='x')
        ttk.Label(f, text=label, width=12).pack(side='left')
        entry = ttk.Entry(f, textvariable=variable)
        entry.pack(side='left', fill='x', expand=True, padx=4)
        entry.bind('<Return>', lambda _: load())
        ttk.Button(f, text='Choose', command=choose).pack(side='left')

    def create_list(self, parent):
        f = ttk.Frame(parent, padding=(0, 4))
        f.pack(fill='both', expand=True)
        listbox = tk.Listbox(f, selectmode='extended', exportselection=False, height=8)
        bar = ttk.Scrollbar(f, command=listbox.yview)
        listbox.configure(yscrollcommand=bar.set)
        listbox.pack(side='left', fill='both', expand=True)
        bar.pack(side='left', fill='y')
        return listbox

    def update_mode(self):
        mode = self.mode.get()
        self.names_entry.state(['!disabled'] if mode == 'names' else ['disabled'])
        self.listbox.configure(state='normal' if mode == 'selected' else 'disabled')

    def retry_count(self):
        try:
            return min(max(int(self.retries.get()), 0), MAX_RETRIES)
        except ValueError:
            return 0

    # ------------------------------------------------------------ folder and list

    def choose(self):
        folder = filedialog.askdirectory(initialdir=self.folder.get() or self.cfg.root_folder)
        if folder:
            self.folder.set(str(Path(folder)))
            self.load()

    def load(self):
        state = self.listbox.cget('state')
        self.listbox.configure(state='normal')  # a disabled Listbox ignores delete/insert
        self.listbox.delete(0, 'end')
        self.loaded_folder = self.folder.get()
        try:
            self.files = core.list_sources(self.loaded_folder) if self.loaded_folder else []
        except OSError as e:
            self.files = []
            messagebox.showerror(TITLE, f'Could not read the folder:\n{e}')
        for p in self.files:
            self.listbox.insert('end', p.name)
        self.listbox.configure(state=state)

    def choose_script(self):
        folder = filedialog.askdirectory(initialdir=self.script_folder.get() or self.cfg.root_folder)
        if folder:
            self.script_folder.set(str(Path(folder)))
            self.load_script()

    def load_script(self):
        self.script_listbox.delete(0, 'end')
        self.loaded_script_folder = self.script_folder.get()
        try:
            self.scripts = core.list_scripts(self.loaded_script_folder) if self.loaded_script_folder else []
        except OSError as e:
            self.scripts = []
            messagebox.showerror(TITLE, f'Could not read the script folder:\n{e}')
        for p in self.scripts:
            self.script_listbox.insert('end', p.name)

    # ------------------------------------------------------------ compile

    def compile(self, mode):
        if self.folder.get() != self.loaded_folder:
            self.load()
        folder = self.loaded_folder

        if mode == 'selected':
            files = core.sort_files([self.files[i] for i in self.listbox.curselection()])
        elif mode == 'names':
            try:
                files, missing = core.resolve_names(folder, self.names.get())
            except OSError as e:
                messagebox.showerror(TITLE, f'Could not read the folder:\n{e}')
                return
            if missing:
                messagebox.showwarning(TITLE, 'Not found in the folder (nothing was compiled):\n\n' + '\n'.join(missing))
                return
        else:
            self.load()  # re-read the folder: the branch may have changed since the list was loaded
            files = list(self.files)

        self.start(folder, mode, files, retries=self.retry_count())

    def run_script(self):
        if self.script_folder.get() != self.loaded_script_folder:
            self.load_script()
        files = [self.scripts[i] for i in self.script_listbox.curselection()]
        if not files:
            messagebox.showwarning(TITLE, 'Select at least one script.')
            return
        self.start(self.loaded_script_folder, 'script', files, script=True)

    def start(self, folder, mode, files, script=False, retries=0):
        logins = [login for login, checked in self.logins if checked.get()]
        blocked = core.validate_batch(self.cfg, folder, mode, logins, files)
        if blocked:
            messagebox.showwarning(TITLE, blocked)
            return
        production = [l.label for l in logins if l.database in self.cfg.production_databases]
        action = f'run {len(files)} script(s)' if script else f'compile {len(files)} file(s)'
        if production and not messagebox.askyesno(
                TITLE, f'About to {action} on PRODUCTION: {", ".join(production)}.\n\nContinue?',
                icon='warning', default='no'):
            return

        self.clear()
        for b in self.buttons:
            b.state(['disabled'])
        self.cancel.clear()
        self.cancel_button.state(['!disabled'])
        threading.Thread(target=self.run, args=(folder, logins, files, script, retries), daemon=True).start()

    def run(self, folder, logins, files, script=False, retries=0):
        """Runs outside the window; talks to it only through the queue."""
        start = datetime.datetime.now()
        log = [f'{start:%Y-%m-%d %H:%M:%S}  {"script" if script else "folder"} {folder}  '
               f'logins {", ".join(l.label for l in logins)}  {len(files)} file(s)'
               + ('' if script else f'  retries {retries}'), '']
        self.queue.put(('line', log[0], None))
        counts = {'OK': 0, 'ERROR': 0, 'NOT RUN': 0}
        for login in logins:
            for r in self.compile_login(login, files, script, retries, log):
                counts[r.status] += 1
                line = f'{r.login:<22} {r.file:<45} {r.status:<8} {r.message}'.rstrip()
                log.append(line)
                self.queue.put(('line', line, None if r.status == 'OK' else 'error'))

        summary = f'OK {counts["OK"]} · ERROR {counts["ERROR"]} · NOT RUN {counts["NOT RUN"]}'
        log += ['', summary]
        try:
            logs = settings.settings_dir() / 'logs'
            logs.mkdir(parents=True, exist_ok=True)
            log_file = logs / f'{start:%Y-%m-%d_%H%M%S}.log'
            log_file.write_text('\n'.join(log) + '\n', encoding='utf-8')
            where = f'log: {log_file}'
        except OSError as e:
            where = f'could not write the log: {e}'
        self.queue.put(('end', f'{summary}\n{where}', 'error' if counts['OK'] != sum(counts.values()) else None))

    def compile_login(self, login, files, script, retries, log):
        if self.cancel.is_set():
            return [core.Result(login.label, p.name, 'NOT RUN', 'cancelled by user') for p in files]
        self.queue.put(('line', f'--- {login.label}: {"running script" if script else "compiling"}...', None))
        done = [0]
        total = [len(files)]

        def progress(name):
            done[0] += 1
            self.queue.put(('status', f'{login.label}  {done[0]}/{total[0]}  {name}', None))

        def on_retry(n, count):
            done[0], total[0] = 0, count
            line = f'--- {login.label}: retry {n}: {count} file(s) with errors'
            log.append(line)
            self.queue.put(('line', line, None))

        try:
            if script:
                return core.compile_login(self.cfg, login, files, on_file_start=progress, cancel=self.cancel,
                                          script=True)
            return core.compile_with_retry(self.cfg, login, files, retries, on_file_start=progress,
                                           cancel=self.cancel, on_retry=on_retry)
        except Exception as e:  # nothing may stop the batch: the login ends with errors and the next one runs
            return [core.Result(login.label, p.name, 'ERROR', f'unexpected failure: {e}') for p in files]

    def drain_queue(self):
        try:
            while True:
                kind, text, tag = self.queue.get_nowait()
                if kind == 'status':
                    self.status.set(text)
                    continue
                self.write(text, tag)
                if kind == 'end':
                    self.status.set('')
                    self.cancel_button.state(['disabled'])
                    for b in self.buttons:
                        b.state(['!disabled'])
        except queue.Empty:
            pass
        self.root.after(100, self.drain_queue)

    def clear(self):
        self.output.configure(state='normal')
        self.output.delete('1.0', 'end')
        self.output.configure(state='disabled')

    def write(self, text, tag=None):
        self.output.configure(state='normal')
        self.output.insert('end', text + '\n', tag or ())
        self.output.see('end')
        self.output.configure(state='disabled')


def close_splash():
    """Close the .exe splash screen (PyInstaller --splash); running from the .py there is none."""
    try:
        import pyi_splash
        pyi_splash.close()
    except ImportError:
        pass


def main():
    root = tk.Tk()
    root.iconbitmap(default=ICON)
    path = settings.settings_dir() / 'settings.json'
    cfg, needs, problem = core.Config('', '', False, False, [], set()), [], None
    if path.is_file():
        try:
            cfg, needs = settings.load(path)
        except ValueError as e:
            problem = f'{e}\n\nOpening with empty settings; the file is kept until you Save.'
    app = App(root, cfg, needs)
    close_splash()
    if problem or not path.is_file():
        app.tabs.select(app.settings_tab.frame)
    if problem:
        messagebox.showwarning(TITLE, problem)
    elif needs:
        messagebox.showwarning(TITLE, 'These logins need their password again (settings from another PC or '
                               'Windows user): ' + ', '.join(needs) + '\n\nEdit them in the Settings tab.')
    root.mainloop()


if __name__ == '__main__':
    main()
