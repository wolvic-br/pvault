"""Janela para encontrar, revisar e apagar fotos duplicadas ou parecidas dentro de zips.

Uso: dê dois cliques em iniciar.bat (ou rode: py fotos_duplicadas.py).
"""

import io
import multiprocessing
import os
import queue
import sys
import threading
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

import dedup_core as core

CARD_W = 262
F_ALL, F_TODO, F_EXACT, F_SIMILAR, F_MARKED, F_UNMARKED = (
    "Todos os grupos", "Ainda não revisados", "Só idênticas", "Só parecidas",
    "Com fotos marcadas", "Sem nada marcado")
FILTERS = [F_ALL, F_TODO, F_EXACT, F_SIMILAR, F_MARKED, F_UNMARKED]
TEXT_INPUTS = {"Entry", "TEntry", "Spinbox", "TSpinbox", "TCombobox", "Text"}
RED, GREEN, GRAY = "#d93025", "#188038", "#c8c8c8"


def fmt_bytes(n: int) -> str:
    if n >= 2**30:
        return f"{n / 2**30:.2f} GB".replace(".", ",")
    if n >= 2**20:
        return f"{n / 2**20:.1f} MB".replace(".", ",")
    return f"{max(1, round(n / 1024))} KB"


def plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Fotos duplicadas nos zips")
        self.geometry("1320x840")
        self.minsize(900, 560)
        self.catalog: core.Catalog | None = None
        self.groups: list[core.Group] = []
        self.view: list[core.Group] = []
        self.current: core.Group | None = None
        self.q: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.busy = False
        self._imgs = []          # mantém referências às miniaturas
        self._cards = []         # (photo, frame, var)
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(150, self._poll)
        if not core.HEIF_OK:
            messagebox.showwarning("HEIC", "O suporte a fotos HEIC (pillow-heif) não está instalado. "
                                           "Essas fotos aparecerão como erro de leitura.")

    # ------------------------------------------------------------------ layout
    def _build(self):
        top = ttk.Frame(self, padding=(8, 8, 8, 4))
        top.pack(fill="x")
        self.btn_folder = ttk.Button(top, text="📁 Escolher os zips…", command=self.choose_folder)
        self.btn_folder.pack(side="left")
        self.lbl_folder = ttk.Label(top, text="Nenhuma pasta escolhida", width=34)
        self.lbl_folder.pack(side="left", padx=8)
        self.btn_scan = ttk.Button(top, text="▶ Analisar fotos", command=self.start_scan)
        self.btn_scan.pack(side="left")
        self.btn_stop = ttk.Button(top, text="■ Parar", command=self.stop_event.set, state="disabled")
        self.btn_stop.pack(side="left", padx=(4, 16))
        ttk.Label(top, text="Semelhança (0 = só idênticas · 10 = padrão):").pack(side="left")
        self.var_thr = tk.IntVar(value=core.DEFAULT_THRESHOLD)
        ttk.Spinbox(top, from_=0, to=24, width=4, textvariable=self.var_thr).pack(side="left", padx=4)
        self.btn_regroup = ttk.Button(top, text="Reagrupar", command=self.start_grouping)
        self.btn_regroup.pack(side="left")

        prog = ttk.Frame(self, padding=(8, 0, 8, 4))
        prog.pack(fill="x")
        self.progress = ttk.Progressbar(prog, mode="determinate", length=320)
        self.progress.pack(side="left")
        self.lbl_status = ttk.Label(prog, text="Clique em “Escolher os zips…” e selecione um dos zips do iCloud.")
        self.lbl_status.pack(side="left", padx=8)

        bottom = ttk.Frame(self, padding=(8, 4, 8, 8))
        bottom.pack(side="bottom", fill="x")
        self.btn_auto = ttk.Button(bottom, text="Marcar todas as cópias idênticas (deixa 1 de cada)",
                                   command=self.mark_all_exact)
        self.btn_auto.pack(side="left")
        self.btn_clear = ttk.Button(bottom, text="Desmarcar tudo", command=self.clear_all)
        self.btn_clear.pack(side="left", padx=6)
        self.btn_apply = ttk.Button(bottom, text="🗑 Apagar as marcadas dos zips…", command=self.open_apply)
        self.btn_apply.pack(side="right")
        self.lbl_marked = ttk.Label(bottom, text="", font=("Segoe UI", 10, "bold"))
        self.lbl_marked.pack(side="right", padx=12)

        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=8)

        left = ttk.Frame(paned)
        frow = ttk.Frame(left)
        frow.pack(fill="x", pady=(0, 4))
        ttk.Label(frow, text="Mostrar:").pack(side="left")
        self.var_filter = tk.StringVar(value=FILTERS[0])
        cb = ttk.Combobox(frow, values=FILTERS, textvariable=self.var_filter, state="readonly", width=22)
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda e: self.refresh_tree())
        self.tree = ttk.Treeview(left, columns=("fotos", "tipo", "marcadas", "revisado"),
                                 show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="Grupo")
        self.tree.heading("fotos", text="Fotos")
        self.tree.heading("tipo", text="Tipo")
        self.tree.heading("marcadas", text="Marcadas")
        self.tree.column("#0", width=170)
        self.tree.column("fotos", width=45, anchor="center")
        self.tree.column("tipo", width=75, anchor="center")
        self.tree.heading("revisado", text="Revisado")
        self.tree.column("marcadas", width=65, anchor="center")
        self.tree.column("revisado", width=65, anchor="center")
        self.tree.tag_configure("rev", foreground="#888888")
        self.tree.tag_configure("allmarked", foreground=RED)
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._on_select())
        # Atalhos: Enter = manter só a sugerida; Espaço = próximo; Delete = marcar todas.
        # Ligados na lista (para anular o comportamento padrão dela) e na janela.
        for key, action in (("<Return>", self.keep_best_and_next), ("<KP_Enter>", self.keep_best_and_next),
                            ("<space>", lambda: self.move(1)), ("<Delete>", self.mark_all_and_next)):
            self.tree.bind(key, lambda e, a=action: self._shortcut(e, a))
            self.bind(key, lambda e, a=action: self._shortcut(e, a))
        paned.add(left, weight=1)

        right = ttk.Frame(paned)
        hdr = ttk.Frame(right)
        hdr.pack(fill="x")
        self.lbl_group = ttk.Label(hdr, text="", font=("Segoe UI", 11, "bold"))
        self.lbl_group.pack(side="left")
        ttk.Label(hdr, text="Clique na foto para ampliar", foreground="#666").pack(side="right")
        actions = ttk.Frame(right)
        actions.pack(side="bottom", fill="x", pady=4)
        ttk.Button(actions, text="◀ Anterior", command=lambda: self.move(-1)).pack(side="left")
        ttk.Button(actions, text="Próximo ▶  (Espaço)", command=lambda: self.move(1)).pack(side="left", padx=4)
        ttk.Button(actions, text="★ Manter só a sugerida  (Enter)",
                   command=self.keep_best_and_next).pack(side="left", padx=(12, 4))
        ttk.Button(actions, text="🗑 Marcar todas  (Delete)",
                   command=self.mark_all_and_next).pack(side="left", padx=4)
        ttk.Button(actions, text="Desmarcar grupo", command=self.unmark_group).pack(side="left", padx=4)

        holder = ttk.Frame(right)
        holder.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(holder, highlightthickness=0, background="#f4f4f4")
        vsb = ttk.Scrollbar(holder, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        vsb.pack(side="left", fill="y")
        self.inner = tk.Frame(self.canvas, background="#f4f4f4")
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self._layout_cards())
        self.canvas.bind("<Enter>", lambda e: self.bind_all("<MouseWheel>", self._on_wheel))
        self.canvas.bind("<Leave>", lambda e: self.unbind_all("<MouseWheel>"))
        paned.add(right, weight=4)

        self._busy_widgets = [self.btn_folder, self.btn_scan, self.btn_regroup, self.btn_auto,
                              self.btn_clear, self.btn_apply]
        self.set_busy(False)
        self._update_marked_label()

    def _on_wheel(self, e):
        self.canvas.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")

    # ------------------------------------------------------------ background
    def set_busy(self, busy: bool):
        self.busy = busy
        for w in self._busy_widgets:
            w.configure(state="disabled" if busy else "normal")
        self.btn_stop.configure(state="normal" if busy else "disabled")
        if not self.catalog:
            for w in self._busy_widgets[1:]:
                w.configure(state="disabled")

    def run_bg(self, fn, *args):
        self.set_busy(True)
        self.stop_event.clear()

        def target():
            try:
                fn(*args)
            except Exception as e:
                self.q.put(("error", f"{e}\n\n{traceback.format_exc()}"))
            finally:
                self.q.put(("idle",))
        threading.Thread(target=target, daemon=True).start()

    def _progress_cb(self, stage, done, total, msg=""):
        self.q.put(("progress", done, total, msg))

    def _poll(self):
        try:
            self._drain_queue()
        except Exception:
            traceback.print_exc()
        finally:
            self.after(150, self._poll)

    def _drain_queue(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "progress":
                    _, done, total, text = msg
                    self.progress.configure(maximum=max(total, 1), value=done)
                    if text:
                        self.lbl_status.configure(text=text)
                elif kind == "status":
                    self.lbl_status.configure(text=msg[1])
                elif kind == "groups":
                    self.groups = msg[1]
                    self.refresh_tree()
                elif kind == "info":
                    messagebox.showinfo(msg[1], msg[2])
                elif kind == "error":
                    messagebox.showerror("Erro", msg[1][:3000])
                elif kind == "idle":
                    self.set_busy(False)
                    self._update_marked_label()
        except queue.Empty:
            pass

    # -------------------------------------------------------------- actions
    def choose_folder(self):
        # Mostra os arquivos .zip (a janela de "escolher pasta" do Windows esconde os
        # arquivos, o que confunde). Basta escolher um: todos os zips da pasta são usados.
        files = filedialog.askopenfilenames(
            title="Selecione os zips do iCloud (basta um: todos os zips da pasta serão usados)",
            filetypes=[("Arquivos zip", "*.zip"), ("Todos os arquivos", "*.*")])
        if not files:
            return
        folder = os.path.dirname(os.path.abspath(files[0]))
        zips = core.list_zips(folder)
        if not zips:
            messagebox.showwarning("Sem zips", "Não encontrei arquivos .zip nesta pasta.")
            return
        if self.catalog:
            self.catalog.close()
        self.catalog = core.Catalog(folder)
        short = folder if len(folder) <= 30 else "…" + folder[-29:]
        self.lbl_folder.configure(text=f"{short}  ({len(zips)} zips)")
        self.groups, self.view = [], []
        self.refresh_tree()
        self.set_busy(False)
        c = self.catalog.counts()
        if c["total"]:
            self.lbl_status.configure(text=f"{plural(c['total'], 'foto já analisada', 'fotos já analisadas')} antes. Clique em "
                                           f"“Analisar fotos” para verificar se falta alguma.")
            self.start_grouping()
        else:
            self.lbl_status.configure(text=f"{len(zips)} zips encontrados. Clique em “Analisar fotos”.")

    def start_scan(self):
        if not self.catalog:
            return
        thr = self._threshold()

        def job():
            r = core.scan(self.catalog, self._progress_cb, self.stop_event)
            groups = core.build_groups(self.catalog, thr, self._progress_cb)
            self.q.put(("groups", groups))
            c = self.catalog.counts()
            parts = [plural(r["total"], "foto nos zips", "fotos nos zips"),
                     plural(len(groups), "grupo de duplicadas/parecidas", "grupos de duplicadas/parecidas")]
            if c["errors"]:
                parts.append(plural(c["errors"], "arquivo não pôde ser lido", "arquivos não puderam ser lidos"))
            if r["stopped"]:
                parts.insert(0, "Análise interrompida (continua de onde parou na próxima vez)")
            self.q.put(("status", " · ".join(parts)))
            if r["bad_zips"]:
                self.q.put(("info", "Zips com problema",
                            "Não consegui abrir:\n\n" + "\n".join(r["bad_zips"])))
        self.run_bg(job)

    def start_grouping(self):
        if not self.catalog:
            return
        thr = self._threshold()

        def job():
            groups = core.build_groups(self.catalog, thr, self._progress_cb)
            self.q.put(("groups", groups))
            self.q.put(("status", plural(len(groups), "grupo", "grupos")
                        + f" de fotos duplicadas ou parecidas (semelhança {thr})."))
        self.run_bg(job)

    def _threshold(self) -> int:
        try:
            return max(0, min(24, int(self.var_thr.get())))
        except (tk.TclError, ValueError):
            return core.DEFAULT_THRESHOLD

    # ------------------------------------------------------------ groups list
    def _filtered(self):
        f = self.var_filter.get()
        g = self.groups
        if f == F_TODO:
            return [x for x in g if not x.reviewed]
        if f == F_EXACT:
            return [x for x in g if x.exact]
        if f == F_SIMILAR:
            return [x for x in g if not x.exact]
        if f == F_MARKED:
            return [x for x in g if x.marked_count]
        if f == F_UNMARKED:
            return [x for x in g if not x.marked_count]
        return list(g)

    def refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        self.view = self._filtered()
        for k, g in enumerate(self.view):
            self.tree.insert("", "end", iid=str(k), text=self._group_title(k, g),
                             values=self._group_values(g), tags=self._group_tags(g))
        self._clear_cards()
        self.current = None
        self.lbl_group.configure(text=f"{len(self.view)} grupos" if self.view else "")
        if self.view:
            # continua de onde parou: primeiro grupo ainda não revisado
            k = next((i for i, g in enumerate(self.view) if not g.reviewed), 0)
            self.tree.selection_set(str(k))
            self.tree.focus(str(k))
            self.tree.see(str(k))
            self.tree.focus_set()
        self._update_marked_label()

    def _shortcut(self, event, action):
        try:
            if self.busy or event.widget.winfo_class() in TEXT_INPUTS:
                return None
            if event.widget.winfo_toplevel() is not self:
                return None  # teclas da janela da foto grande são tratadas por ela
        except (AttributeError, tk.TclError):
            return None
        action()
        return "break"

    def _group_title(self, k, g):
        p = g.photos[0]
        return f"{k + 1}. {p.basename}"

    def _group_values(self, g):
        marked = "todas" if g.all_marked else (g.marked_count or "")
        return (len(g.photos), "idênticas" if g.exact else "parecidas", marked,
                "✓" if g.reviewed else "")

    def _group_tags(self, g):
        if g.all_marked:
            return ("allmarked",)
        return ("rev",) if g.reviewed else ()

    def _refresh_row(self, g=None):
        g = g or self.current
        if g is None or g not in self.view:
            return
        k = self.view.index(g)
        self.tree.item(str(k), values=self._group_values(g), tags=self._group_tags(g))

    def mark_reviewed(self, g):
        if g is None or g.reviewed:
            return
        for p in g.photos:
            p.reviewed = True
        self.catalog.set_reviewed([p.id for p in g.photos])
        self._refresh_row(g)

    def _on_select(self):
        sel = self.tree.selection()
        if not sel:
            return
        g = self.view[int(sel[0])]
        if g is not self.current:
            self.mark_reviewed(self.current)  # ao sair de um grupo, ele conta como revisado
            self.current = g
            self.show_group(g)

    def move(self, step):
        if not self.view:
            return
        sel = self.tree.selection()
        cur = int(sel[0]) if sel else -1
        k = max(0, min(len(self.view) - 1, cur + step))
        if k == cur:
            if step > 0:
                self.mark_reviewed(self.current)
                self._update_header()
                self.lbl_status.configure(text="Este é o último grupo da lista.")
            return
        self.tree.selection_set(str(k))
        self.tree.focus(str(k))
        self.tree.see(str(k))

    # --------------------------------------------------------------- cards
    def _clear_cards(self):
        for _, frame, _ in self._cards:
            frame.destroy()
        self._cards, self._imgs = [], []

    def show_group(self, g: core.Group):
        self._clear_cards()
        self._update_header()
        for i, p in enumerate(g.photos):
            frame = tk.Frame(self.inner, background="white", highlightthickness=3, bd=0)
            data = self.catalog.thumb(p.id)
            img = None
            if data:
                img = ImageTk.PhotoImage(Image.open(io.BytesIO(data)))
                self._imgs.append(img)
            pic = tk.Label(frame, image=img, background="white", cursor="hand2",
                           width=core.THUMB_SIZE, height=core.THUMB_SIZE)
            pic.pack(padx=6, pady=(6, 2))
            pic.bind("<Button-1>", lambda e, idx=i: self.open_viewer(idx))
            if i == 0:
                tk.Label(frame, text="★ sugerida para manter (maior resolução)", foreground=GREEN,
                         background="white", font=("Segoe UI", 9, "bold")).pack()
            var = tk.BooleanVar(value=p.marked)
            tk.Checkbutton(frame, text="Apagar esta foto", variable=var, background="white",
                           activebackground="white", font=("Segoe UI", 10),
                           command=lambda ph=p, v=var: self.set_marks([ph], v.get())).pack(anchor="w", padx=6)
            info = [p.basename, f"{p.width}×{p.height} px · {fmt_bytes(p.size)}"]
            if p.taken_display:
                info.append(f"Data: {p.taken_display}")
            info.append(f"Zip: {p.zip}")
            if p.subfolder:
                info.append(f"Pasta: {p.subfolder}")
            tk.Label(frame, text="\n".join(info), justify="left", anchor="w", background="white",
                     wraplength=CARD_W - 20, font=("Segoe UI", 9)).pack(fill="x", padx=6, pady=(0, 6))
            self._cards.append((p, frame, var))
        self._layout_cards()
        self._paint_cards()
        self.canvas.yview_moveto(0)

    def _update_header(self):
        g = self.current
        if g is None or g not in self.view:
            return
        k = self.view.index(g)
        kind = "idênticas (mesmo conteúdo)" if g.exact else "parecidas"
        done = sum(x.reviewed for x in self.groups)
        self.lbl_group.configure(text=f"Grupo {k + 1} de {len(self.view)}: {len(g.photos)} fotos {kind}"
                                      f"   ·   Revisados: {done} de {len(self.groups)}")

    def _layout_cards(self):
        if not self._cards:
            return
        cols = max(1, self.canvas.winfo_width() // (CARD_W + 12))
        for k, (_, frame, _) in enumerate(self._cards):
            frame.grid(row=k // cols, column=k % cols, padx=6, pady=6, sticky="n")

    def _paint_cards(self):
        for i, (p, frame, var) in enumerate(self._cards):
            var.set(p.marked)
            color = RED if p.marked else (GREEN if i == 0 else GRAY)
            frame.configure(highlightbackground=color, highlightcolor=color)

    # --------------------------------------------------------------- marks
    def set_marks(self, photos, value: bool):
        for p in photos:
            p.marked = value
        self.catalog.set_marked([p.id for p in photos], value)
        self._paint_cards()
        self._refresh_row()
        self._update_marked_label()

    def keep_best_and_next(self):
        g = self.current
        if not g:
            return
        self.set_marks(g.photos[1:], True)
        self.set_marks(g.photos[:1], False)
        self.move(1)

    def mark_all_and_next(self):
        g = self.current
        if not g:
            return
        self.set_marks(g.photos, True)
        self.move(1)

    def unmark_group(self):
        if self.current:
            self.set_marks(self.current.photos, False)

    def mark_all_exact(self):
        if not self.catalog or not messagebox.askyesno(
                "Marcar cópias idênticas",
                "Marcar para apagar todas as cópias exatas (conteúdo idêntico byte a byte), "
                "deixando uma de cada?\n\nNada é apagado ainda: você poderá revisar antes."):
            return
        n = core.mark_exact_copies(self.catalog)
        self.start_grouping()
        self.lbl_status.configure(text=plural(n, "cópia idêntica marcada.", "cópias idênticas marcadas."))

    def clear_all(self):
        if self.catalog and messagebox.askyesno("Desmarcar tudo", "Desmarcar todas as fotos?"):
            self.catalog.clear_marks()
            for g in self.groups:
                for p in g.photos:
                    p.marked = False
            self.refresh_tree()

    def _update_marked_label(self):
        if not self.catalog:
            self.lbl_marked.configure(text="")
            return
        c = self.catalog.counts()
        self.lbl_marked.configure(text=f"{plural(c['marked'], 'foto marcada', 'fotos marcadas')} "
                                       f"({fmt_bytes(c['marked_bytes'])})"
                                  if c["marked"] else "Nenhuma foto marcada")

    # -------------------------------------------------------------- viewer
    def open_viewer(self, idx: int):
        if self.current:
            Viewer(self, self.current, idx)

    # --------------------------------------------------------------- apply
    def open_apply(self):
        if not self.catalog:
            return
        c = self.catalog.counts()
        if not c["marked"]:
            messagebox.showinfo("Nada marcado", "Nenhuma foto está marcada para apagar.")
            return
        ApplyDialog(self, c)

    def run_apply(self, mode, out_folder):
        def job():
            r = core.apply_deletions(self.catalog, mode, out_folder, self._progress_cb)
            groups = core.build_groups(self.catalog, self._threshold(), self._progress_cb)
            self.q.put(("groups", groups))
            where = (f"Os zips novos estão em:\n{out_folder}\n\nSó os zips que tinham fotos "
                     f"marcadas foram gravados lá ({plural(r['zips'], 'zip', 'zips')}); os demais "
                     f"não mudaram. Os originais continuam intactos."
                     if mode == "copy" else
                     plural(r["zips"], "zip foi substituído.", "zips foram substituídos."))
            done = plural(r["removed"], "foto removida", "fotos removidas")
            self.q.put(("status", f"{done} ({fmt_bytes(r['bytes'])})."))
            self.q.put(("info", "Concluído",
                        f"{done} ({fmt_bytes(r['bytes'])}).\n\n{where}\n\n"
                        f"A lista do que foi removido está em:\n{r['log']}"))
        self.run_bg(job)

    def _on_close(self):
        if self.busy and not messagebox.askyesno(
                "Sair", "Uma operação está em andamento. Sair mesmo assim?\n\n"
                        "(A análise continua de onde parou na próxima vez. Uma exclusão em "
                        "andamento deixa os originais intactos.)"):
            return
        self.stop_event.set()
        self.destroy()
        os._exit(0)


class Viewer(tk.Toplevel):
    """Mostra a foto em tamanho grande. ← → navegam no grupo, Espaço marca/desmarca, Esc fecha."""

    def __init__(self, app: App, group: core.Group, idx: int):
        super().__init__(app)
        self.app, self.group, self.idx = app, group, idx
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.max_w, self.max_h = int(sw * 0.85), int(sh * 0.78)
        self.geometry(f"+{int(sw * 0.06)}+{int(sh * 0.04)}")
        self.configure(background="black")
        self.lbl = tk.Label(self, background="black")
        self.lbl.pack()
        self.info = tk.Label(self, background="black", foreground="white", font=("Segoe UI", 11))
        self.info.pack(fill="x", pady=4)
        tk.Label(self, text="← → outra foto do grupo    Espaço: marcar/desmarcar para apagar    Esc: fechar",
                 background="black", foreground="#aaaaaa").pack(pady=(0, 6))
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Left>", lambda e: self.go(-1))
        self.bind("<Right>", lambda e: self.go(1))
        self.bind("<space>", lambda e: self.toggle())
        self.show()
        self.focus_force()

    def show(self):
        p = self.group.photos[self.idx]
        self.configure(cursor="watch")
        self.update_idletasks()
        try:
            im = core.load_full_image(self.app.catalog.folder, p.zip, p.name)
            im.thumbnail((self.max_w, self.max_h), Image.LANCZOS)
            self.photo = ImageTk.PhotoImage(im)
            self.lbl.configure(image=self.photo, text="")
        except Exception as e:
            self.lbl.configure(image="", text=f"Não foi possível abrir: {e}", foreground="white")
        self.configure(cursor="")
        self.title(f"{p.basename} — {self.idx + 1} de {len(self.group.photos)}")
        self._update_info()

    def _update_info(self):
        p = self.group.photos[self.idx]
        state = "MARCADA PARA APAGAR" if p.marked else "será mantida"
        self.info.configure(text=f"{p.basename} · {p.width}×{p.height} · {fmt_bytes(p.size)} · "
                                 f"{p.zip} · {state}",
                            foreground="#ff6b6b" if p.marked else "white")

    def go(self, step):
        self.idx = (self.idx + step) % len(self.group.photos)
        self.show()

    def toggle(self):
        p = self.group.photos[self.idx]
        self.app.set_marks([p], not p.marked)
        self._update_info()


class ApplyDialog(tk.Toplevel):
    def __init__(self, app: App, counts: dict):
        super().__init__(app)
        self.app = app
        self.title("Apagar as fotos marcadas")
        self.transient(app)
        self.resizable(False, False)
        f = ttk.Frame(self, padding=16)
        f.pack(fill="both")
        by_zip = app.catalog.marked_by_zip()
        ttk.Label(f, text=f"{plural(counts['marked'], 'foto marcada', 'fotos marcadas')}, em "
                          f"{plural(len(by_zip), 'zip', 'zips')} "
                          f"({fmt_bytes(counts['marked_bytes'])}).",
                  font=("Segoe UI", 11, "bold")).pack(anchor="w")
        whole = sum(g.all_marked for g in app.groups)
        if whole:
            ttk.Label(f, foreground=RED, wraplength=560, justify="left",
                      text=f"Atenção: em {plural(whole, 'grupo', 'grupos')} todas as fotos estão "
                           f"marcadas, então nenhuma foto "
                           f"{'desse grupo' if whole == 1 else 'desses grupos'} será mantida. Para "
                           f"conferir, cancele e use “Mostrar: Com fotos marcadas” (aparecem em "
                           f"vermelho na lista).").pack(anchor="w", pady=(6, 0))
        ttk.Label(f, wraplength=560, justify="left",
                  text="Um arquivo zip não permite apagar um item no lugar, então cada zip que "
                       "tem fotos marcadas é regravado sem elas. Os vídeos e as outras fotos são "
                       "copiados sem alteração, e cada zip novo é conferido antes de seguir.").pack(
            anchor="w", pady=(6, 10))
        self.mode = tk.StringVar(value="copy")
        ttk.Radiobutton(f, variable=self.mode, value="copy",
                        text="Criar zips novos em outra pasta (os originais ficam intactos) — mais seguro").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(fill="x", padx=24, pady=4)
        self.out = tk.StringVar(value=os.path.join(app.catalog.folder, "zips_sem_duplicadas"))
        ttk.Entry(row, textvariable=self.out, width=60).pack(side="left")
        ttk.Button(row, text="Escolher…", command=self.choose).pack(side="left", padx=4)
        need = sum(os.path.getsize(os.path.join(app.catalog.folder, z)) for z in by_zip)
        ttk.Label(f, text=f"Precisa de até {fmt_bytes(need)} livres no destino.",
                  foreground="#666").pack(anchor="w", padx=24)
        ttk.Radiobutton(f, variable=self.mode, value="replace",
                        text="Substituir os zips originais, um de cada vez "
                             "(precisa de espaço só para o maior zip)").pack(anchor="w", pady=(10, 0))
        btns = ttk.Frame(f)
        btns.pack(fill="x", pady=(16, 0))
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="Apagar", command=self.go).pack(side="right", padx=6)
        self.grab_set()

    def choose(self):
        d = filedialog.askdirectory(parent=self, title="Pasta para os zips novos")
        if d:
            self.out.set(d)

    def go(self):
        mode, out = self.mode.get(), self.out.get().strip()
        if mode == "copy":
            if os.path.abspath(out) == os.path.abspath(self.app.catalog.folder):
                messagebox.showerror("Pasta", "Escolha uma pasta diferente da pasta dos zips.", parent=self)
                return
            msg = f"Criar os zips novos, sem as fotos marcadas, em:\n{out}?"
        else:
            msg = ("Substituir os zips originais?\n\nAs fotos marcadas serão removidas "
                   "definitivamente (não vão para a Lixeira). Uma lista do que foi removido "
                   "será salva na pasta.")
        if messagebox.askyesno("Confirmar", msg, parent=self, icon="warning"):
            self.destroy()
            self.app.run_apply(mode, out if mode == "copy" else None)


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    App().mainloop()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
