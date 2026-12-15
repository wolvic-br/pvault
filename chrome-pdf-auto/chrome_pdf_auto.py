"""
Chrome -> PDF automático
========================

Fica monitorando o Google Chrome. Sempre que a janela de impressão
(Ctrl+P) aparecer, o programa:

  1. seleciona o destino "Salvar como PDF";
  2. clica no botão "Salvar" (antigo "Imprimir");
  3. na caixa "Salvar como" do Windows, coloca o arquivo na pasta
     informada no início e clica em "Salvar";
  4. volta a monitorar.

Funciona com o Chrome em português ou em inglês.
Requer Windows + Python 3 + pywinauto  (pip install pywinauto)
Para sair: Ctrl+C nesta janela.
"""

import os
import re
import sys
import time

try:
    from pywinauto import Desktop
except ImportError:
    print("Falta o pacote 'pywinauto'. Instale com:  pip install pywinauto")
    input("Pressione Enter para sair...")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Textos da interface do Chrome / Windows (PT e EN)
# ---------------------------------------------------------------------------
RE_PRINT_DOC = re.compile(r"^(imprimir|print)$", re.I)          # página de prévia
RE_DESTINO = re.compile(r"destin", re.I)                         # combo "Destino"
RE_PDF = re.compile(r"(salvar como pdf|save as pdf)", re.I)      # opção PDF
RE_BTN_SALVAR = re.compile(r"^(salvar|save)$", re.I)             # botão quando é PDF
RE_BTN_IMPRIMIR = re.compile(r"^(imprimir|print)$", re.I)
RE_SAVE_DLG = re.compile(r"^(salvar como|save as|salvar|save)$", re.I)

INTERVALO = 0.7          # segundos entre verificações
UIA = Desktop(backend="uia")


def log(msg):
    print(time.strftime("[%H:%M:%S] ") + msg, flush=True)


# ---------------------------------------------------------------------------
# Localizar a prévia de impressão
# ---------------------------------------------------------------------------
def achar_previa():
    """Retorna (janela_chrome, documento_da_previa) ou (None, None)."""
    for win in UIA.windows(class_name="Chrome_WidgetWin_1", visible_only=True):
        try:
            for doc in win.descendants(control_type="Document"):
                if RE_PRINT_DOC.match(doc.window_text().strip()):
                    return win, doc
        except Exception:
            continue
    return None, None


def botao_acao(doc):
    """Botão principal da prévia ('Salvar' ou 'Imprimir')."""
    for b in doc.descendants(control_type="Button"):
        nome = b.window_text().strip()
        if RE_BTN_SALVAR.match(nome) or RE_BTN_IMPRIMIR.match(nome):
            return b
    return None


def combo_destino(doc):
    combos = doc.descendants(control_type="ComboBox")
    for c in combos:
        if RE_DESTINO.search(c.window_text()):
            return c
    return combos[0] if combos else None   # o 1º combo é o Destino


def valor_combo(combo):
    for f in (lambda: combo.selected_text(),
              lambda: combo.legacy_properties().get("Value", ""),
              lambda: combo.get_value()):
        try:
            v = f()
            if v:
                return str(v)
        except Exception:
            pass
    return ""


def selecionar_pdf(doc):
    combo = None
    fim = time.time() + 10
    while time.time() < fim and combo is None:   # a prévia carrega aos poucos
        combo = combo_destino(doc)
        if combo is None:
            time.sleep(0.3)
    if combo is None:
        raise RuntimeError("não encontrei o campo 'Destino'")

    if RE_PDF.search(valor_combo(combo)):
        return  # já está em "Salvar como PDF"

    # Tenta via lista suspensa
    try:
        combo.expand()
        time.sleep(0.4)
        for item in combo.descendants(control_type="ListItem"):
            if RE_PDF.search(item.window_text()):
                try:
                    item.select()
                except Exception:
                    item.click_input()
                break
        try:
            combo.collapse()
        except Exception:
            pass
    except Exception:
        pass

    # Alternativa: usar a API de seleção direto no combo
    if not RE_PDF.search(valor_combo(combo)):
        try:
            for txt in ("Salvar como PDF", "Save as PDF"):
                try:
                    combo.select(txt)
                    break
                except Exception:
                    continue
        except Exception:
            pass

    time.sleep(0.5)
    if not RE_PDF.search(valor_combo(combo)):
        raise RuntimeError("não consegui selecionar 'Salvar como PDF'")


