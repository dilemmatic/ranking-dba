import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from ..providers.base import ProviderError
from ..providers.registry import PROVIDERS
from .style import apply_style


class ConnectionDialog(tk.Toplevel):
    def __init__(self, parent, config, on_success, on_cancel=None):
        super().__init__(parent)
        self.config_data = config
        self.on_success = on_success
        self.on_cancel = on_cancel
        self.q = queue.Queue()
        self.busy = False
        self.closed = False
        self.raw = {
            cls.id: dict(config.get('providers', {}).get(cls.id, cls.default_settings()))
            for cls in PROVIDERS
        }
        initial_id = config.get('provider', 'sqlserver')
        initial = next((cls for cls in PROVIDERS if cls.id == initial_id), PROVIDERS[0])
        self.active_id = initial.id
        self.provider_var = tk.StringVar(value=initial.name)
        self.status_var = tk.StringVar(value='Selecciona un proveedor e introduce los datos de conexión.')
        self.dep_var = tk.StringVar(value='')
        self.fields = {}

        apply_style(self)
        self.title('RankingDBA — Seleccionar proveedor y conexión')
        self.configure(bg='#142438')
        self.resizable(False, False)
        self.protocol('WM_DELETE_WINDOW', self.cancel)

        top = ttk.Frame(self, padding=12)
        top.pack(fill='x')
        ttk.Label(top, text='RANKING DBA', font=('Segoe UI', 18, 'bold')).grid(row=0, column=0, sticky='w')
        ttk.Label(top, text='Proveedor').grid(row=1, column=0, sticky='w', pady=(12, 4))
        self.provider_combo = ttk.Combobox(
            top,
            textvariable=self.provider_var,
            values=[cls.name for cls in PROVIDERS],
            state='readonly',
            width=32,
        )
        self.provider_combo.grid(row=2, column=0, sticky='ew')
        self.provider_combo.bind('<<ComboboxSelected>>', self._on_provider_change)

        self.form = ttk.Frame(self, padding=(12, 4))
        self.form.pack(fill='x')
        self.form.columnconfigure(1, weight=1)

        self.dep_label = ttk.Label(self, textvariable=self.dep_var, foreground='#fca5a5', padding=(12, 4))
        self.dep_label.pack(fill='x')
        self.status_label = ttk.Label(self, textvariable=self.status_var, padding=(12, 4), wraplength=430)
        self.status_label.pack(fill='x')

        buttons = ttk.Frame(self, padding=12)
        buttons.pack(fill='x')
        self.connect_btn = ttk.Button(buttons, text='Conectar', command=self.connect)
        self.connect_btn.pack(side='right', padx=(8, 0))
        self.cancel_btn = ttk.Button(buttons, text='Cancelar', command=self.cancel)
        self.cancel_btn.pack(side='right')

        self.after(100, self.poll)
        self._render_fields()

    def _current_class(self):
        name = self.provider_var.get()
        return next((cls for cls in PROVIDERS if cls.name == name), PROVIDERS[0])

    def _save_current_raw(self):
        for key, (spec, var) in self.fields.items():
            if not spec.secret:
                self.raw[self.active_id][key] = var.get()

    def _on_provider_change(self, event=None):
        if self.busy:
            active = next(cls for cls in PROVIDERS if cls.id == self.active_id)
            self.provider_var.set(active.name)
            return
        self._save_current_raw()
        self.active_id = self._current_class().id
        self._render_fields()

    def _render_fields(self):
        for child in self.form.winfo_children():
            child.destroy()
        self.fields = {}
        cls = self._current_class()
        values = self.raw.get(cls.id, cls.default_settings())
        row = 0
        for spec in cls.connection_fields():
            if spec.kind == 'checkbox':
                var = tk.BooleanVar(value=bool(values.get(spec.key, False)))
                tk.Checkbutton(
                    self.form,
                    text=spec.label,
                    variable=var,
                    bg='#142438',
                    fg='#ffffff',
                    activebackground='#142438',
                    activeforeground='#ffffff',
                    selectcolor='#20344a',
                    highlightthickness=0,
                    font=('Segoe UI', 10),
                    anchor='w',
                ).grid(row=row, column=0, columnspan=2, padx=8, pady=6, sticky='ew')
            elif spec.kind == 'choice':
                default = spec.choices[0] if spec.choices else ''
                var = tk.StringVar(value=str(values.get(spec.key, default)))
                ttk.Label(self.form, text=spec.label).grid(row=row, column=0, padx=8, pady=5, sticky='w')
                ttk.Combobox(
                    self.form,
                    textvariable=var,
                    values=spec.choices,
                    state='readonly',
                    width=spec.width,
                ).grid(row=row, column=1, padx=(0, 8), pady=5, sticky='ew')
            else:
                value = '' if spec.secret else str(values.get(spec.key, ''))
                var = tk.StringVar(value=value)
                ttk.Label(self.form, text=spec.label).grid(row=row, column=0, padx=8, pady=5, sticky='w')
                ttk.Entry(
                    self.form,
                    textvariable=var,
                    width=spec.width,
                    show='*' if spec.secret else '',
                ).grid(row=row, column=1, padx=(0, 8), pady=5, sticky='ew')
            self.fields[spec.key] = (spec, var)
            row += 1
        try:
            cls.check_available()
            self.dep_var.set('')
            self.connect_btn.configure(state='normal')
        except ProviderError as exc:
            self.dep_var.set(str(exc))
            self.connect_btn.configure(state='disabled')

    def _set_busy(self, busy):
        self.busy = busy
        if busy:
            self.provider_combo.configure(state='disabled')
            self.connect_btn.configure(state='disabled')
            for widget in self.form.winfo_children():
                if isinstance(widget, (ttk.Entry, tk.Entry, ttk.Combobox, tk.Checkbutton)):
                    try:
                        widget.configure(state='disabled')
                    except tk.TclError:
                        pass
        else:
            self.provider_combo.configure(state='readonly')
            for widget in self.form.winfo_children():
                if isinstance(widget, ttk.Combobox):
                    widget.configure(state='readonly')
                elif isinstance(widget, (ttk.Entry, tk.Entry)):
                    widget.configure(state='normal')
                elif isinstance(widget, tk.Checkbutton):
                    widget.configure(state='normal')
            cls = self._current_class()
            try:
                cls.check_available()
                self.dep_var.set('')
                self.connect_btn.configure(state='normal')
            except ProviderError as exc:
                self.dep_var.set(str(exc))
                self.connect_btn.configure(state='disabled')

    def _collect(self):
        cls = self._current_class()
        raw = {}
        secrets = {}
        for key, (spec, var) in self.fields.items():
            if spec.secret:
                secrets[key] = var.get()
            else:
                raw[key] = var.get()
        return cls, raw, secrets

    def connect(self):
        if self.busy:
            return
        cls, raw, secrets = self._collect()
        try:
            cls.check_available()
            settings = cls.normalize_settings(raw)
        except ProviderError as exc:
            self.status_var.set(str(exc))
            messagebox.showwarning('Conexión', str(exc), parent=self)
            return
        self._save_current_raw()
        provider = cls(settings, secrets=secrets)
        self._set_busy(True)
        self.status_var.set(f'Conectando con {cls.name}…')

        def worker():
            try:
                provider.test_connection()
                dates = provider.list_capture_dates()
                self.q.put(('ok', provider, dates))
            except Exception as exc:
                self.q.put(('error', str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        if self.closed:
            return
        try:
            kind, *payload = self.q.get_nowait()
        except queue.Empty:
            self.after(100, self.poll)
            return
        self.busy = False
        if kind == 'ok':
            provider, dates = payload
            self.closed = True
            self.destroy()
            self.on_success(provider, dates)
            return
        message = payload[0]
        self._set_busy(False)
        self.status_var.set('Error')
        messagebox.showerror(self._current_class().name, message, parent=self)
        self.after(100, self.poll)

    def cancel(self):
        if self.closed:
            return
        self.closed = True
        self.destroy()
        if self.on_cancel:
            self.on_cancel()
