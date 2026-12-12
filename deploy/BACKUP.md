# Backup, restauração e retenção (SEG-03)

Passo a passo para o dono e para quem opera o servidor. O que é decisão ou ato de pessoa está marcado como
**[Dono]**: a equipe de agentes não contrata, não digita chaves e não mexe em DNS.

## Como funciona

- O serviço `backup` do Compose roda todo dia no horário configurado (padrão **06:30 UTC**, 03:30 em Brasília).
- Ele lê os volumes de dados **somente leitura** (não consegue corrompê-los nem deixar trava presa), junta tudo num
  arquivo, **cifra com a chave pública** do dono (`age`), envia ao destino fora do servidor (`rclone`), confere o
  tamanho no destino, apaga as cópias vencidas pela retenção e apaga o arquivo local.
- **O servidor só consegue escrever backups, nunca lê-los.** A chave que decifra (privada) fica com o dono, fora do
  servidor, da imagem, do git e dos logs. Quem invadir o servidor não consegue abrir os backups já enviados.
- **Cadastro em curso.** A trava de cadastro da Mesa é o arquivo `casos/.cadastro.trava` (preso com `flock`; nunca é
  apagado). O backup **sonda** a trava sem segurá-la (trava compartilhada, não bloqueante, solta na hora): se estiver
  presa, espera até 15 min; nunca a mantém durante a cópia, para não recusar cadastros de usuários. Como um cadastro
  curto pode começar e terminar dentro dos minutos da cópia, o backup compara o estado (inode, mtime e ctime) do
  arquivo antes e depois: mudou, descarta a cópia e recomeça. Vale para cadastro, preparação de PDFs, congelamento de
  rodada, publicação da captura web, gestão e apagamento. O `flock` funciona entre contêineres que montam o **mesmo
  volume nomeado**; não funciona com bind mount de pasta do Windows nem em SMB/NFS antigo (use volume nomeado).
  Pastas de preparo (`.lote_*`, `.r_*`, `.web_*`, `.preparacao_*`, `.indice_*`, `.publicacao_*`, `.novo_*`, `.leitura_*`; só com o
  nome que a Mesa cria, o prefixo seguido do identificador dela: um nome que só começa como marcador, como `.trava_x.pdf`,
  é dado, venha de onde vier, entra na cópia e não faz o backup esperar) nunca entram no
  backup; uma com menos de 2 h conta como trabalho em andamento, uma mais velha é resto de queda e só vira aviso
  no manifesto (`VLADO_BACKUP_MARCADOR_IDADE_MAX_S`). Cada arquivo é lido de forma estável (tamanho e data não mudam
  durante a leitura; JSON e SQLite são validados). Notas e caderno têm travas próprias e escrita atômica por
  arquivo: ficam cobertos pela leitura estável. Ao restaurar, cada arquivo é conferido pelo hash do manifesto antes
  de qualquer dado ser trocado.
- O estado fica em `/trabalho/estado.json` do volume `backup_trabalho`. O serviço aparece como **unhealthy** em
  `docker compose ps` se não estiver configurado ou se o último sucesso tiver mais de 30 h.

## O que entra e o que não entra (decisão declarada)

| Entra | Fica de fora | Por quê |
|---|---|---|
| casos (originais, derivados, cadastros) **e a fila de extração `casos/.fila/`**, rodadas e índices, conversas, lixeira, entrada, **contas (`acesso/`, com hashes de senha)**, ajustes | `segredos/` (chaves de API coladas na Mesa) | Uma chave de API se cola de novo (ou fica na variável de ambiente do servidor); um backup é mais fácil de vazar que um volume. O volume `segredos` nem é montado no serviço de backup. |
| | dados do Caddy (`caddy_data`: certificado e conta ACME) | O Caddy emite de novo sozinho. |
| | `configuracao.json` e o código | Fazem parte da imagem (`VLADO_VERSAO`). |
| | `casos/.apagando/`, `conversas/.apagando/`, `execucoes/.apagando/` e `lixeira/.apagando/` (quarentena do que foi mandado apagar e os manifestos dos apagamentos em curso) | Dado que a pessoa mandou apagar: nunca entra no backup. |
| | pastas de preparo (`.lote_*`, `.r_*`, `.novo_*`...), `casos/.cadastro.trava`, `casos/.fila/.coordenador` e os `*.lock` | Trabalho em andamento e arquivos de trava, não dados: a Mesa recria a trava no primeiro uso. |

### Quarentena do apagamento (`.apagando/`): FORA do backup

A quarentena é a do apagamento da Plataforma (`scripts/apagamento.py`, `QUARENTENA`). Quando a pessoa manda apagar um caso, uma
conversa ou uma rodada, a Mesa move o dado para `<volume>/.apagando/<id>/`, na raiz de `casos/`, `conversas/` e `execucoes/`, e o
remove em segundo plano; o manifesto de cada apagamento em curso (id, tipo, caso, fase, caminhos relativos, sem título) fica em
`lixeira/.apagando/<item>.json`. Enquanto isso o dado está em quarentena. **O backup exclui as quatro pastas `.apagando`**: é dado que a pessoa mandou apagar, e levá-lo para um backup retido por meses desfaria o apagamento. Diferente
dos marcadores de operação (`.lote_*`, `.indice_*`...), a quarentena **não faz o backup esperar nem recusar**: a remoção pode demorar
e nada ali volta a ser dado. A exclusão vale só na raiz dessas quatro pastas (o prefixo `.apagando`); uma pasta de mesmo nome mais
fundo, dentro de um caso, é dado do caso. **Por que também o manifesto em `lixeira/`:** ele descreve dado que a pessoa mandou apagar e
não serve sem os arquivos (que não estão no backup); restaurado sozinho, só faria a Mesa concluir um apagamento sem nada a remover. O
resto de `lixeira/` (o índice dos itens que a pessoa ainda pode restaurar) continua no backup. Uma restauração não traz a quarentena de
volta. O que já estava em backups anteriores à
ordem de apagar continua neles até a retenção vencer (como já diz o aviso da tela de apagamento).

