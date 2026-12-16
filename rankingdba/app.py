import csv
import queue
import threading
import tkinter as tk
from collections import OrderedDict
from tkinter import filedialog, messagebox, ttk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator

from . import __version__
from .config import CONFIG_PATH, default_config, read_config, remember_provider, save_config
from .models import ColumnSpec, compare_statements, daily_rows, format_value
from .ui.connection import ConnectionDialog
from .ui.style import apply_style


class App:
    def __init__(self, root, provider, dates, config=None, config_file=None):
        self.root = root
        self.provider = provider
        self.dates = list(dates)
        self.config_data = config if config is not None else default_config()
        self.config_file = CONFIG_PATH if config_file is None else config_file
        self.session_id = 0
        self.q = queue.Queue()
        self.busy = False
        self.rows = []
        self.visible = []
        self.page = 0
        self.history_cache = OrderedDict()
        self.cache_limit = 24
        self.loaded_day = None
        self.rank_metric = provider.default_metric()
        self.rank_source = provider.default_source()
        self._windows = []
        self._poll_after_id = None
        self.connection_dialog_open = False
        self.source_var = tk.StringVar(value='')
        self.metric_var = tk.StringVar(value='')
        self.search = tk.StringVar()
        self.date = tk.StringVar()

        self.root.title(f'RankingDBA v{__version__} — {provider.display_target()}')
        self.root.geometry('1250x760')
        self.root.configure(bg='#0c1829')
        apply_style(self.root)

        top = ttk.Frame(root, padding=8)
        top.pack(fill='x')
        ttk.Label(top, text='RANKING DBA', font=('Segoe UI', 20, 'bold')).pack(side='left')
        self.connection_btn = ttk.Button(top, text='Cambiar conexión/proveedor', command=self.change_connection)
        self.connection_btn.pack(side='right')
        self.capture_btn = ttk.Button(top, text='Capturar ahora', command=self.capture_now)
        if provider.supports_capture:
            self.capture_btn.pack(side='right', padx=(0, 8))

        bar = ttk.Frame(root, padding=8)
        bar.pack(fill='x')
        ttk.Label(bar, text='Captura').pack(side='left', padx=4)
        self.datebox = ttk.Combobox(bar, textvariable=self.date, values=[], state='readonly', width=26)
        self.datebox.pack(side='left')
        ttk.Button(bar, text='Consultar', command=self.load).pack(side='left', padx=8)
        self.source_label = ttk.Label(bar, text='Agrupar por:')
        self.source_combo = ttk.Combobox(
            bar,
            textvariable=self.source_var,
            values=[],
            state='readonly',
            width=22,
        )
        self.source_combo.bind('<<ComboboxSelected>>', self._on_source_change)
        self.metric_label = ttk.Label(bar, text='Métrica:')
        self.metric_combo = ttk.Combobox(
            bar,
            textvariable=self.metric_var,
            values=[],
            state='readonly',
            width=22,
        )
        self.metric_combo.bind('<<ComboboxSelected>>', self._on_metric_change)

        f = ttk.Frame(root, padding=8)
        f.pack(fill='x')
        self.search_label = ttk.Label(f, text=provider.search_label)
        self.search_label.pack(side='left')
        ttk.Entry(f, textvariable=self.search, width=45).pack(side='left')
        self.search.trace_add('write', lambda *_: self.filter())
        ttk.Button(f, text='Exportar CSV', command=self.export).pack(side='right')

        grid = ttk.Frame(root)
        grid.pack(fill='both', expand=True, padx=8)
        grid.rowconfigure(0, weight=1)
        grid.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(grid, show='headings')
        self.tree.grid(row=0, column=0, sticky='nsew')
        vs = ttk.Scrollbar(grid, orient='vertical', command=self.tree.yview)
        vs.grid(row=0, column=1, sticky='ns')
        hs = ttk.Scrollbar(grid, orient='horizontal', command=self.tree.xview)
        hs.grid(row=1, column=0, sticky='ew')
        self.tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        self.tree.tag_configure('even', background='#0c1829')
        self.tree.tag_configure('odd', background='#15263a')
        self.tree.bind('<Double-1>', self.detail)

        bottom = ttk.Frame(root, padding=8)
        bottom.pack(fill='x')
        ttk.Button(bottom, text='Anterior', command=lambda: self.move(-1)).pack(side='left')
        ttk.Button(bottom, text='Siguiente', command=lambda: self.move(1)).pack(side='left')
        self.status = tk.StringVar(value='Conecta al motor para comenzar')
        ttk.Label(bottom, textvariable=self.status).pack(side='left', padx=12)
        self.capture_info = tk.StringVar(value=provider.initial_capture_info)
        ttk.Label(bottom, textvariable=self.capture_info, foreground='#86efac').pack(side='right', padx=8)

        self._configure_provider_ui()
        self._remember_provider(provider)
        self._set_dates(self.dates)
        self.status.set('Conectado')
        self.render()
        self.root.bind('<Destroy>', self._on_root_destroy, add='+')
        self._schedule_poll()
        if self.dates:
            self.load()

    def _remember_provider(self, provider):
        self.config_data = remember_provider(self.config_data, provider)
        try:
            save_config(self.config_data, self.config_file)
        except OSError:
            messagebox.showwarning(
                'Configuración',
                'Conectado, pero no se pudo guardar la última conexión.',
            )

    def _configure_provider_ui(self):
        sources = self.provider.ranking_sources()
        if not any(s.key == self.rank_source for s in sources):
            self.rank_source = sources[0].key
        if len(sources) > 1:
            self.source_label.pack(side='left', padx=(12, 4))
            self.source_combo.pack(side='left')
            self.source_combo['values'] = [s.label for s in sources]
            selected = next(
                (s.label for s in sources if s.key == self.rank_source),
                sources[0].label,
            )
            self.source_var.set(selected)
        else:
            self.source_label.pack_forget()
            self.source_combo.pack_forget()
            self.source_var.set(sources[0].label)

        metrics = self.provider.metrics()
        if len(metrics) > 1:
            self.metric_label.pack(side='left', padx=(12, 4))
            self.metric_combo.pack(side='left')
            self.metric_combo['values'] = [m.label for m in metrics]
            selected = next(
                (m.label for m in metrics if m.key == self.rank_metric),
                metrics[0].label,
            )
            self.metric_var.set(selected)
        else:
            self.metric_label.pack_forget()
            self.metric_combo.pack_forget()

        self.search_label.configure(
            text=self.provider.search_label_for_source(self.rank_source)
        )
        if self.provider.supports_capture:
            if not self.capture_btn.winfo_manager():
                self.capture_btn.pack(side='right', padx=(0, 8))
        else:
            self.capture_btn.pack_forget()

        metric_cols = self.provider.ranking_columns()
        columns = ['pos', 'prev_pos', 'delta', 'nombre'] + [c.key for c in metric_cols]
        self.tree.configure(columns=columns)
        headings = {
            'pos': ('Ranking actual', 105, 'center'),
            'prev_pos': ('Ranking anterior', 115, 'center'),
            'delta': ('Variación', 100, 'center'),
            'nombre': (
                self.provider.object_label_for_source(self.rank_source),
                300,
                'w',
            ),
        }
        for key, (title, width, anchor) in headings.items():
            self.tree.heading(key, text=title)
            self.tree.column(
                key,
                width=width,
                minwidth=65,
                stretch=key in ('nombre', 'txt'),
                anchor=anchor,
            )
        for col in metric_cols:
            self.tree.heading(col.key, text=col.title)
            self.tree.column(
                col.key,
                width=col.width,
                minwidth=65,
                stretch=col.key in ('nombre', 'txt'),
                anchor=col.anchor,
            )
        self.capture_info.set(self.provider.initial_capture_info)

    def _set_dates(self, dates):
        self.dates = list(dates)
        self.datebox['values'] = [str(d) for d in self.dates]
        if self.dates:
            self.datebox.current(0)
            self.date.set(str(self.dates[0]))
        else:
            self.date.set('')

    def _on_metric_change(self, event=None):
        label = self.metric_var.get()
        metric = next((m for m in self.provider.metrics() if m.label == label), None)
        if metric is None:
            return
        if self.busy:
            current_label = next(
                (m.label for m in self.provider.metrics() if m.key == self.rank_metric),
                '',
            )
            self.metric_var.set(current_label)
            return
        self.rank_metric = metric.key
        self.history_cache.clear()
        if self.dates:
            self.load()

    def _update_source_labels(self):
        self.search_label.configure(
            text=self.provider.search_label_for_source(self.rank_source)
        )
        self.tree.heading(
            'nombre',
            text=self.provider.object_label_for_source(self.rank_source),
        )

    def _on_source_change(self, event=None):
        label = self.source_var.get()
        source = next(
            (s for s in self.provider.ranking_sources() if s.label == label),
            None,
        )
        if source is None:
            return
        if self.busy:
            current_label = next(
                (s.label for s in self.provider.ranking_sources() if s.key == self.rank_source),
                '',
            )
            self.source_var.set(current_label)
            return
        self.rank_source = source.key
        self._update_source_labels()
        self.history_cache.clear()
        self.rows = []
        self.visible = []
        self.page = 0
        if self.dates:
            self.load()
        else:
            self.render()

    def current_metric_key(self):
        return self.rank_metric

    def change_connection(self):
        if self.connection_dialog_open:
            return
        self.connection_dialog_open = True
        config = read_config(self.config_file)

        def on_success(provider, dates):
            self.connection_dialog_open = False
            self.apply_connection(provider, dates)

        def on_cancel():
            self.connection_dialog_open = False

        ConnectionDialog(self.root, config, on_success=on_success, on_cancel=on_cancel)

    def apply_connection(self, provider, dates):
        self.session_id += 1
        self.provider = provider
        self.dates = list(dates)
        self.rank_metric = provider.default_metric()
        self.rank_source = provider.default_source()
        self.busy = False
        while True:
            try:
                self.q.get_nowait()
            except queue.Empty:
                break
        self._close_windows()
        self.history_cache.clear()
        self.rows = []
        self.visible = []
        self.page = 0
        self.loaded_day = None
        self.root.title(f'RankingDBA v{__version__} — {provider.display_target()}')
        self._configure_provider_ui()
        self._remember_provider(provider)
        self._set_dates(self.dates)
        self.status.set('Conectado')
        self.render()
        if self.dates:
            self.load()

    def _close_windows(self):
        for win in list(self._windows):
            try:
                if win.winfo_exists():
                    win.destroy()
            except tk.TclError:
                pass
        self._windows = []

    def _track_window(self, win):
        self._windows.append(win)

        def forget(event):
            if event.widget is win and win in self._windows:
                self._windows.remove(win)

        win.bind('<Destroy>', forget, add='+')

    def capture_now(self):
        if self.busy or not self.provider.supports_capture:
            return
        confirmed = messagebox.askyesno(
            'Capturar ahora',
            f'¿Ejecutar una captura ahora en {self.provider.name}?\n\n'
            'Varias capturas del mismo día se suman bajo la semántica actual.',
            parent=self.root,
        )
        if not confirmed:
            return

        def work():
            message = self.provider.capture()
            dates = self.provider.list_capture_dates()
            return message, dates

        self.run('capture', work)

    def _after_capture(self, message, dates):
        messagebox.showinfo('Captura completada', message, parent=self.root)
        self._set_dates(dates)
        self.rows = []
        self.visible = []
        self.page = 0
        self.history_cache.clear()
        self.status.set(message)
        self.render()
        if self.dates:
            self.load()

    def run(self, kind, fn, on_error=None):
        if self.busy:
            return False
        self.busy = True
        self.status.set(f'Consultando {self.provider.name}…')
        session_id = self.session_id

        def worker():
            try:
                self.q.put((session_id, kind, fn()))
            except Exception as exc:
                self.q.put((session_id, 'error', (str(exc), on_error)))

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _schedule_poll(self):
        try:
            self._poll_after_id = self.root.after(100, self.poll)
        except tk.TclError:
            self._poll_after_id = None

    def _on_root_destroy(self, event=None):
        if event is not None and event.widget is not self.root:
            return
        if getattr(self, '_poll_after_id', None) is not None:
            try:
                self.root.after_cancel(self._poll_after_id)
            except tk.TclError:
                pass
            self._poll_after_id = None

    def poll(self):
        self._poll_after_id = None
        while True:
            try:
                session_id, kind, data = self.q.get_nowait()
            except queue.Empty:
                break
            if session_id != self.session_id:
                continue
            self.busy = False
            if kind == 'error':
                self.status.set('Error')
                message, callback = data
                if callback:
                    callback()
                messagebox.showerror(self.provider.name, message)
            elif kind == 'rows':
                self.rows, info = data
                self.capture_info.set(info)
                self.cache_put(self.loaded_day, self.rows)
                self.filter()
            elif kind == 'history':
                selected, metric_key, rows = data
                self.status.set('Historial cargado')
                self.show_history(selected, metric_key, rows)
            elif kind == 'statement_history':
                selected, detail_row, rows = data
                self.status.set('Historial de sentencia cargado')
                self.show_statement_history(selected, detail_row, rows)
            elif kind == 'detail':
                selected, rows = data
                self.status.set('Detalle cargado')
                self.show_detail(selected, rows)
            elif kind == 'detail_nav':
                callback, result = data
                self.status.set('Detalle cargado')
                callback(*result)
            elif kind == 'capture':
                message, dates = data
                self._after_capture(message, dates)
        self._schedule_poll()

    def load(self):
        if not self.dates or self.busy:
            return
        idx = self.datebox.current()
        if idx < 0:
            idx = 0
        day = self.dates[idx]
        self.loaded_day = day
        self.capture_info.set(self.provider.loading_capture_info)
        self.run(
            'rows',
            lambda: (self.fetch_comparison(day), self.fetch_capture_info(day)),
            lambda: self.capture_info.set(self.provider.initial_capture_info),
        )

    def fetch_capture_info(self, day):
        return self.provider.fetch_capture_info(day)

    def fetch_comparison(self, day):
        current = self.fetch_day(day)
        previous = max((x for x in self.dates if x < day), default=None)
        prior = (
            {r.get('clave', r.get('nombre')): r['pos'] for r in self.fetch_day(previous)}
            if previous is not None
            else {}
        )
        result = []
        for row in current:
            key = row.get('clave', row.get('nombre'))
            result.append(
                dict(
                    row,
                    prev_pos=prior.get(key),
                    prev_day=previous,
                    delta=row['pos'] - prior[key] if key in prior else None,
                )
            )
        return result

    def fetch_day(self, day):
        return daily_rows(
            self.provider.fetch_ranking(day, self.current_metric_key(), self.rank_source),
            day,
        )

    def filter(self):
        term = self.search.get().lower()
        self.visible = [
            r for r in self.rows
            if term in (r.get('nombre') or '').lower()
        ]
        self.page = 0
        self.render()

    def move(self, n):
        self.page = max(0, min(self.page + n, max(0, (len(self.visible) - 1) // 500)))
        self.render()

    def render(self):
        self.tree.delete(*self.tree.get_children())
        metric_cols = self.provider.ranking_columns()
        missing = self.provider.missing_text
        page_rows = self.visible[self.page * 500:(self.page + 1) * 500]
        for i, r in enumerate(page_rows, self.page * 500):
            delta = r.get('delta')
            if delta is not None:
                delta_text = '+' + str(delta) if delta > 0 else str(delta)
            else:
                delta_text = 'Nuevo' if r.get('prev_day') is not None else missing
            values = [
                r['pos'],
                r.get('prev_pos') if r.get('prev_pos') is not None else missing,
                delta_text,
                r.get('nombre') or '(sin nombre)',
            ]
            for col in metric_cols:
                values.append(format_value(r.get(col.key), col.kind, missing))
            self.tree.insert(
                '',
                'end',
                iid=str(i),
                values=values,
                tags=('odd' if i % 2 else 'even',),
            )
        status = f'{len(self.visible):,} visibles / {len(self.rows):,} ranking | página {self.page + 1}'
        if self.rows and self.rows[0].get('prev_day'):
            status += f" | Comparación: {self.rows[0]['prev_day']}"
        self.status.set(status)

    def cache_put(self, key, value):
        self.history_cache[key] = value
        self.history_cache.move_to_end(key)
        while len(self.history_cache) > self.cache_limit:
            self.history_cache.popitem(last=False)

    def detail(self, event):
        sel = self.tree.identify_row(event.y)
        if not sel or self.busy:
            return
        selected = self.visible[int(sel)]
        self.run('detail', lambda: self.fetch_detail(selected))

    def fetch_detail(self, selected):
        day = selected['FechaCaptura']
        previous = selected.get('prev_day')
        metric_key = self.current_metric_key()

        def fetch(capture_day):
            return self.provider.fetch_detail_day(selected, capture_day, metric_key)

        current = fetch(day)
        prior = fetch(previous) if previous is not None else []
        rows = compare_statements(
            current,
            prior,
            metric_key=self.provider.detail_compare_key(metric_key),
            previous_key=self.provider.previous_key,
            key_field=self.provider.detail_key_field,
        )
        return selected, rows

    def show_detail(self, selected, rows):
        win = tk.Toplevel(self.root)
        self._track_window(win)
        win.title(self.provider.detail_title)
        win.geometry('1450x820')
        win.configure(bg='#142438')
        ttk.Label(
            win,
            text=str(selected.get('nombre') or '(sin nombre)'),
            font=('Segoe UI', 16, 'bold'),
            wraplength=1350,
        ).pack(padx=10, pady=8, anchor='w')
        bar = ttk.Frame(win, padding=8)
        bar.pack(fill='x')
        dates = sorted(set(self.dates))
        session_id = self.session_id
        metric_key = self.current_metric_key()
        specs = [
            ColumnSpec('pos', 'Ranking actual', 105, 'center', 'rank'),
            ColumnSpec('prev_pos', 'Ranking anterior', 115, 'center', 'rank'),
            ColumnSpec('delta', 'Variación', 90, 'center', 'delta'),
        ] + list(self.provider.detail_columns(metric_key))
        keys = [spec.key for spec in specs]
        titles = [spec.title for spec in specs]
        widths = [spec.width for spec in specs]
        missing = self.provider.missing_text

        def detail_value(row, spec):
            value = row.get(spec.key)
            if spec.kind == 'delta':
                if value is not None:
                    return f'{value:+d}' if value else '0'
                return 'Nuevo' if selected.get('prev_day') else missing
            if spec.kind == 'sqltext':
                return ' '.join((value or '').split())
            if spec.kind == 'rank':
                return value if value is not None else missing
            return format_value(value, spec.kind, missing)

        left = ttk.Button(bar, text='◀', width=4, command=lambda: navigate(-1))
        left.pack(side='left', padx=(0, 5))
        date_label = ttk.Label(bar)
        date_label.pack(side='left')
        right = ttk.Button(bar, text='▶', width=4, command=lambda: navigate(1))
        right.pack(side='left', padx=5)

        def update_nav():
            idx = dates.index(selected['FechaCaptura'])
            left.configure(state='normal' if idx > 0 else 'disabled')
            right.configure(state='normal' if idx < len(dates) - 1 else 'disabled')
            date_label.configure(
                text=(
                    f"Captura: {selected['FechaCaptura']}  |  "
                    f"Comparación: {selected.get('prev_day') or 'Sin captura anterior'}  |  "
                    f'{len(rows)} sentencias'
                )
            )

        def navigate(step):
            if self.busy:
                return
            if self.session_id != session_id:
                messagebox.showinfo(
                    'Ranking',
                    'La conexión cambió. Abra nuevamente el detalle.',
                    parent=win,
                )
                return
            idx = dates.index(selected['FechaCaptura']) + step
            if not 0 <= idx < len(dates):
                return
            target = dict(
                selected,
                FechaCaptura=dates[idx],
                prev_day=dates[idx - 1] if idx else None,
            )
            left.configure(state='disabled')
            right.configure(state='disabled')
            export_btn.configure(state='disabled')
            history_btn.configure(state='disabled')
            date_label.configure(text='Consultando captura ' + str(dates[idx]) + '…')

            def restore():
                if win.winfo_exists():
                    update_nav()
                    export_btn.configure(state='normal')
                    history_btn.configure(state='normal')

            def apply(new_selected, new_rows):
                nonlocal selected, rows
                if not win.winfo_exists():
                    return
                selected, rows = new_selected, new_rows
                populate()
                restore()

            self.run('detail_nav', lambda: (apply, self.fetch_detail(target)), restore)

        history_btn = ttk.Button(
            bar,
            text=self.provider.history_button_label,
            command=lambda: self.history(selected),
        )
        history_btn.pack(side='right')

        def export_detail():
            path = filedialog.asksaveasfilename(
                parent=win,
                defaultextension='.csv',
                filetypes=[('CSV', '*.csv')],
            )
            if path:
                self._write_csv(
                    path,
                    self.provider.detail_csv_fields(metric_key),
                    self.provider.detail_csv_rows(selected, rows, metric_key),
                )

        export_btn = ttk.Button(bar, text='Exportar CSV', command=export_detail)
        export_btn.pack(side='right', padx=8)

        grid = ttk.Frame(win)
        grid.pack(fill='both', expand=True, padx=8)
        grid.rowconfigure(0, weight=1)
        grid.columnconfigure(0, weight=1)
        tree = ttk.Treeview(grid, columns=keys, show='headings', selectmode='browse')
        for spec in specs:
            tree.heading(spec.key, text=spec.title)
            tree.column(
                spec.key,
                width=spec.width,
                minwidth=65,
                stretch=spec.kind == 'sqltext' or spec.key in ('txt', 'origen'),
                anchor=spec.anchor,
            )
        tree.grid(row=0, column=0, sticky='nsew')
        vs = ttk.Scrollbar(grid, orient='vertical', command=tree.yview)
        vs.grid(row=0, column=1, sticky='ns')
        hs = ttk.Scrollbar(grid, orient='horizontal', command=tree.xview)
        hs.grid(row=1, column=0, sticky='ew')
        tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        tree.tag_configure('better', foreground='#86efac')
        tree.tag_configure('worse', foreground='#fca5a5')

        ttk.Label(
            win,
            text=self.provider.statement_panel_label,
            font=('Segoe UI', 11, 'bold'),
        ).pack(anchor='w', padx=10, pady=(8, 2))
        panel = ttk.Frame(win)
        panel.pack(fill='both', padx=8, pady=(0, 8))
        txt = tk.Text(
            panel,
            height=12,
            wrap='none',
            bg='#0c1829',
            fg='white',
            font=('Consolas', 10),
        )
        txt.grid(row=0, column=0, sticky='nsew')
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(0, weight=1)
        sy = ttk.Scrollbar(panel, command=txt.yview)
        sy.grid(row=0, column=1, sticky='ns')
        sx = ttk.Scrollbar(panel, orient='horizontal', command=txt.xview)
        sx.grid(row=1, column=0, sticky='ew')
        txt.configure(yscrollcommand=sy.set, xscrollcommand=sx.set, state='disabled')

        def reveal(event=None):
            sel = tree.selection()
            if not sel:
                return
            txt.configure(state='normal')
            txt.delete('1.0', 'end')
            txt.insert('1.0', rows[int(sel[0])].get('txt') or '(sin texto)')
            txt.configure(state='disabled')

        tree.bind('<<TreeviewSelect>>', reveal)

        def open_statement(event):
            iid = tree.identify_row(event.y)
            if iid and tree.identify_region(event.x, event.y) == 'cell':
                self.statement_history(selected, rows[int(iid)])

        tree.bind('<Double-1>', open_statement)

        def populate():
            tree.delete(*tree.get_children())
            txt.configure(state='normal')
            txt.delete('1.0', 'end')
            txt.configure(state='disabled')
            for i, r in enumerate(rows):
                delta = r.get('delta')
                tag = 'better' if delta is not None and delta > 0 else 'worse' if delta is not None and delta < 0 else ''
                values = [detail_value(r, spec) for spec in specs]
                tree.insert('', 'end', iid=str(i), values=values, tags=(tag,) if tag else ())
            tree.yview_moveto(0)
            if rows:
                tree.selection_set('0')
                reveal()

        populate()
        update_nav()

    def statement_history(self, selected, detail_row):
        if self.busy:
            return
        self.run(
            'statement_history',
            lambda: (
                selected,
                detail_row,
                self.provider.fetch_statement_history(selected, detail_row),
            ),
        )

    def show_statement_history(self, selected, detail_row, rows):
        win = tk.Toplevel(self.root)
        self._track_window(win)
        win.title(self.provider.statement_history_title)
        win.geometry('1250x720')
        win.configure(bg='#142438')
        name = selected.get('nombre')
        statement = detail_row.get('txt')
        ttk.Label(
            win,
            text=name or '(sin nombre)',
            font=('Segoe UI', 15, 'bold'),
            wraplength=1150,
        ).pack(anchor='w', padx=10, pady=8)
        panel = ttk.Frame(win)
        panel.pack(fill='x', padx=10)
        panel.columnconfigure(0, weight=1)
        txt = tk.Text(
            panel,
            height=6,
            wrap='word',
            bg='#0c1829',
            fg='white',
            font=('Consolas', 10),
        )
        txt.grid(row=0, column=0, sticky='ew')
        sy = ttk.Scrollbar(panel, command=txt.yview)
        sy.grid(row=0, column=1, sticky='ns')
        txt.configure(yscrollcommand=sy.set)
        txt.insert('1.0', statement or '(sin texto)')
        txt.configure(state='disabled')

        specs = list(self.provider.statement_history_columns())
        keys = [spec.key for spec in specs]
        bar = ttk.Frame(win, padding=8)
        bar.pack(fill='x')
        ttk.Label(
            bar,
            text=f'{len(rows)} capturas históricas | Más reciente primero',
        ).pack(side='left')

        def export_history():
            path = filedialog.asksaveasfilename(
                parent=win,
                defaultextension='.csv',
                filetypes=[('CSV', '*.csv')],
            )
            if path:
                self._write_csv(
                    path,
                    self.provider.statement_history_csv_fields(),
                    self.provider.statement_history_csv_rows(selected, detail_row, rows),
                )

        ttk.Button(bar, text='Exportar CSV', command=export_history).pack(side='right')
        grid = ttk.Frame(win)
        grid.pack(fill='both', expand=True, padx=8, pady=(0, 8))
        grid.rowconfigure(0, weight=1)
        grid.columnconfigure(0, weight=1)
        tree = ttk.Treeview(grid, columns=keys, show='headings')
        for spec in specs:
            tree.heading(spec.key, text=spec.title)
            tree.column(spec.key, width=spec.width, minwidth=90, anchor=spec.anchor)
        tree.grid(row=0, column=0, sticky='nsew')
        vs = ttk.Scrollbar(grid, orient='vertical', command=tree.yview)
        vs.grid(row=0, column=1, sticky='ns')
        hs = ttk.Scrollbar(grid, orient='horizontal', command=tree.xview)
        hs.grid(row=1, column=0, sticky='ew')
        tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        missing = self.provider.missing_text
        for r in rows:
            values = [format_value(r.get(spec.key), spec.kind, missing) for spec in specs]
            tree.insert('', 'end', values=values)

    def history(self, selected):
        if self.busy:
            return
        metric_key = self.current_metric_key()
        self.run(
            'history',
            lambda: (selected, metric_key, self.provider.fetch_history(selected, metric_key)),
        )

    def show_history(self, selected, metric_key, rows):
        if not rows:
            messagebox.showinfo(
                self.provider.history_title_prefix,
                'No hay muestras disponibles.',
            )
            return
        win = tk.Toplevel(self.root)
        self._track_window(win)
        name = selected.get('nombre')
        win.title(f'{self.provider.history_title_prefix} — {name or "(sin nombre)"}')
        win.geometry('1150x850')
        win.configure(bg='#142438')
        ttk.Label(
            win,
            text=str(name or '(sin nombre)'),
            font=('Segoe UI', 15, 'bold'),
            wraplength=1050,
        ).pack(padx=10, pady=(12, 3))
        ttk.Label(
            win,
            text=(
                f"{len(rows)} muestras diarias | "
                f"{rows[0]['FechaCaptura']:%d/%m/%Y} al {rows[-1]['FechaCaptura']:%d/%m/%Y}"
            ),
        ).pack(pady=(0, 8))

        series = list(self.provider.history_series(metric_key))
        fig = Figure(figsize=(11, 8 if len(series) >= 3 else max(4, 2.2 * len(series))), facecolor='#0c1829')
        dates = sorted(set(self.dates) | {r['FechaCaptura'] for r in rows})
        by = {r['FechaCaptura']: r for r in rows}
        x = list(range(len(dates)))
        axes = fig.subplots(len(series), 1, sharex=True)
        if len(series) == 1:
            axes = [axes]
        rank_ax = None
        rank_tip = None
        for ax, item in zip(axes, series):
            ax.set_facecolor('#142438')
            values = [
                float(by[d][item.key])
                if d in by and by[d].get(item.key) is not None
                else float('nan')
                for d in dates
            ]
            ax.plot(x, values, marker='o', markersize=4, linewidth=2, color=item.color)
            ax.set_title(item.title, color='white', fontsize=13, pad=10)
            ax.tick_params(colors='white', labelsize=9)
            ax.grid(alpha=.16)
            ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f'{v:,.0f}'.replace(',', '.')))
            ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
            ax.set_ylim(bottom=0)
            if item.key == 'pos':
                ax.yaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
                max_pos = max((r.get('pos') for r in rows if r.get('pos') is not None), default=1)
                ax.set_ylim(max(2, max_pos * 1.10), 1)
                rank_ax = ax
                rank_tip = ax.annotate(
                    '',
                    xy=(0, 0),
                    xytext=(0, 12),
                    textcoords='offset points',
                    ha='center',
                    va='bottom',
                    color='white',
                    fontsize=10,
                    bbox=dict(boxstyle='round,pad=.4', fc='#0c1829', ec='#4ade80'),
                    zorder=10,
                )
                rank_tip.set_visible(False)
            for spine in ax.spines.values():
                spine.set_color('#334155')
        step = max(1, (len(dates) + 11) // 12)
        ticks = sorted(set(range(0, len(dates), step)) | {len(dates) - 1})
        axes[-1].set_xticks(ticks)
        axes[-1].set_xticklabels(
            [dates[i].strftime('%d/%m/%y') for i in ticks],
            rotation=30,
            ha='right',
        )
        axes[-1].set_xlabel('Fecha de captura', color='white')
        fig.tight_layout(pad=2)
        canvas = FigureCanvasTkAgg(fig, master=win)
        canvas.draw()
        canvas.get_tk_widget().pack(fill='both', expand=True)

        if rank_ax is not None and rank_tip is not None:
            def hover_rank(event):
                hit = None
                if event.inaxes is rank_ax and event.x is not None and event.y is not None:
                    candidates = []
                    for i, d in enumerate(dates):
                        if d not in by or by[d].get('pos') is None:
                            continue
                        px, py = rank_ax.transData.transform((i, by[d]['pos']))
                        distance = (px - event.x) ** 2 + (py - event.y) ** 2
                        if distance <= 100:
                            candidates.append((distance, i))
                    if candidates:
                        hit = min(candidates)[1]
                if hit is None:
                    if rank_tip.get_visible():
                        rank_tip.set_visible(False)
                        canvas.draw_idle()
                    return
                pos = by[dates[hit]]['pos']
                xy = (hit, pos)
                if rank_tip.get_visible() and rank_tip.xy == xy:
                    return
                rank_tip.xy = xy
                rank_tip.set_text(f'Puesto {pos:,}'.replace(',', '.'))
                px, py = rank_ax.transData.transform(xy)
                rank_tip.set_position((0, -12 if py > rank_ax.bbox.ymax - 35 else 12))
                rank_tip.set_va('top' if py > rank_ax.bbox.ymax - 35 else 'bottom')
                rank_tip.set_ha(
                    'left'
                    if px < rank_ax.bbox.xmin + 55
                    else 'right'
                    if px > rank_ax.bbox.xmax - 55
                    else 'center'
                )
                rank_tip.set_visible(True)
                canvas.draw_idle()

            canvas.mpl_connect('motion_notify_event', hover_rank)
            canvas.mpl_connect('figure_leave_event', hover_rank)
        ttk.Label(win, text=self.provider.ranking_note(metric_key, selected.get('fuente'))).pack(pady=(0, 8))

    @staticmethod
    def _write_csv(path, fields, rows):
        with open(path, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.DictWriter(
                f,
                fieldnames=list(fields),
                delimiter=';',
                extrasaction='ignore',
            )
            writer.writeheader()
            writer.writerows(rows)

    def export(self):
        if not self.visible:
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension='.csv',
            filetypes=[('CSV', '*.csv')],
        )
        if path:
            self._write_csv(
                path,
                self.provider.ranking_csv_fields(),
                self.visible,
            )


def main():
    root = tk.Tk()
    root.withdraw()
    config_file = CONFIG_PATH
    config = read_config(config_file)

    def connected(provider, dates):
        App(root, provider, dates, config=config, config_file=config_file)
        root.deiconify()

    def cancelled():
        root.destroy()

    ConnectionDialog(root, config, on_success=connected, on_cancel=cancelled)
    root.mainloop()


if __name__ == '__main__':
    main()
