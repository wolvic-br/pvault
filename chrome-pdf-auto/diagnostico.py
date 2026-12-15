"""
Diagnóstico: mostra o que o programa "enxerga" no Chrome.
Uso: abra a janela de impressão no Chrome (Ctrl+P), deixe-a aberta
e rode este arquivo. O resultado vai para diagnostico.txt.
"""
import os, sys, time, ctypes

try:
    from pywinauto import Desktop
except ImportError:
    print("Falta o pywinauto:  pip install pywinauto"); input(); sys.exit(1)

saida = os.path.join(os.path.dirname(os.path.abspath(__file__)), "diagnostico.txt")
linhas = []
def p(s=""):
    print(s); linhas.append(s)

print("Você tem 5 segundos para deixar a janela de impressão do Chrome aberta...")
time.sleep(5)

try:
    admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
except Exception:
    admin = "?"
p(f"Python: {sys.version.split()[0]}  |  CMD como administrador: {admin}")

uia = Desktop(backend="uia")
wins = uia.windows(class_name="Chrome_WidgetWin_1", visible_only=True)
p(f"Janelas do Chrome encontradas: {len(wins)}")
for i, w in enumerate(wins):
    p(f"\n=== Janela {i}: '{w.window_text()}'  pid={w.process_id()}")
    try:
        for d in w.descendants(control_type="Document"):
            p(f"  [Document] '{d.window_text()}'")
            try:
                for c in d.descendants(control_type="ComboBox")[:6]:
                    p(f"     [ComboBox] '{c.window_text()}'")
                for b in d.descendants(control_type="Button")[:25]:
                    p(f"     [Button] '{b.window_text()}'")
            except Exception as e:
                p(f"     erro lendo documento: {e}")
    except Exception as e:
        p(f"  erro: {e}")

with open(saida, "w", encoding="utf-8") as f:
    f.write("\n".join(linhas))
p(f"\nResultado salvo em: {saida}")
input("Pressione Enter para sair...")