**Outra fase: `conflito`.** Uma queda no meio das renomeações, seguida de algo que recrie a pasta antes da retomada, deixa o
original na quarentena e outra coisa no lugar dele. Nada é apagado, e o item fica pendente até uma pessoa decidir: tire do
caminho a pasta recriada, e a próxima partida da Mesa devolve o original. **O original está na quarentena e fica de fora do
backup.** O backup não espera por essa fase e avisa em cada cópia, com o id do item e quantas partes ficaram de fora, sem
dizer a apuração nem o caminho. Pelo id se acha o resto: em `lixeira/.apagando/<item>.json`, cada par de `raizes` diz o lugar
(onde está a pasta recriada) e a parte da quarentena (onde está o original). **Antes de restaurar um backup com
`--substituir`, resolva o conflito ou copie a quarentena**: a restauração troca o conteúdo das pastas, `.apagando` incluído,
e o original se perderia. **Por isso ela se recusa** enquanto a quarentena do destino guardar o que nenhum backup tem, e
lista o que é, com o id de cada item, a situação e quantos arquivos, sem dizer a apuração: o original de um conflito, as
partes de um apagamento interrompido antes de confirmado (que a próxima partida devolveria ao lugar), a quarentena de um
manifesto que não se lê, a quarentena sem manifesto, a parte que não está em lugar nenhum e a pasta que não se lista. A
recusa vem antes de qualquer escrita: nada muda no destino. Resolvido cada um (o roteiro está abaixo), ou com as pastas
`.apagando` copiadas para fora das pastas de dados, a restauração passa. Só se a decisão for perder o que está na lista,
repita o comando com `--descartar-quarentena` junto do `--substituir` (no serviço `restauracao` do Compose, escreva o
comando inteiro: `... run --rm -T restauracao python scripts/backup.py restaurar --do-destino ultimo --identidade-env
VLADO_BACKUP_CHAVE_PRIVADA --substituir --descartar-quarentena`): ela restaura e diz, um por um, o que descartou. O
apagamento já confirmado (fase `removendo`) não segura a restauração: o que ele pôs de lado era para apagar. Enquanto
houver um conflito aberto, guarde à parte uma cópia de `<volume>/.apagando/<item>/`. **Não
retire à mão o manifesto `lixeira/.apagando/<item>.json`**: sem ele, o programa não sabe mais de onde o original guardado
veio (e uma versão anterior o apaga). **Não volte de versão com um apagamento em conflito**: uma versão anterior não conhece
a fase e apaga o original. A partida da Mesa diz quantos há.

**Na dúvida, a partida não apaga: o que espera uma pessoa, e o roteiro.** A partida só conclui um apagamento cujo manifesto
ela lê inteiro e reconhece. O resto espera, e nada dele é apagado: o conflito, o manifesto que não se lê ou não se reconhece
(de fase desconhecida, ou o que uma versão anterior escreveu para concluir sem ler), a quarentena sem manifesto e, antes do
ponto sem volta, a parte que não está no lugar nem na quarentena (um volume pode não estar montado: confira isso primeiro).
**O que a pessoa mandou apagar pode ficar no disco até alguém agir.** O item aparece nos avisos da partida (com o id, se a
apuração é conhecida ou desconhecida, e o que o registro de apagamentos e a lixeira dizem dele) e no aviso de cada backup; nenhum dos dois diz qual é a
apuração. **O que espera na quarentena não entra no backup**: o backup avisa, com o id do item, e quando a retenção vencer as
cópias antigas esses arquivos só existem no disco. **Na lixeira da Mesa aparece só em parte:** marcado, se ainda estiver
nela; um item que já saiu da lixeira não tem linha para marcar. A nota da linha marcada mostra o id inteiro de cada item que
segura a linha (que pode ser outro da mesma apuração) e o que fazer conforme a fase: `removendo` termina na próxima
partida; `renomeando` pede para fechar os programas e reiniciar; fora do hospedado, `conflito` diz em palavras para mover
o que foi recriado para fora dos dados com a Mesa fechada, e o manifesto que não se lê pede para não apagar nada, diz onde
as partes estão guardadas e manda procurar quem instalou (o instalador do Windows não leva a pasta `deploy/`). No modo
hospedado (`piloto`) a nota só pede para avisar quem opera o
Vlado e informar o id. A recusa de restaurar ou de apagar e os avisos da partida também dizem o id. Sabendo-se a
apuração, os itens dela não se restauram nem se apagam até resolver; sem saber, só o próprio item, e o registro do apagamento
de uma apuração inteira diz que havia resto sem apuração conhecida. Enquanto houver um item assim, não apague outro que
possa ser da mesma apuração: apagar uma conversa leva as rodadas que ela divide com a que espera. A quarentena vazia (a
pasta do item sem nada dentro, que sobra quando a remoção da pasta falha) não espera ninguém nem prende o item: a partida a
remove, e o backup não avisa dela. Quando a partida não consegue removê-la (pasta em uso, sem permissão), ela diz numa
linha própria quantos itens estão assim e o id dos três primeiros, e tenta de novo na partida seguinte; enquanto a pasta
existir, o item conta como apagamento por concluir para o livro de registros e para a fonte protegida. **Limite:** depois do ponto sem volta, com um volume que aparece vazio (não montado), o manifesto sai; quando o
volume volta, a quarentena espera sem manifesto, e o que se mandou apagar fica no disco. Resolver é à mão, com a Mesa parada:

1. **Pare a Mesa e o backup.** Nada abaixo se faz com eles no ar.
2. **Copie antes de tudo, para fora das pastas de dados**: `<volume>/.apagando/<item>/` dos três volumes (`casos`,
   `conversas`, `execucoes`), o manifesto `lixeira/.apagando/<item>.json`, `lixeira/registro.json` e
   `lixeira/apagamentos.jsonl`. Confira que a cópia abre. **Nunca apague nada sem essa cópia.**
