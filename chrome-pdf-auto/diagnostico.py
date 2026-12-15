"""
Diagnóstico: abra a janela de impressão do Chrome (Ctrl+P), deixe-a aberta
e rode este arquivo. O resultado vai para diagnostico.txt.
"""
import os, sys, time

try:
    from pywinauto.uia_defines import IUIA
except ImportError:
    print("Falta o pywinauto:  pip install pywinauto"); input(); sys.exit(1)

I = IUIA(); A = I.iuia; D = I.UIA_dll
saida = os.path.join(os.path.dirname(os.path.abspath(__file__)), "diagnostico.txt")
linhas = []
def p(s=""):
    print(s); linhas.append(str(s))

print("Você tem 5 segundos para deixar a janela de impressão do Chrome aberta...")
time.sleep(5)

BTN = A.CreatePropertyCondition(D.UIA_ControlTypePropertyId, D.UIA_ButtonControlTypeId)
chrome = A.CreatePropertyCondition(D.UIA_ClassNamePropertyId, "Chrome_WidgetWin_1")
arr = A.GetRootElement().FindAll(D.TreeScope_Children, chrome)
p(f"Janelas do Chrome: {arr.Length}")
for i in range(arr.Length):
    w = arr.GetElement(i)
    p(f"\n=== Janela {i}: '{w.CurrentName}' pid={w.CurrentProcessId}")
    for nome in ("Cancelar", "Cancel", "Salvar", "Save", "Imprimir", "Print"):
        t = time.time()
        c = A.CreateAndCondition(BTN, A.CreatePropertyCondition(D.UIA_NamePropertyId, nome))
        el = w.FindFirst(D.TreeScope_Descendants, c)
        p(f"  botão '{nome}': {'ACHOU' if el else 'não'}  ({time.time()-t:.2f}s)")
    t = time.time()
    bs = w.FindAll(D.TreeScope_Descendants, BTN)
    p(f"  total de botões: {bs.Length} ({time.time()-t:.2f}s). Últimos 30:")
    for j in range(max(0, bs.Length - 30), bs.Length):
        p(f"    '{bs.GetElement(j).CurrentName}'")

with open(saida, "w", encoding="utf-8") as f:
    f.write("\n".join(linhas))
p(f"\nResultado salvo em: {saida}")
input("Pressione Enter para sair...")