def clicar_salvar(doc):
    fim = time.time() + 15
    while time.time() < fim:
        b = botao_acao(doc)
        if b is not None and RE_BTN_SALVAR.match(b.window_text().strip()) \
                and b.is_enabled():
            try:
                b.invoke()
            except Exception:
                b.click_input()
            return
        time.sleep(0.3)
    raise RuntimeError("o botão 'Salvar' não ficou disponível")


# ---------------------------------------------------------------------------
# Caixa "Salvar como" do Windows
# ---------------------------------------------------------------------------
def nome_unico(pasta, nome):
    base, ext = os.path.splitext(nome)
    if ext.lower() != ".pdf":
        base, ext = nome, ".pdf"
    caminho = os.path.join(pasta, base + ext)
    n = 2
    while os.path.exists(caminho):
        caminho = os.path.join(pasta, f"{base} ({n}){ext}")
        n += 1
    return caminho


def preencher_salvar_como(pid, pasta):
    fim = time.time() + 20
    dlg = None
    while time.time() < fim and dlg is None:
        for w in UIA.windows(class_name="#32770", visible_only=True):
            try:
                if w.process_id() == pid and RE_SAVE_DLG.match(w.window_text().strip()):
                    dlg = w
                    break
            except Exception:
                pass
        if dlg is None:
            time.sleep(0.3)
    if dlg is None:
        raise RuntimeError("a caixa 'Salvar como' não apareceu")

    dlg.set_focus()
    edit = dlg.child_window(auto_id="1001", control_type="Edit")
    edit.wait("exists ready", timeout=5)

    nome_atual = (edit.get_value() or "documento.pdf").strip()
    nome_atual = os.path.basename(nome_atual.strip('"')) or "documento.pdf"
    destino = nome_unico(pasta, nome_atual)

    edit.set_edit_text(destino)
    time.sleep(0.2)

    btn = dlg.child_window(auto_id="1", control_type="Button")
    try:
        btn.invoke()
    except Exception:
        btn.click_input()

    # aguarda a caixa fechar
    fim = time.time() + 10
    while time.time() < fim:
        try:
            if not dlg.exists(timeout=0):
                break
        except Exception:
            break
        time.sleep(0.2)
    return destino


# ---------------------------------------------------------------------------
# Loop principal
# ---------------------------------------------------------------------------
def pedir_pasta():
    while True:
        pasta = input("Pasta onde salvar os PDFs: ").strip().strip('"').strip()
        if not pasta:
            continue
        pasta = os.path.abspath(os.path.expandvars(os.path.expanduser(pasta)))
        if os.path.isdir(pasta):
            return pasta
        r = input(f"A pasta '{pasta}' não existe. Criar? (s/n) ").strip().lower()
        if r.startswith("s"):
            try:
                os.makedirs(pasta, exist_ok=True)
                return pasta
            except OSError as e:
                print(f"Não foi possível criar: {e}")


def main():
    print(__doc__.split("Requer")[0])
    pasta = pedir_pasta()
    log(f"Monitorando o Chrome. PDFs vão para: {pasta}")
    log("Para sair, pressione Ctrl+C.")

    while True:
        try:
            win, doc = achar_previa()
            if doc is None:
                time.sleep(INTERVALO)
                continue

            log("Janela de impressão detectada.")
            pid = win.process_id()
            selecionar_pdf(doc)
            clicar_salvar(doc)
            arquivo = preencher_salvar_como(pid, pasta)
            log(f"Salvo: {arquivo}")

            # espera a prévia sumir antes de voltar a procurar
            fim = time.time() + 10
            while time.time() < fim and achar_previa()[1] is not None:
                time.sleep(0.5)

        except KeyboardInterrupt:
            raise
        except Exception as e:
            log(f"Falhou: {e}. Tentando de novo em alguns segundos...")
            time.sleep(3)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nEncerrado.")
