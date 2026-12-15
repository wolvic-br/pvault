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
# Busca nativa do UI Automation (rápida mesmo em páginas enormes como o Gmail)
# ---------------------------------------------------------------------------
from pywinauto.uia_defines import IUIA
from pywinauto.uia_element_info import UIAElementInfo
from pywinauto.controls.uiawrapper import UIAWrapper

_I = IUIA()
AUTO = _I.iuia
D = _I.UIA_dll
TD = D.TreeScope_Descendants
TC = D.TreeScope_Children
UIA = Desktop(backend="uia")


def _prop(pid, val):
    return AUTO.CreatePropertyCondition(pid, val)


def _ou(*cs):
    c = cs[0]
    for x in cs[1:]:
        c = AUTO.CreateOrCondition(c, x)
    return c


def _e(a, b):
    return AUTO.CreateAndCondition(a, b)


def _nomes(*ns):
    return _ou(*[_prop(D.UIA_NamePropertyId, n) for n in ns])


BTN = _prop(D.UIA_ControlTypePropertyId, D.UIA_ButtonControlTypeId)
COND_CHROME = _prop(D.UIA_ClassNamePropertyId, "Chrome_WidgetWin_1")
COND_CANCELAR = _e(BTN, _nomes("Cancelar", "Cancel"))
COND_SALVAR = _e(BTN, _nomes("Salvar", "Save"))
COND_ACAO = _e(BTN, _nomes("Salvar", "Save", "Imprimir", "Print"))
COND_PDF = _nomes("Salvar como PDF", "Save as PDF")
COND_COMBO = _prop(D.UIA_ControlTypePropertyId, D.UIA_ComboBoxControlTypeId)

RE_SAVE_DLG = re.compile(r"^(salvar como|save as|salvar|save)$", re.I)
INTERVALO = 1.0          # segundos entre verificações


def wrap(el):
    return UIAWrapper(UIAElementInfo(el))


def log(msg):
    print(time.strftime("[%H:%M:%S] ") + msg, flush=True)


def clicar(el):
    w = wrap(el)
    try:
        w.invoke()
    except Exception:
        w.click_input()


# ---------------------------------------------------------------------------
# Localizar a prévia de impressão
# ---------------------------------------------------------------------------
def achar_previa():
    """Retorna (janela, painel_da_previa, botao_acao) ou None."""
    arr = AUTO.GetRootElement().FindAll(TC, COND_CHROME)
    walker = AUTO.ControlViewWalker
    for i in range(arr.Length):
        win = arr.GetElement(i)
        try:
            cancel = win.FindFirst(TD, COND_CANCELAR)
            if not cancel:
                continue
            # sobe a partir do "Cancelar" até um painel que tenha "Salvar/Imprimir"
            node = walker.GetParentElement(cancel)
            for _ in range(6):
                if not node:
                    break
                acao = node.FindFirst(TD, COND_ACAO)
                if acao:
                    return win, node, acao
                node = walker.GetParentElement(node)
        except Exception:
            continue
    return None


def selecionar_pdf(win, painel):
    """Só é chamado quando o botão diz 'Imprimir' (destino não é PDF)."""
    combo = painel.FindFirst(TD, COND_COMBO)
    if combo:
        w = wrap(combo)
        try:
            w.expand()
        except Exception:
            w.click_input()
        time.sleep(0.8)
        op = win.FindFirst(TD, COND_PDF)
        if op:
            try:
                wrap(op).select()
            except Exception:
                wrap(op).click_input()
            time.sleep(1.0)
            return
    raise RuntimeError("não consegui escolher 'Salvar como PDF'. Escolha-o uma "
                       "vez à mão no campo Destino; o Chrome memoriza.")


def clicar_salvar(painel):
    fim = time.time() + 15
    while time.time() < fim:
        b = painel.FindFirst(TD, COND_SALVAR)
        if b and b.CurrentIsEnabled:
            clicar(b)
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

    ultimo_aviso = 0
    while True:
        try:
            t0 = time.time()
            achado = achar_previa()
            dur = time.time() - t0
            if time.time() - ultimo_aviso > 60:
                log(f"Monitorando... (cada verificação leva {dur:.1f}s)")
                ultimo_aviso = time.time()
            if achado is None:
                time.sleep(INTERVALO)
                continue

            win, painel, acao = achado
            log("Janela de impressão detectada.")
            pid = win.CurrentProcessId
            if acao.CurrentName.strip().lower() not in ("salvar", "save"):
                selecionar_pdf(win, painel)
            clicar_salvar(painel)
            arquivo = preencher_salvar_como(pid, pasta)
            log(f"Salvo: {arquivo}")

            fim = time.time() + 10
            while time.time() < fim and achar_previa() is not None:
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