3. **Descubra o que é cada parte** (`<item>/0`, `<item>/1`...): em `casos`, a parte que é uma pasta tem um `manifesto.json`
   que diz o `caso_id`, e o lugar dela é `casos/<caso>`; em `conversas`, o `conversa.json` diz o `id`, e o lugar é
   `conversas/<id>`; em `execucoes`, o `registro.json` diz `caso_id` e `rodada`, e o lugar é `execucoes/<caso>/<rodada>`. No
   apagamento de uma apuração, a parte de `execucoes` é a pasta inteira dela (`execucoes/<caso>`, com as rodadas dentro). Se
   o manifesto abre, `raizes` diz o mesmo: origem e parte.

   **Uma parte de `casos` que é um arquivo, e não uma pasta, é uma de DUAS coisas da mesma apuração. Abra o arquivo antes
   de mover: a posição e o número da parte não dizem qual é.**

   - **A confirmação do aviso de sigilo** tem `caso` e `contas` (`{"formato": 1, "caso": "...", "contas": {...}}`). O lugar
     dela é `casos/.aviso_sigilo/<caso>.json`.
   - **A ficha do livro de registros** tem `ativado_em`, `por`, `ativacao` e `ponta`, e **não diz a apuração**. O lugar
     dela é `casos/.livro/<caso>.json`. O `<caso>` é o das outras partes do mesmo item: o `caso_id` da pasta, ou o `caso` da
     confirmação do aviso. Sem nenhuma delas na quarentena, a linha do item em `lixeira/registro.json` (pelo `id`) ou em
     `lixeira/apagamentos.jsonl` (pelo `item_id`) diz o `caso`.

   **Nunca ponha um no lugar do outro.** Se o lugar de um deles já está ocupado, abra também o que está lá antes de tirar:
   pode ser o verdadeiro, posto ali por engano no lugar errado. Uma apuração que nunca teve o livro ativado não tem ficha, e
   a que nunca recebeu documentos pela Mesa pode não ter a confirmação: a quarentena pode ter os dois arquivos, um só ou
   nenhum.

   Por exemplo, o apagamento da apuração `apuracao_x`, com o livro ativado, duas rodadas e uma conversa, deixa na
   quarentena:

   ```
   casos/.apagando/<item>/0        um arquivo com "caso" e "contas": a confirmação do aviso de sigilo -> casos/.aviso_sigilo/apuracao_x.json
   casos/.apagando/<item>/1        um arquivo com "ativado_em" e "ponta": a ficha do livro            -> casos/.livro/apuracao_x.json
   casos/.apagando/<item>/2/       tem manifesto.json com "caso_id": "apuracao_x" -> casos/apuracao_x/
   conversas/.apagando/<item>/3/   tem conversa.json com "id": "c0ff..."          -> conversas/c0ff.../
   execucoes/.apagando/<item>/4/   tem R001/ e R002/ dentro, e NÃO tem registro.json: é a pasta inteira -> execucoes/apuracao_x/
   ```

   O `registro.json` está em `4/R001/`. Se ele estivesse direto em `4/`, a parte seria uma rodada só, e o lugar dela seria
   `execucoes/apuracao_x/R001/` (a rodada que o `registro.json` disser). Os números das partes podem ser outros: sem a
   ficha, por exemplo, a pasta da apuração é a parte `1`.

4. **Na dúvida, devolva.** Se o item ainda está em `lixeira/registro.json`, o apagamento não tinha terminado: mova cada parte
   de volta ao lugar dela. Se o lugar está ocupado, mova antes o que está lá para fora das pastas de dados, sem apagar:
   alguém vai querer comparar.
5. **Só trate como já apagado** o item que consta em `apagamentos.jsonl`, não consta em `registro.json` e cujas partes você
   abriu e reconheceu como o que se mandou apagar. Os dois arquivos são indício, e não prova: a lixeira pode ter voltado
   atrás. Nesse caso, tire as partes da quarentena depois da cópia, e trate a cópia como dado que a pessoa mandou apagar:
   apague-a quando tiver certeza. **Na dúvida, copie a quarentena e espere; nunca apague.**
6. **Com as pastas `<volume>/.apagando/<item>/` vazias nos três volumes**, e só então, tire o manifesto.
7. **Suba a Mesa e leia os avisos da partida.** O item não pode mais aparecer neles. Se você devolveu as partes, o item está
   inteiro na lixeira, e pode ser restaurado ou apagado pela Mesa.

**Um arquivo `.tmp` em `lixeira/.apagando` não é um apagamento.** O de nome `<item>.<8 letras>.tmp` (ou `tmp` seguido de 8
letras, de versões anteriores) é o resto de uma gravação de manifesto que não terminou: disco cheio, ou queda antes de o
nome ser trocado. Não guarda nada, e nenhum apagamento depende dele: o estado é o do manifesto `<item>.json`, se houver. A
partida da Mesa e o apagamento seguinte o removem sozinhos e registram ("temporário(s) de manifesto removido(s)"); com a
Mesa parada, pode ser removido à mão. Enquanto ele existir, a partida avisa de um arquivo estranho, e o livro de registros
e a fonte protegida recebem «não sei» de todas as apurações. Qualquer outro arquivo estranho nessas pastas fica onde está:
o programa não o remove, e quem opera decide.

**No conflito, para ficar com o que foi recriado. Leia antes de fazer: o resultado é MISTURADO.** O item passa a ter o que
foi recriado junto com as outras partes originais, e as duas coisas podem não combinar (por exemplo, rodadas antigas de uma
apuração recriada). Não há como desfazer pela Mesa. **Copie os dois antes, para fora das pastas de dados: o original, que
está na quarentena, e o recriado, que está no lugar**, e confira que as duas cópias abrem. Só então, depois do passo 2: em
`raizes` do manifesto ache a parte cujo lugar está ocupado, mova só essa parte da quarentena para fora das pastas de dados, e
não mexa no que está no lugar nem no manifesto. Na partida seguinte as outras partes do item voltam da quarentena, o que foi
recriado fica onde está, e o item continua na lixeira, para restaurar ou apagar pela Mesa. Guarde as duas cópias até ter
certeza.

