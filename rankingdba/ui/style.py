from tkinter import ttk


def apply_style(root):
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', background='#142438', foreground='#e2e8f0', fieldbackground='#20344a')
    style.configure(
        'Treeview',
        background='#0c1829',
        fieldbackground='#0c1829',
        foreground='#e2e8f0',
        rowheight=30,
        font=('Segoe UI', 10),
    )
    style.map('Treeview', background=[('selected', '#176b96')])
    style.configure('Treeview.Heading', font=('Segoe UI', 10, 'bold'))
    style.configure('TCheckbutton', background='#142438', foreground='#e2e8f0')
    style.map(
        'TCheckbutton',
        background=[('active', '#20344a')],
        foreground=[('active', '#ffffff'), ('!disabled', '#e2e8f0')],
    )
    style.configure('TCombobox', foreground='#111827', fieldbackground='#e2e8f0')
    return style
