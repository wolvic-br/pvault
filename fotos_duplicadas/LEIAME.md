# Fotos duplicadas nos zips do iCloud

Programa para Windows que encontra fotos **idênticas** e **muito parecidas** dentro
dos arquivos `.zip` baixados do iCloud, **sem descompactar nada para o disco**,
e deixa você revisar e apagar as que quiser numa janela.

## Instalação (uma vez só)

1. Instale o Python: <https://www.python.org/downloads/>.
   Na primeira tela do instalador, marque **"Add python.exe to PATH"**.
2. Copie esta pasta (`fotos_duplicadas`) para o seu computador.
3. Dê dois cliques em **`iniciar.bat`**. Na primeira vez ele cria uma pasta `.venv`
   com um ambiente Python só deste programa, baixa as bibliotecas necessárias
   (Pillow, pillow-heif e numpy) e depois abre a janela. Por ficar separado, ele não
   altera as bibliotecas de outros programas Python que você tenha instalado.

## Como usar

1. **Escolher os zips…**: vá até a pasta dos zips do iCloud e selecione um deles (ou todos)
   e clique em **Abrir**. Todos os arquivos `.zip` daquela pasta serão analisados.
2. **Analisar fotos**: o programa lê cada foto direto de dentro do zip e gera uma
   "impressão digital" dela. Com 43 GB isso leva um bom tempo (de dezenas de minutos a
   algumas horas, dependendo do computador e do disco). Ele usa todos os núcleos do processador.
   - Pode clicar em **Parar** ou fechar o programa: na próxima vez ele continua de onde parou.
   - O resultado fica no arquivo `_fotos_duplicadas.db`, na pasta dos zips.
3. À esquerda aparece a lista de **grupos** (fotos idênticas ou parecidas entre si).
   Clique num grupo para ver as fotos lado a lado.
   - A foto com borda **verde (★)** é a sugerida para manter: a de maior resolução.
   - Marque **"Apagar esta foto"** nas que quiser eliminar. Elas ficam com borda vermelha.
   - Clique na foto para vê-la grande. Na foto grande, **← →** mostram as outras do grupo,
     **Espaço** marca ou desmarca e **Esc** fecha.
   - Atalhos de teclado, que já passam para o próximo grupo:
     - **Enter** (**★ Manter só a sugerida**): marca todas as fotos do grupo, menos a sugerida.
     - **Delete** (**🗑 Marcar todas**): marca todas as fotos do grupo, sem manter nenhuma.
     - **Espaço** (**Próximo ▶**): não muda nada, só avança.
   - Cada grupo de onde você sai conta como **revisado** (✓ na lista). Pode fechar o
     programa quando quiser: as marcações ficam salvas na hora e, na próxima vez, ele
     abre no primeiro grupo ainda não revisado. Em **Mostrar**, a opção
     **Ainda não revisados** lista só o que falta.
   - Dica: revise tudo, em quantas sessões quiser, e mande apagar uma vez só no final.
     Cada exclusão regrava inteiros os zips que têm fotos marcadas, o que é demorado.
4. **Marcar todas as cópias idênticas**: marca de uma vez todas as cópias exatas
   (byte a byte), deixando uma de cada. Útil para começar.
5. **Apagar as marcadas dos zips…**: escolha uma das opções:
   - **Criar zips novos em outra pasta** (mais seguro): os originais ficam intactos.
     Confira os zips novos e só depois apague os originais você mesmo.
     Só os zips que tinham fotos marcadas são gravados na pasta nova.
   - **Substituir os zips originais**: cada zip é regravado sem as fotos marcadas, um de
     cada vez. Precisa de espaço livre só para o maior zip.

   Nos dois casos os vídeos e as demais fotos são copiados sem alteração, cada zip novo é
   conferido antes de seguir, e uma lista do que foi removido é salva num arquivo
   `_fotos_apagadas_<data>.csv` (abre no Excel).

## Ajustando a semelhança

O campo **Semelhança** controla o quanto duas fotos precisam ser parecidas para cair no
mesmo grupo. Mude o número e clique em **Reagrupar**: isso é instantâneo, não precisa analisar de novo.

- `0`: praticamente só cópias idênticas, ou a mesma foto salva em outro formato ou tamanho.
- `10` (padrão): a mesma foto redimensionada, recomprimida, convertida (HEIC ↔ JPG)
  ou levemente editada, e também fotos de sequência (rajada) muito parecidas.
- `15` a `20`: mais solto. Pega fotos tiradas em seguida da mesma cena, mas aparecem
  mais falsos positivos. Revise com atenção.

## Observações

- Vídeos (`.MOV`, `.MP4`) são ignorados na análise, mas **nunca** são apagados: eles
  permanecem nos zips.
- As **Live Photos** do iPhone são um par foto + vídeo curto com o mesmo nome. A foto
  pode aparecer num grupo, mas o vídeo dela continua no zip.
- Fotos editadas no iPhone costumam vir em duas versões (por exemplo `IMG_1234.HEIC` e
  `IMG_E1234.JPG`). Elas aparecem como **parecidas**, e você escolhe qual manter.
- Arquivos que não puderem ser lidos (corrompidos ou de formato não suportado) são
  contados na barra de status e nunca são marcados nem apagados.