**Uma exceção: a fase `renomeando`.** No começo de um apagamento, enquanto as pastas do item são movidas para a quarentena (sob as
travas, e por isso curto), o manifesto em `lixeira/.apagando/<item>.json` está na fase `renomeando`: o item ainda não está inteiro
na lixeira nem inteiro na quarentena, e um backup feito nesse meio o guardaria **sem as pastas já movidas**. Por isso, nessa fase,
o manifesto **é um marcador**, como a trava de cadastro: o backup espera (`VLADO_BACKUP_ESPERA_S`) e, se uma cópia estiver em curso
quando ele surgir, a descarta e refaz. Passada a fase (`removendo`, o ponto sem volta) volta a valer o que está acima: não espera. Se
a Mesa caiu nesse meio, o manifesto fica parado em `renomeando` até a próxima partida desfazê-lo; depois de duas horas parado
(`VLADO_BACKUP_MARCADOR_IDADE_MAX_S`) ele deixa de fazer esperar e o backup segue com um **aviso no manifesto do backup**
(`apagamento interrompido na renomeação ... o item pode estar incompleto neste backup`). A Mesa desfaz a renomeação ao partir e o
item volta inteiro à lixeira; o backup seguinte já o guarda inteiro.

### Registro de auditoria (`registro/`, SEG-02): FORA do backup, de propósito

A Mesa grava os eventos de autenticação, administração e downloads no volume `registro` (ver `MONITORAMENTO.md`). **Decisão: não
entra no backup.** Motivos: (1) tem **IP de pessoas**, retido por 30 dias; o backup guarda até 6 meses (retenção
`diarios=7,semanais=4,mensais=6`), então incluí-lo quebraria a promessa de retenção; (2) o registro serve para investigar o que
aconteceu, não para restaurar o estado; (3) uma restauração troca a pasta de dados e, se o registro morasse junto, **apagaria o
histórico justamente quando ele é mais necessário**. Por isso ele fica num volume à parte, que o serviço `backup` nem monta, e
a restauração não o toca. A chave das referências do registro fica em `segredos/registro_ref.chave`, fora desse volume e fora do
backup comum (só entra se alguém ligar `VLADO_BACKUP_INCLUIR_SEGREDOS=1`, a decisão consciente de sempre). Para um incidente,
copie o volume `registro` como evidência (`INCIDENTE.md` 5.2).

O mesmo volume guarda a contagem das **travas da conversa** (item 13, SEG-08): `registro/travas/AAAA-MM.jsonl`, um evento por
pergunta barrada, com camada, motivo, conta, redação e rodada, **nunca o texto da pergunta**. As recusas da porta (tamanho,
ritmo, complementos), que não custam nada a quem as manda, ficam ao lado, num arquivo por conta e por mês
(`registro/travas/AAAA-MM.porta.<resumo>.jsonl`), com teto por conta (`VLADO_TRAVAS_PORTA_CONTA_MES_MB`, 1 MB, cerca de 4 mil
recusas): a conta que enche o seu deixa de ser gravada até o mês virar, e as outras seguem contando. No pior caso, o volume
cresce 1 MB por conta e por mês. É dali que o dono da redação lê a contagem do mês e do anterior (`travas-contagem`) e o
operador tira os totais (`python scripts/travas_conversa.py totais`, que também diz quantas contas chegaram ao teto da porta).
Como o resto do registro, ela fica fora do backup, de propósito: a restauração não a toca, mas, se o volume `registro` se perder
(servidor novo, volume apagado), a contagem se perde junto e recomeça do zero. Nada da apuração depende dela.

### Fila de extração (`casos/.fila/`, CONF-02): entra no backup

A Mesa grava os envios em `casos/.fila/<lote>/` (pedido, estado, originais recebidos, cópias de trabalho) e só depois de lidos
e publicados eles passam para `casos/<caso>/`. **Decisão: a fila entra no backup**, no estado em que estiver. Motivo: um envio
ainda não publicado só existe ali (o OCR de um PDF grande leva horas); sem a fila, uma restauração faria o envio sumir sem aviso.
Restaurar um lote pendente faz a Mesa processá-lo de novo, sem dano (publicar de novo é idempotente). Detalhes:

- **Fora:** `casos/.fila/.coordenador` (trava de processo, a Mesa recria ao partir) e `casos/.fila/.novo_<id>` (lote sendo
  montado, renomeado quando completo): este é marcador de operação em andamento, então o backup espera até 15 min por ele e
  nunca o copia; um `.novo_*` com mais de 2 h é resto de queda e só vira aviso. O mesmo vale para `casos/.fila/.leitura_<pid>_<id>`
  (só no modo local: o texto de uma leitura em curso, que vai para o lote ao fim da leitura, se ela ainda vale).
- **Ordem:** a fila é copiada **antes** das pastas dos casos (ordem alfabética: o ponto vem primeiro). Se um lote for publicado
  durante a cópia, ele aparece nos dois lugares (inofensivo, a publicação é idempotente) e nunca em nenhum. Um teste confere
  essa ordem; se a fila mudar de nome ou de lugar, avise a Infra.
- **Depois de publicado**, `pedido.json`, `estado.json` e `resposta.json` ficam 24 h na fila e vão junto: são pequenos.
- **Custo:** originais e cópias de trabalho de lotes pendentes entram no arquivo do backup; com muitos envios grandes
  ao mesmo tempo, o backup daquela hora fica maior (e um arquivo que muda durante a leitura vira aviso no manifesto, não falha).
- **Lixeira e apagamento definitivo:** a apuração só vai para a lixeira depois que a leitura dos envios dela termina, e o
  apagamento definitivo da apuração leva junto os lotes dela que ficaram na fila (com os nomes dos arquivos enviados). Os
  backups feitos antes continuam com eles até a retenção vencer, como o resto da apuração.
