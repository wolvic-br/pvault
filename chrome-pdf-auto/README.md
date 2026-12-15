# Chrome → PDF automático

Programa para Windows que fica aberto monitorando o Google Chrome. Toda vez que
a janela de impressão aparece (Ctrl+P ou botão "Imprimir" de um site), ele:

1. seleciona o destino **Salvar como PDF**;
2. clica em **Salvar**;
3. na caixa **Salvar como** do Windows, grava o arquivo na pasta informada no
   início (com o nome que o Chrome sugeriu; se já existir, vira `nome (2).pdf`);
4. volta a monitorar.

## Como usar

1. Instale o Python 3 (https://www.python.org — marque "Add python.exe to PATH").
2. Dê dois cliques em `executar.bat` (na primeira vez ele instala o `pywinauto`).
3. Informe a pasta (ex.: `C:\PDFs`) e deixe a janela aberta.
4. Para encerrar: Ctrl+C ou fechar a janela.

Para ter um `.exe` único (sem precisar do Python nas outras máquinas), rode
`gerar_exe.bat`; o executável sai em `dist\ChromePDFAuto.exe`.

## Observações

- Funciona com o Chrome em português ou inglês.
- Não mexa no mouse/teclado nos 1–2 segundos em que ele está agindo.
- Na primeira execução o Chrome pode demorar um pouco mais para "expor" a tela
  de impressão para o programa; as seguintes são mais rápidas.