- **Dois limites declarados** (04/12/2026). O envio que ainda está sendo recebido (`casos/.fila/.novo_<id>`, de um a três
  segundos) não segura a lixeira: se a apuração for para a lixeira nesse instante, o lote é recusado quando a leitura termina,
  quem enviou vê a recusa e a apuração volta da lixeira sem esse documento. E as 24 h dos lotes terminados contam do estado
  final, mas a limpeza só roda quando a fila volta a trabalhar (o envio seguinte, ou a partida da Mesa com lote pendente):
  numa Mesa sem envios, `pedido.json` e `estado.json`, com os nomes dos arquivos, ficam além das 24 h. O apagamento definitivo
  da apuração não depende dessa limpeza: ele leva os lotes dela.

Quem quiser incluir as chaves de API precisa montar `segredos` no serviço e definir `VLADO_BACKUP_INCLUIR_SEGREDOS=1`
(decisão consciente; o manifesto registra `segredos_incluidos`).

**A chave do segundo fator (`segredos/contas.chave`) não se cola de novo.** Ela abre as sementes do segundo fator
guardadas no banco de contas e fica com os segredos, nunca com as contas: quem copiar só o banco não gera códigos.
Por isso o backup agendado, que não monta `segredos`, **não a leva**. Restaurar as contas sem ela deixa todo segundo
fator inutilizável: cada pessoa precisa ser recuperada e cadastrar o aplicativo de novo. Guarde uma cópia dessa chave
junto dos outros segredos do serviço (fora do servidor, com o mesmo cuidado da chave privada do backup), ou inclua os
segredos no backup como acima. O backup manual sem segredos avisa no manifesto quando essa chave existe e ficou de
fora. Nenhum comando do backup lê, imprime ou registra o conteúdo dela.

## Retenção

Padrão `diarios=7,semanais=4,mensais=6`: guarda **todos** os backups dos últimos 7 dias, mais o mais novo de cada uma
das últimas 4 semanas e de cada um dos últimos 6 meses. O mais novo nunca é apagado; só nomes deste ambiente
(`vlado-<ambiente>-...tar.gz.age`) entram na conta. Mude com `VLADO_BACKUP_RETENCAO` no `.env` do ambiente.

## Passo a passo: primeira configuração

### 1. [Dono] Gerar e guardar o par de chaves (uma vez, no seu computador, não no servidor)

```bash
age-keygen -o chave-vlado.txt          # imprime a chave PÚBLICA (age1...) e grava as duas no arquivo
```

- A linha `# public key: age1...` é a **chave pública**: ela vai para `VLADO_BACKUP_DESTINATARIOS`.
- A linha `AGE-SECRET-KEY-1...` é a **chave privada**. Sem ela **nenhum backup abre, para sempre**. Guarde pelo menos
  **duas cópias em lugares diferentes** (gerenciador de senhas e uma cópia impressa ou em pen drive num cofre).
  Nunca no servidor, no git, em e-mail, em chat ou junto do destino dos backups.
- Pode cifrar para **mais de uma chave** (por exemplo, a sua e a de uma pessoa de confiança): separe as chaves
  públicas por vírgula. Qualquer uma das privadas abre o backup.
- Instalar o `age`: https://github.com/FiloSottile/age (Windows, macOS, Linux; ou `apt install age`).

### 2. [Dono] Escolher o destino fora do servidor (decisão D7) e criar as credenciais

Qualquer serviço compatível com S3 (Backblaze B2, Wasabi, Cloudflare R2, MinIO próprio...) ou um servidor SFTP.
Recomendações para o destino:

- bucket **privado**, em **outro fornecedor ou outra conta** que o servidor do Vlado;
- credenciais **só deste bucket**; se o fornecedor permitir, ligue **versionamento / bloqueio de objeto (object
  lock)** com a retenção que o dono decidir, para que um servidor invadido não consiga apagar os backups. Sem isso, a
  credencial precisa poder apagar (a retenção apaga cópias vencidas) e um invasor também poderia;
- anote o endereço do serviço (endpoint), a região, o nome do bucket e o par de chaves de acesso.

### 3. Preencher o ambiente (quem opera, com o dono presente: **o dono digita as chaves**)

No `deploy/ambientes/<ambiente>.env` (fora do git):

```
VLADO_BACKUP_DESTINO=fora:NOME-DO-BUCKET/vlado-<ambiente>
VLADO_BACKUP_DESTINATARIOS=age1...        # a chave PÚBLICA do passo 1
```

E as credenciais do destino em `deploy/ambientes/<ambiente>-backup.env` (também fora do git; `chmod 600`):

```
# S3 compatível
RCLONE_CONFIG_FORA_TYPE=s3
RCLONE_CONFIG_FORA_PROVIDER=Other
RCLONE_CONFIG_FORA_ENDPOINT=https://s3.exemplo.com
RCLONE_CONFIG_FORA_REGION=us-east-1
RCLONE_CONFIG_FORA_ACCESS_KEY_ID=...
RCLONE_CONFIG_FORA_SECRET_ACCESS_KEY=...
```

```
# ou SFTP (rsync/ssh equivalente)
RCLONE_CONFIG_FORA_TYPE=sftp
RCLONE_CONFIG_FORA_HOST=backup.exemplo.com
RCLONE_CONFIG_FORA_USER=vlado
RCLONE_CONFIG_FORA_KEY_PEM=-----BEGIN OPENSSH PRIVATE KEY-----\n...\n-----END OPENSSH PRIVATE KEY-----
```

(No SFTP, o rclone sem `known_hosts` aceita qualquer chave de servidor: o conteúdo continua cifrado, mas um
interceptador poderia impedir os envios. Prefira S3.) O nome `FORA` é o do remoto e deve casar com o prefixo de
`VLADO_BACKUP_DESTINO`. Para um destino em pasta local de teste, use um caminho absoluto no lugar de `fora:...`.

### 4. Subir e conferir

```bash
docker compose -p vlado-<ambiente> --env-file deploy/ambientes/<ambiente>.env up -d --build
docker compose -p vlado-<ambiente> --env-file deploy/ambientes/<ambiente>.env ps          # backup deve estar "healthy"
docker compose -p vlado-<ambiente> --env-file deploy/ambientes/<ambiente>.env exec -T backup python scripts/backup.py rodada
docker compose -p vlado-<ambiente> --env-file deploy/ambientes/<ambiente>.env exec -T backup python scripts/backup.py listar
```

Para testar na hora (sem esperar o horário), `VLADO_BACKUP_AO_INICIAR=1` no `.env` faz uma rodada ao subir.
Opcional: `VLADO_BACKUP_PING_URL` com o endereço de um serviço de "batimento" (healthchecks.io ou similar): recebe um
aviso a cada sucesso e `/fail` a cada falha, e o serviço pode alertar quando o aviso **deixar de chegar**.

## Onde a chave privada pode estar e onde nunca

| Pode | Nunca |
|---|---|
| No cofre do dono: gerenciador de senhas e cópia impressa ou em pen drive guardados | No **disco do servidor** de produção ou de homologação (arquivo, `.env`, histórico do shell, pasta de trabalho) |
| Na **memória** da sessão de quem restaura, durante o comando (variável de ambiente digitada ou colada, depois descartada) | No mesmo lugar que as credenciais do destino dos backups: quem pega as duas abre todos os backups |
| Num pen drive montado só durante a restauração e retirado em seguida | No repositório, em e-mail, em chat, em captura de tela, em volume Docker, na imagem ou em log |

O servidor de produção **só tem a chave pública**. A chave privada entra numa máquina apenas no momento de restaurar, e
a regra é: **não deixar rastro em disco**.

### Como informar a chave sem gravá-la

Em vez de `cat arquivo` (que exige a chave em um arquivo na máquina), cole-a no terminal sem eco e sem histórico:

```bash
IFS= read -rs -d '' VLADO_BACKUP_CHAVE_PRIVADA      # cole a chave, Enter, e Ctrl+D; nada aparece na tela
export VLADO_BACKUP_CHAVE_PRIVADA
# ... comandos de verificar e restaurar abaixo ...
unset VLADO_BACKUP_CHAVE_PRIVADA                    # ao terminar; feche o terminal
```

Se a chave estiver num pen drive, monte-o, leia dele (`VLADO_BACKUP_CHAVE_PRIVADA="$(cat /mnt/pendrive/chave-vlado.txt)"`),
desmonte e retire. Durante o comando a chave existe no ambiente do contêiner de restauração (visível a quem tem acesso
ao Docker daquela máquina, e só enquanto ele roda; o `--rm` o apaga). Por isso: restaure numa máquina em que só quem
restaura tem acesso.

## Ensaio de restauração (faça antes de depender do backup e repita a cada trimestre)

**Faça o ensaio em OUTRA máquina** (o computador do dono ou um servidor temporário com Docker), **não no servidor que
produz os backups**. Motivos: prova que o backup restaura sem depender do servidor original, e a chave privada nunca
chega ao disco que guarda as credenciais do destino. Nessa máquina:

- clone este repositório na mesma versão e crie um `deploy/ambientes/<ambiente>.env` **mínimo**, só com
  `VLADO_AMBIENTE`, `VLADO_DOMINIO` (pode ser `localhost`), `VLADO_VERSAO` e `VLADO_BACKUP_DESTINO`;
- as credenciais do destino ficam em `deploy/ambientes/<ambiente>-backup.env`. **Use uma credencial só de leitura** (crie
  outra no fornecedor, sem permissão de gravar ou apagar), assim a máquina de ensaio não consegue alterar os backups;
- use um projeto separado e vazio (`-p vlado-restauracao`), **nunca** os volumes do ambiente em uso.

```bash
# informe a chave como mostrado acima (read -rs), depois:

# 1) conferir sem restaurar: decifra, confere todos os hashes, não escreve dado nenhum
docker compose -p vlado-restauracao --env-file deploy/ambientes/<ambiente>.env --profile restauracao run --rm -T restauracao \
  python scripts/backup.py verificar --do-destino ultimo --identidade-env VLADO_BACKUP_CHAVE_PRIVADA

# 2) restaurar o último backup em volumes novos
docker compose -p vlado-restauracao --env-file deploy/ambientes/<ambiente>.env --profile restauracao run --rm -T restauracao

# 3) subir a Mesa sobre os dados restaurados e conferir
docker compose -p vlado-restauracao --env-file deploy/ambientes/<ambiente>.env up -d vlado caddy

unset VLADO_BACKUP_CHAVE_PRIVADA
```

Conferir: `/saude` responde; as contas entram (todos precisam fazer login de novo: a restauração apaga as sessões); os
casos e as rodadas abrem; documentos têm o mesmo hash. Ao terminar, `down -v` do projeto de ensaio (é um projeto de
teste: nele pode) e apague a pasta clonada se a máquina não for sua.
Para restaurar um backup específico: `--do-destino NOME-DO-ARQUIVO` (veja os nomes com `listar`).

**A restauração recusa rodar com a Mesa no ar.** Ela troca o conteúdo das pastas de dados; se o app estivesse gravando,
poderia misturar dois estados. O comando procura o app em `VLADO_VIGIA_URL` (padrão `http://vlado:8765/saude`); se ele
responder, a restauração para com uma mensagem. Pare antes: `stop vlado backup`. Só use `--mesmo-com-a-mesa-no-ar` se
tiver certeza de que ninguém está usando e o endereço aponta para outro lugar.

## Em desastre (servidor perdido)

1. Servidor novo com Docker e este repositório na versão (`VLADO_VERSAO`) em uso; `.env` do ambiente e credenciais do
   destino de volta (guarde uma cópia **fora** do servidor, no cofre do dono, **separada da chave privada**).
2. **[Dono]** a chave privada (passo 1) é colada **no terminal** de quem restaura, com `read -rs` (acima), ou lida de
   um pen drive que é retirado em seguida. **Não a grave no disco do servidor novo**: ele passará a guardar as
   credenciais do destino. Se o servidor novo é a única máquina disponível, restaure, `unset` a variável, e só então
   configure o `backup` agendado (que só tem a chave pública).
3. `restauracao` como no ensaio, mas com o `-p` do ambiente real, e depois `up -d`. Se o serviço estiver rodando,
   `stop vlado backup` antes (a restauração se recusa a rodar com o app no ar).
4. Reaponte o DNS (**[Dono]**) quando a Mesa responder no servidor novo.

Perda máxima esperada: o que foi gravado desde o último backup (até 24 h). Para reduzir, rode `rodada` à mão antes de
uma atualização e depois de um cadastro grande.

## Conversa danificada por uma queda e sem ponto salvo: como tirá-la do caminho

Uma queda de energia pode devolver `conversas/<id>/conversa.json` vazio, só com bytes zero ou cortado. A Mesa então lê a
conversa da cópia de fecho, `conversas/<id>/conversa.fecho.json` (gravada a cada ponto salvo e, numa conversa nova, logo
depois da primeira gravação), e a regrava quando alguém a abre. **Este roteiro é só para a conversa que ficou sem essa
saída**: o `conversa.json` não se lê, e a cópia de fecho não existe, não se lê ou não traz o `id` da pasta. É raro (uma
conversa criada numa versão anterior, que ainda não tinha tido um ponto salvo; uma cópia que se perdeu), e a Mesa não a
conserta sozinha: sem ler a conversa, não sabe quais análises são dela.

**Como se reconhece.** Na lista da apuração, a equipe vê a conversa sem título e sem rodadas (um convidado não a vê), e
ela não abre: "Esta conversa foi danificada por uma queda de energia e não tem um ponto salvo legível." Enquanto a pasta
dela estiver em `conversas/`:

- uma conversa ou uma rodada dessa apuração não vai para a lixeira: "Uma conversa desta apuração está danificada e sem
  ponto salvo legível; nada foi alterado.". **A apuração inteira vai**, e a conversa danificada vai com ela;
- o apagamento definitivo de uma conversa ou de uma rodada dessa apuração é recusado: "Nada foi apagado: uma conversa
  desta apuração não se lê...". **O da apuração inteira não é recusado, e leva a conversa danificada junto.** O das
  outras apurações segue normal;
- a exportação dos dados de quem alcança essa apuração sai marcada como incompleta nos itens criados;
- cada backup guarda o arquivo como está e avisa de um "arquivo que não passa na própria validação, guardado assim mesmo".

A Mesa sabe de qual apuração a conversa é pelo índice: `conversas/.por_caso/<apuração>/<id>`, um arquivo vazio feito quando
a conversa é criada. **Sem essa marca, ninguém sabe de qual é**: a conversa não aparece em lista nenhuma, e todo apagamento
definitivo, de qualquer apuração, é recusado ("Nada foi apagado: há uma conversa gravada que não se lê...").

O id está no registro do servidor: `Conversa <id> ilegível na lista`, a cada vez que alguém abre a lista da apuração, e
`Apagamento definitivo recusado: conversas/<id>`, a cada recusa.

**Se a redação vai apagar a apuração inteira, este roteiro não é preciso**, desde que a marca do índice exista: pela Mesa,
ela manda a apuração para a lixeira e a apaga definitivamente, e a conversa danificada sai junto. O registro do servidor
guarda a linha `Apagamento definitivo <item>: a conversa <id> não se lia e saiu com a apuração inteira`. O roteiro é para a
apuração que fica, e para a conversa sem marca.

Resolver é à mão, com a Mesa parada. **Nada é apagado: a pasta sai do caminho e fica guardada.**

1. **Pare a Mesa e o backup.**
2. **Confira que é este o caso.** Em `conversas/<id>/`, o `conversa.json` está vazio, só com zeros ou cortado, e o
   `conversa.fecho.json` não existe ou está do mesmo jeito. **Se o `conversa.fecho.json` abre e traz o `id` da pasta, pare
   aqui: não é este roteiro.** Suba a Mesa e abra a conversa (se ela estiver na lixeira, restaure antes): ela volta do
   último ponto salvo.
3. **Anote de qual apuração ela é**: o nome da pasta de `conversas/.por_caso/` que tem um arquivo com o id da conversa. Sem
   essa marca, a apuração não se sabe por aqui.
4. **Mova a pasta `conversas/<id>/` inteira para fora das pastas de dados**: um lugar que a Mesa não monta e que o backup
   não copia, com um nome que diga o que é e de quando (por exemplo, `conversa-danificada-<id>-<data>/`). **Mover, e nunca
   apagar.** Se o destino fica em outro disco ou volume, mover é copiar e depois remover: confira a cópia (os mesmos
   arquivos, os mesmos tamanhos) antes de remover a de origem. O `eventos.jsonl` dessa pasta é a conversa (as perguntas e
   as respostas): **é dado da redação, sob o mesmo sigilo, esteja onde estiver.**
5. **Não mexa na marca do índice** (`conversas/.por_caso/<apuração>/<id>`): a Mesa não lê a marca de uma conversa que não
   existe mais, e ela guarda a resposta do passo 3 enquanto a apuração existir. Guarde também a sua anotação do passo 3:
   **o apagamento definitivo da apuração inteira leva as marcas dela**, e esta vai junto.
6. **Suba a Mesa.** A conversa não está mais na lista. As conversas e as rodadas dessa apuração voltam a ir para a lixeira
   e a ser apagadas definitivamente, e a exportação deixa de sair incompleta por causa dela.

**O que fica, e de quem é a decisão:**

- **As análises dessa conversa continuam na apuração**, em `execucoes/<apuração>/`. Na tela de gerenciar elas aparecem como
  análises avulsas, e a redação as guarda ou apaga pela Mesa.
- **Se a conversa estava na lixeira, o item dela continua lá.** Apagado definitivamente pela Mesa, ele leva as rodadas que
  registrou quando foi para a lixeira; a pasta movida, não.
- **A conversa não volta sozinha, e este roteiro não a recupera.** O que se lê dela está no `eventos.jsonl` da pasta
  movida. Trazer o `conversa.json` de um backup anterior à queda é outro caminho, que este roteiro não cobre.
- **A pasta movida saiu do backup e do alcance da Mesa.** Diga à redação que ela existe e onde está. Quando a redação
  apagar definitivamente a conversa ou a apuração, ou pedir, **apague também a pasta movida, à mão**: o apagamento da Mesa
  não a alcança mais. Os backups feitos antes de movê-la continuam com ela até a retenção vencer.
  **A marca não guarda mais a resposta do passo 3 depois que a apuração inteira é apagada.** Para saber de qual apuração
  era a pasta movida, vale a sua anotação.
- **Para devolver**: com a Mesa parada, a pasta volta para `conversas/<id>/`. **Só se devolve enquanto a apuração dela
  existir.** Depois do apagamento definitivo da apuração inteira, a marca saiu e a pasta devolvida fica sem apuração: a
  Mesa passa a recusar o apagamento definitivo de conversa de outra apuração (`conversa_ilegivel`), até a pasta sair de
  novo. O log do apagamento diz os ids das marcas que saíram sem a conversa estar nele: procure por `saíram do índice`.

## Limitações conhecidas (declaradas, sem mudança de código)

São riscos pequenos, medidos ou raciocinados na revisão da fase 2, que ficam como estão por ora. Cada um diz o que
observar.

| | Limitação | O que acontece e o que fazer |
|---|---|---|
| J3 | **Acervo grande com gente trabalhando pode impedir o backup de fechar.** Toda operação que termina durante a cópia (cadastro, congelamento de rodada...) faz o backup recomeçar: três tentativas e nova rodada 60 min depois. Uma cópia de 300 MB levou cerca de 70 s numa máquina carregada. | Com vários gigabytes e uso no horário do backup, ele pode não fechar. O aviso é o serviço `backup` ficar `unhealthy` depois de 30 h sem sucesso. Se acontecer: mude `VLADO_BACKUP_HORARIO_UTC` para a madrugada (o padrão, 06:30 UTC, já é 03:30 em Brasília) ou faça `rodada` à mão quando ninguém estiver cadastrando. |
| J5 | **A assinatura da trava de cadastro é o `stat` do arquivo** (inode, mtime, ctime). Uma operação que comece e termine dentro do mesmo "tique" do relógio do sistema de arquivos em que a anterior soltou a trava não muda o mtime. | Janela de milissegundos, que não se conseguiu provocar. Se um dia um backup restaurado parecer sem um cadastro feito no instante do backup, repita o backup: o seguinte o inclui. |
| J6 | **No Windows (só desenvolvimento) a sonda lê o texto do registro da trava**: depois de uma queda ele fica "ocupada", e o `criar` manual recusa até a próxima operação que use a trava. | Não afeta o servidor (Linux, `flock`). No Windows de desenvolvimento, a recusa passa na próxima operação que use a trava (um cadastro qualquer). |
| J8 | **O volume `tmp_vlado` não tem teto de tamanho** (escolha da I1: temporário de OCR em disco, não em memória, para PDF grande não derrubar o OCR). Um OCR descontrolado pode encher o disco dos dados. | Deixe espaço livre (o exemplo de ambiente pede), e acompanhe o disco: a vigia avisa quando passa do limite (`VLADO_VIGIA_DISCO_MIN_GB`, ver `MONITORAMENTO.md`). O volume é esvaziado a cada partida do app. |
| J2 | A credencial do destino precisa poder apagar (a retenção apaga cópias vencidas); um servidor invadido, então, apaga os backups. | Use versionamento ou bloqueio de objeto no bucket (passo 2 acima). Item do dono (P17). |

## Restauração pela entrada padrão (`restaurar -`)

`python scripts/backup.py restaurar - < dados.tar.gz` lê um `.tar.gz` **em claro** da entrada padrão. O fluxo é gravado em um
arquivo privado (0600) na pasta de trabalho, em blocos de 1 MiB (a memória não cresce com o tamanho), conferido e
apagado ao terminar, com ou sem erro. **Teto: 10 GB**; acima disso a restauração recusa, com mensagem, sem tocar nos
dados. Mude com `VLADO_BACKUP_STDIN_MAX_GB`. Para backups cifrados ou maiores, informe o arquivo ou `--do-destino`.
Se a decifragem ou a leitura falhar (chave errada, arquivo truncado), as pastas temporárias de `/trabalho/tmp` são
removidas na hora.

## Versões do `age` e do `rclone` na imagem de backup

A imagem `backup` instala `age 1.1.1` e `rclone 1.60.1` por versão fixada (`age=1.1.1-1*`, `rclone=1.60.1+dfsg-2*`),
e o build confere o que foi instalado. A fixação deixa passar as correções de segurança do Debian na mesma versão e o
sufixo de recompilação. Se o Debian oferecer outra versão, o build **falha de propósito**: nada muda sozinho. Para
atualizar, troque as duas versões no `Dockerfile` (estágio `backup`) e em `testes/test_dockerfile_endurecido.py`,
reconstrua e refaça o ensaio de restauração.

## Pendências que dependem de pessoa

| | Quem |
|---|---|
| Gerar o par de chaves `age` e guardar a privada em dois lugares | Dono |
| Escolher o destino fora do servidor e criar bucket e credenciais (D7) | Dono |
| Preencher `VLADO_BACKUP_DESTINO`, `VLADO_BACKUP_DESTINATARIOS` e o arquivo de credenciais no servidor | Dono (digita), operador (conduz) |
| Primeiro ensaio de restauração no servidor real e registro do resultado | Operador, com o dono |
| Alerta quando o backup falhar (endereço de batimento ou e-mail do alerta da Onda 1) | Dono escolhe o canal |
