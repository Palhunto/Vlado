# Monitoramento e alertas

Quando a Mesa cai, alguém precisa saber **sem depender de um usuário reclamar**. Há duas camadas, porque cada uma vê
o que a outra não vê. Passo a passo para o dono e para quem opera; o que é ato de pessoa está marcado **[Dono]**.

## Duas camadas e por que as duas

| Camada | O que é | Pega | Não pega |
|---|---|---|---|
| **A. Batimento de dentro** (serviço `backup`, variável `VLADO_VIGIA_PING_URL`) | A cada minuto confere o `/saude` do app e o disco livre e avisa um endereço do **healthchecks.io**. Se algo falha, avisa `<endereço>/fail` na hora. Se o servidor ou o contêiner parar, **os avisos deixam de chegar** e o serviço alerta pelo silêncio. | App fora do ar, disco quase cheio, servidor desligado, contêiner de backup parado, rede do servidor caída | DNS errado, certificado vencido, porta 443 fechada: de dentro tudo parece bem |
| **B. Verificação de fora** (UptimeRobot ou equivalente) | A cada 5 min acessa `https://<domínio>/saude` pela internet e exige a palavra-chave `"ok": true`. | O que o usuário enfrenta: DNS, certificado, Caddy, firewall, provedor | Disco cheio e backup parado (isso a camada A e o aviso do backup pegam) |

Além disso, o **backup** tem o próprio aviso (`VLADO_BACKUP_PING_URL`): um batimento por dia, e `/fail` quando falha.

### Por que estes serviços

- **healthchecks.io** (para A e para o backup): modelo de "interruptor do homem morto". Quem avisa é o servidor; o
  alerta nasce do **silêncio**, então funciona mesmo com o servidor inteiro fora do ar. Código aberto, plano gratuito
  com vários checks, alertas por e-mail, Telegram, Slack e webhook. O endereço recebe só uma visita vazia ou uma frase
  de estado ("Mesa sem resposta", "Pouco disco livre: 2,0 GB"): nada de conta, caso, documento ou senha.
- **UptimeRobot** (para B): verificação de fora, a cada 5 min no plano gratuito, com palavra-chave e alertas por
  e-mail e mensageiros. Equivalentes: Better Stack, Uptime Kuma. **Uptime Kuma só vale hospedado em outra máquina**: no
  mesmo servidor ele cai junto com a Mesa. Confira os limites vigentes do plano gratuito no site de cada serviço
  (mudam); nenhum plano pago é necessário.
- O alvo `/saude` é público e só responde `{"ok": true}`: não expõe dado nenhum.

## Passo a passo

### 1. [Dono] Criar os checks no healthchecks.io (um conjunto por ambiente)

1. Crie a conta em https://healthchecks.io e um projeto "Vlado".
2. Crie o check **`vlado-<ambiente>-vigia`**: período **1 minuto**, tolerância (grace) **5 minutos**. Copie o endereço
   de batimento (`https://hc-ping.com/<uuid>`).
3. Crie o check **`vlado-<ambiente>-backup`**: período **1 dia**, tolerância **6 horas** (o backup roda às 06:30 UTC).
   Copie o endereço.
4. Em **Integrations**, ligue ao menos **dois canais** (e-mail do dono e Telegram ou Slack de quem opera) e associe aos
   dois checks. Um alerta que só chega a uma caixa de e-mail ignorada não é alerta.

### 2. [Dono digita, operador conduz] Colocar os endereços no ambiente

No `deploy/ambientes/<ambiente>.env` (fora do git; os endereços são segredos leves: quem os conhece pode simular
batimento):

```
VLADO_VIGIA_PING_URL=https://hc-ping.com/<uuid-do-vigia>
VLADO_BACKUP_PING_URL=https://hc-ping.com/<uuid-do-backup>
# VLADO_VIGIA_DISCO_MIN_GB=5        # abaixo disso a vigia avisa falha (padrão 5 GB)
```

Aplicar: `docker compose -p vlado-<ambiente> --env-file deploy/ambientes/<ambiente>.env up -d`. No painel, o check
`vigia` fica verde em um minuto.

### 3. [Dono] Criar o monitor de fora (UptimeRobot)

1. Crie a conta e um monitor do tipo **Keyword**: URL `https://<domínio>/saude`, palavra-chave `"ok": true`, alertar
   quando a palavra **não existe**, intervalo 5 min.
2. Associe os mesmos canais de alerta (e-mail e mensageiro). Se o serviço oferecer aviso de vencimento de certificado,
   ligue (14 e 7 dias antes).
3. Um monitor por ambiente que estiver no ar (editorial, demonstração, homologação com domínio real).

### 4. Fazer o teste do alerta (antes de depender dele, e a cada trimestre)

O alerta só vale se já o vimos disparar. Em **horário combinado**, avisando a equipe:

| Teste | Como | Esperado |
|---|---|---|
| Mesa cai | `docker compose -p vlado-<ambiente> --env-file deploy/ambientes/<ambiente>.env stop vlado` | em até 1 min o check `vigia` fica **vermelho** (falha enviada) e chega o alerta; em até ~10 min o UptimeRobot também alerta |
| Servidor mudo | `stop backup` (para o batimento) e aguarde | em até 6 min o `vigia` alerta pelo **silêncio** (tolerância de 5 min) |
| Backup falha | `exec -T backup python scripts/backup.py rodada` com o destino temporariamente errado em um ambiente de teste | o check `backup` recebe `/fail` e alerta |
| Volta ao normal | `start vlado` e `start backup` (ou `up -d`) | os checks voltam a verde e chega o aviso de recuperação |

Anote data, quem recebeu e em quanto tempo no registro de verificação do ambiente.

## O que cada alerta significa e o que fazer

| Alerta | Significado | Roteiro |
|---|---|---|
| `vigia` vermelho "Mesa sem resposta em /saude" | o app não responde ao serviço de backup, dentro do servidor | `deploy/INCIDENTE.md` > Mesa fora do ar |
| `vigia` vermelho "Pouco disco livre" | o disco do servidor passou do limite | INCIDENTE.md > Disco cheio |
| `vigia` sem batimento (silêncio) | servidor desligado, rede ou Docker parados | INCIDENTE.md > Mesa fora do ar (comece pelo painel do provedor) |
| UptimeRobot alerta e a `vigia` está verde | o problema é de fora: DNS, certificado, firewall, provedor | INCIDENTE.md > Certificado vencido |
| `backup` vermelho ou em atraso | backup falhou ou não rodou | INCIDENTE.md > Backup falhando |
| E-mail de aviso de gasto do provedor (Anthropic ou OpenAI) | o gasto do mês na conta do provedor chegou ao aviso posto no painel | Seção "Teto de gasto no painel do provedor" abaixo: confira o custo na Mesa e decida, com o dono, se o limite sobe |
| Perguntas param com "O limite de gasto definido no painel do provedor da IA foi atingido" | o provedor recusou as chamadas: o limite do painel foi atingido | Mesma seção: só o dono sobe o limite; o que foi concluído fica e a retomada segue da etapa |

## Registro de acesso (para investigar, não para monitorar)

O Caddy grava uma linha JSON por requisição em `/var/log/caddy/acesso.log` (volume `caddy_logs`): horário, IP, método,
host, caminho com o token mascarado, status, duração e tamanho. **Não grava** corpo, query string, cookies,
Authorization, nem nenhum outro cabeçalho. O log padrão do contêiner (o que `docker logs caddy` mostra, inclusive os
erros 502 de quando a Mesa está fora do ar) leva o mesmo filtro: sem URI, sem cabeçalhos de requisição nem de resposta.
Rotação: 20 MiB por arquivo, 20 arquivos, no máximo 30 dias. Esse registro
tem **IP de pessoas**: trate como dado pessoal (acesso restrito, 30 dias) e informe a retenção na política de
privacidade do dono. Para ler: `docker compose -p vlado-<ambiente> --env-file ... exec caddy tail -n 100 /var/log/caddy/acesso.log`.

## Registro de auditoria da Mesa (SEG-02): quem entrou, quem administrou, quem baixou

Além do registro do Caddy (rede), a Mesa grava um registro próprio de **autenticação, administração e downloads**, uma linha
JSON por evento, no volume `registro` (`/app/registro`, arquivo `auditoria-AAAA-MM-DD.jsonl`, um por dia UTC). Cada linha leva
**horário UTC, evento, resultado, conta, IP, origem e operação**:

| Grupo | Eventos |
|---|---|
| Autenticação | `login_ok`, `login_falha` (motivo: `credenciais`, `bloqueado`, `limite_ip`), `login_bloqueado`, `logout`, `sessao_expirada` (motivo `expirada` ou `inatividade`, uma linha por sessão), `senha_definida`, `ativacao_falha` |
| Administração | `conta_criada`, `conta_desativada`, `conta_reativada`, `acesso_alterado` (campos mudados e o papel novo), `recuperacao_emitida`, `primeiro_admin`, `admin_recusada` (operação recusada), `operacao_negada` (convidado tentando o que não pode) |
| Downloads | `download` (tipo `original` ou `exportacao`, operação, tamanho em bytes, resultado `ok`, `falha` ou `interrompido`) |
| Pedidos recusados | `pedido_recusado` (o 429 por excesso de pedidos em curso do mesmo endereço, CONF-03): **uma linha por IP e por minuto**, com `quantidade`, como as falhas de login acima do limite; classe anônima (teto de 50 MB por dia) |
| Do registro | `evento_arquivado` (um evento que saiu da janela de 1000 do `acesso.json`), `registro_cheio` (com a `classe` que estourou: `anonimo` ou `total`) |

**O que nunca entra, por construção:** só uma lista fechada de campos é aceita, cada um com formato estrito; senha, token,
link de ativação, cookie, chave, pergunta, conteúdo e nome de documento ou de arquivo, e o **nome do caso** não cabem e são
descartados. Duas referências com chave existem para correlacionar sem expor o texto: `login_ref` (login digitado de uma
conta que não existe: pode ser a senha digitada no campo errado) e `caso_ref` (o caso de um download), 12 caracteres de um
HMAC-SHA256 com uma chave aleatória guardada **fora do volume do registro**, em `segredos/registro_ref.chave` (o serviço de
backup não monta `segredos/` e o backup comum não o inclui): quem copiar só o registro não consegue conferir um palpite de senha
ou de caso. A mesma referência aparece sempre que o mesmo texto é usado, o que mostra uma varredura de senhas ou quem baixou do
mesmo caso, sem revelar nada. O `log_message` do servidor continua sem registrar consultas.

**Retenção e tamanho:** 30 dias (`VLADO_REGISTRO_RETENCAO_DIAS`, o mesmo do Caddy), apagados sozinhos. Um anônimo não pode
apagar a auditoria enchendo o dia: (1) o teto `VLADO_REGISTRO_DIA_MAX_MB` (50 por dia) vale **só para as falhas que qualquer um
gera sem conta** (`login_falha`, `ativacao_falha`); passado o teto elas são descartadas e o dia grava um aviso `registro_cheio`
(classe `anonimo`); (2) entrada com sucesso, administração, downloads e os demais eventos têm **cota própria, 4 vezes maior**, e
continuam gravando com o dia cheio de falhas (aviso `registro_cheio`, classe `total`, só se essa cota também estourar); (3) as
falhas repetidas do mesmo IP **acima do limite de 20 por minuto** viram **uma única linha por IP e por minuto**, com a contagem
(`quantidade`), em vez de uma por pedido. Um `registro_cheio` é alerta de inundação: veja o `ip` e a `quantidade` das linhas
agregadas. **IP é dado pessoal**: trate
como o registro do Caddy (acesso restrito, 30 dias) e informe a retenção na política de privacidade. O registro **não entra
no backup** (ver `BACKUP.md`) e a falha ao gravar nunca derruba um pedido (aviso sem conteúdo no log do contêiner).

**Modo local (sem Docker):** a Mesa instalada no Windows ou iniciada a partir do código também grava o registro, em
`<pasta de dados>/registro/` (criada no primeiro evento; fica fora do git, com a chave em `<pasta de dados>/segredos/`).
Vale para o modo `local-contas` e para os downloads do modo `local`: são os mesmos eventos, com o IP `127.0.0.1`.

Para ler (no servidor, só quem opera):

```bash
$DC exec vlado sh -c 'cat /app/registro/auditoria-*.jsonl' > auditoria.jsonl      # tudo
$DC exec vlado sh -c 'grep -h "\"evento\":\"login_falha\"" /app/registro/auditoria-$(date -u +%F).jsonl | tail -50'   # falhas de hoje
$DC exec vlado python -c "import json,sys,collections; c=collections.Counter((l['ip'],l.get('motivo')) for l in map(json.loads, open('/app/registro/auditoria-'+sys.argv[1]+'.jsonl')) if l['evento']=='login_falha'); print(c.most_common(10))" 2026-11-22
```

O que procurar: rajadas de `login_falha` do mesmo `ip` ou do mesmo `login_ref` (varredura de senhas), `login_ok` de IP novo
logo depois de `login_falha`, `recuperacao_emitida` ou `acesso_alterado` que ninguém pediu, `operacao_negada` repetida de um
convidado, `download` em volume ou fora do horário, `registro_cheio` (alguém está inundando o registro).

## Exemplo de conta excluída que ficou no disco (limite declarado)

Quando uma conta é excluída, pela própria pessoa ou removida pelo dono da redação, a apuração de exemplo dela é apagada
junto. Antes de apagar os arquivos, a Mesa para as conversas que a conta tem em curso e espera até 10 segundos as do exemplo
acabarem. Se mesmo assim o apagamento for recusado (uma consulta aos documentos que não termina, um arquivo em uso, uma falha
de leitura), **a conta sai do mesmo jeito** e o exemplo fica **inteiro no disco e fora da lixeira**. Ninguém o alcança pela
Mesa: a conta não existe mais, e o dono da redação nunca alcança o exemplo de outra pessoa. **Nada o apaga depois sozinho**:
não há varredura na partida. É um limite declarado (04/12/2026).

**Como achar.** O registro do contêiner ganha uma linha por exemplo que ficou, com o id do exemplo, o id da conta e o erro
que recusou o apagamento:

```text
Exemplo exemplo_<32 hex> da conta excluída <16 hex> ficou no disco: os arquivos não foram apagados (<erro>). Ninguém o alcança pela Mesa, e nada o apaga depois sozinho; para removê-lo, veja deploy/MONITORAMENTO.md.
```

```bash
$DC logs vlado 2>&1 | grep "ficou no disco: os arquivos não foram apagados"
```

O `<erro>` vem como nas linhas do exemplo na partida (abaixo, com o que cada nome de erro do sistema quer dizer): o tipo, o
nome do erro do sistema quando foi ele que recusou, o lugar do código (arquivo do programa e linha) e, quando há, o que o
causou, como em `ValueError em apagamento.py:1360, causada por PermissionError (EACCES) em apagamento.py:1344`. **O caminho do
arquivo recusado nunca vem, e a linha não traz rastro do erro abaixo dela.**

**Como remover.** Confira se a pasta existe (`$DC exec vlado ls /app/casos/exemplo_<32 hex>`). Se não existe, não há o que
fazer: a conta foi excluída enquanto o exemplo ainda era montado, e a montagem descartou o que tinha feito. Se existe,
reinicie a Mesa, o que encerra a consulta presa (depois da partida nenhuma conversa desse exemplo volta a rodar, porque
ninguém o alcança), e rode o mesmo apagamento definitivo que a Mesa usa. **Não pule o reinício**: o comando roda fora da Mesa
e não vê o que ela ainda tem em curso; sem ele, apagaria por baixo de uma consulta que ainda grava. O comando só aceita
apuração de exemplo (o id `exemplo_` e a marca gravada pelo servidor): uma apuração de verdade é recusada.

```bash
$DC restart vlado
$DC exec vlado python -c "import sys; sys.path.insert(0, 'scripts'); from pathlib import Path; import exemplo; exemplo.apagar_arquivos(Path(sys.argv[1]), sys.argv[2], quem='operador'); print('apagado')" /app exemplo_<32 hex>
```

A resposta `apagado` quer dizer que saíram a pasta da apuração, as conversas dela e a linha do catálogo; o apagamento entra em
`lixeira/apagamentos.jsonl` como os outros, com `quem` igual a `operador`. Um erro no lugar dela é a recusa: a última linha diz
o motivo. No modo local (sem Docker) vale o mesmo comando sem o `$DC exec vlado`, com o Python que roda a Mesa, da pasta do
programa (a que tem `scripts/`) e com a pasta de dados da instalação no lugar de `/app`; feche a Mesa antes, em vez de
reiniciar o contêiner. Cópias em backups já feitos não são apagadas (`BACKUP.md`).

**Duas outras linhas da mesma exclusão**, com o `<erro>` no mesmo formato, sem o caminho e sem rastro:

```bash
$DC logs vlado 2>&1 | grep -E "não paradas antes de apagar os arquivos|Estado do primeiro uso não apagado"
```

- `Conversas do exemplo não paradas antes de apagar os arquivos, na exclusão da conta <16 hex> (<erro>).` A Mesa não
  conseguiu parar o que a conta tinha em curso nem esperar as conversas do exemplo. A conta saiu, e o apagamento dos arquivos
  foi tentado do mesmo jeito: se o exemplo ficou, a linha `ficou no disco` vem logo depois desta, e vale o roteiro acima. Sem
  ela, nada a fazer.
- `Estado do primeiro uso não apagado com a conta <16 hex> (<erro>).` A conta saiu, e ficou em `ajustes/primeiro_uso.json` a
  entrada dela: o id da conta e o estado do primeiro uso (o passeio visto ou pulado, o exemplo removido, a falha da última
  montagem). A conta não existe mais, e essa entrada não muda nada para ninguém; nada a apaga depois sozinho. Para retirá-la,
  com a Mesa de pé ou parada (o comando usa a mesma trava de arquivo que a Mesa):

```bash
$DC exec vlado python -c "import sys; sys.path.insert(0, 'scripts'); from pathlib import Path; import exemplo; exemplo.esquecer_conta(Path(sys.argv[1]), sys.argv[2]); print('esquecida')" /app <16 hex>
```

A resposta `esquecida` quer dizer que a entrada não está mais no arquivo; o comando pode ser repetido. No modo local vale o
que está dito do comando de cima: sem o `$DC exec vlado`, da pasta do programa e com a pasta de dados no lugar de `/app`.

### O exemplo na partida (`vlado.primeiro_uso`)

Isto é do exemplo de uma conta **que existe** (o da conta excluída é o caso acima). Quando "Remover o exemplo" falha no meio
do apagamento, ou a Mesa para entre os dois passos dele, o exemplo fica na lixeira, onde a dona não o abre nem o restaura, e
a Mesa não o remove, não o recria nem monta outro para essa conta. **Quem resolve é a partida da Mesa**: depois de retomar os
apagamentos interrompidos, ela acerta o exemplo pelo que está no disco e, quando acerta algum, escreve
`Partida: apuração de exemplo com a remoção interrompida acertada.`. No registro do contêiner isso aparece em sete linhas:
cinco na partida e duas na hora da remoção.

```bash
$DC logs vlado 2>&1 | grep -E "devolvido da lixeira na partida|apagado de vez sem registro na conta|segue na lixeira depois da partida|não acertados? na partida|Remoção do exemplo"
```

O que o log `vlado.primeiro_uso` diz na partida:

- `Exemplo exemplo_<32 hex> devolvido da lixeira na partida: a remoção dele não tinha terminado.` O exemplo voltou inteiro,
  como antes do clique, e "Remover o exemplo" funciona de novo. Nada a fazer. Se a remoção falhar outra vez, o motivo está
  na linha da remoção (abaixo).
- `Exemplo exemplo_<32 hex> apagado de vez sem registro na conta: registrado como removido na partida.` O apagamento tinha
  passado do ponto sem volta e a conta não tinha ficado sabendo (a Mesa parou antes de gravar). Agora a conta consta com o
  exemplo removido, e a tela não monta outro sozinha. Nada a fazer.
- `Exemplo exemplo_<32 hex> da conta <16 hex> segue na lixeira depois da partida (<motivo>): a remoção dele continua pendente.`
  A partida não devolveu o exemplo. A pessoa continua lendo que a remoção se resolve na próxima partida, e não consegue
  removê-lo nem recriá-lo. A linha vem em toda partida enquanto o exemplo estiver na lixeira, uma por exemplo.
  **Reiniciar de novo só adianta depois de tratar o `<motivo>`:**
  - `há apagamento dele por acertar, ou não deu para ver se há`: um apagamento do exemplo ficou no meio e a partida não o
    resolveu, ou a pasta dos apagamentos em curso não foi lida. Veja as linhas `Apagamento definitivo` desta partida e o
    roteiro "Na dúvida, a partida não apaga", em `BACKUP.md`. Se a linha for `retomada na partida não concluída`, espere
    `retomada concluída em segundo plano` e reinicie a Mesa.
  - `a marca do exemplo não está na pasta dele`, `a marca do exemplo está ilegível` ou `a marca do exemplo é de outra conta`:
    a marca é o arquivo `exemplo.json` que o servidor grava na pasta do exemplo (`casos/exemplo_<32 hex>/`) quando o monta.
    Ela sumiu, está danificada ou nomeia outra conta. Sem a marca desta conta, a partida não trata a pasta como exemplo
    dela: não devolve nem apaga por suposição. Traga o arquivo de volta do backup (`BACKUP.md`) e reinicie a Mesa. Sem
    backup, mande a linha a quem mantém o Vlado.
  - `a marca do exemplo não foi lida: <erro>`: o sistema recusou a leitura do arquivo. Resolva o que o `<erro>` aponta
    (abaixo) e reinicie a Mesa.
  - `a devolução falhou: <erro>`: o exemplo está inteiro e é da conta, mas a devolução não se completou. Com `TravaOcupada`
    no `<erro>`, outra operação segurava o cadastro na hora da partida: reinicie a Mesa. Com erro do sistema, resolva o
    que ele aponta e reinicie.
  - `o registro não o confirma como exemplo da conta`: a marca está boa, e o registro de contas (no modo local, o
    catálogo de apurações) deixou de dar o exemplo à conta durante a partida. Reinicie a Mesa uma vez; se a linha voltar,
    mande-a a quem mantém o Vlado.
- `Exemplo da conta <16 hex> não acertado na partida (<erro>); a próxima tenta de novo.` O acerto falhou para essa conta. As
  outras contas seguem, e a partida não para. O exemplo dela fica como estava: se estava na lixeira, continua lá. Resolva o
  que o `<erro>` aponta e reinicie a Mesa (`$DC restart vlado`).
- `Exemplos não acertados na partida: as contas não foram lidas (<erro>).` O registro de contas (`acesso/contas.sqlite`) não
  foi lido, e nenhum exemplo foi acertado nesta partida. Resolva o que o `<erro>` aponta e reinicie a Mesa.

E na hora da remoção ("Remover o exemplo" ou "Recriar"):

- `Remoção do exemplo exemplo_<32 hex> não terminou (<erro>): ele espera a próxima partida, que o devolve ou conclui.` O
  exemplo ficou na lixeira, e a pessoa leu que a remoção se resolve na próxima partida e que deve avisar quem opera o Vlado.
  Resolva o que o `<erro>` aponta e reinicie a Mesa: a partida escreve uma das duas primeiras linhas acima. Se ela escrever
  `Apagamento definitivo: retomada na partida não concluída`, o exemplo só é acertado na partida seguinte: espere
  `retomada concluída em segundo plano` e reinicie de novo. Se o exemplo continuar na lixeira, a partida escreve a
  terceira linha acima, `segue na lixeira depois da partida`, com o motivo e o que fazer em cada um.
- `Remoção do exemplo exemplo_<32 hex> confirmada e não concluída (<erro>): fica registrada como removida, e a próxima partida conclui o apagamento.`
  Para a pessoa o exemplo já foi removido, e não volta. A próxima partida conclui o apagamento: tira o que restou dele (a
  quarentena, a linha do catálogo e o item da lixeira) e grava a linha em `lixeira/apagamentos.jsonl`. Reinicie a Mesa
  quando puder.

O `<erro>` é o tipo do erro e o lugar do código em que ele apareceu (arquivo do programa e linha), como em
`KeyError em exemplo.py:210`. Quando foi o sistema que recusou, o tipo vem com o nome do erro do sistema:
`PermissionError (EACCES) em apagamento.py:1344`. O apagamento responde com uma frase própria (`ValueError`), e então a linha
traz também o que a causou: `ValueError em apagamento.py:1360, causada por PermissionError (EACCES) em apagamento.py:1344`.
**O caminho do arquivo recusado nunca vem, e nenhuma dessas sete linhas traz rastro do erro abaixo dela.** `EACCES` e
`EPERM`: permissão na pasta de dados, ou arquivo em uso por outro programa; `ENOSPC`: disco cheio; `EIO` e `EROFS`: disco com
defeito, ou volume montado só para leitura. Sem erro do sistema na linha (um `ValueError` sem causa, um `KeyError`, um
`TypeError`), reinicie a Mesa uma vez; se a linha voltar, mande-a a quem mantém o Vlado: o arquivo e a linha dizem de onde
ela vem.

No modo local (sem contas) a conta aparece como `local`, e a segunda linha não existe: ali não há registro de contas que diga
que a instalação teve um exemplo, e a remoção confirmada que a Mesa não chegou a gravar faz a tela montar outro (limite
declarado no contrato do primeiro uso).

## IP do cliente atrás do Caddy e de CDN ou WAF (SEG-05, CONF-03): `VLADO_PROXIES_CONFIAVEIS`

O limite de 20 tentativas por minuto, o teto de pedidos por endereço (CONF-03) e o registro de auditoria usam o **IP do cliente**. O par
TCP da Mesa é sempre o Caddy; o IP do cliente vem do `X-Forwarded-For` que o Caddy escreve. Sem dizer à Mesa quem são os proxies de
confiança, o Caddy seria o "cliente" de todos: **um limite e um teto só para o site inteiro**.

**O Compose já cuida disso, sem configurar nada.** A rede do Compose tem **sub-rede fixa** (`VLADO_REDE_SUBNET`) e a lista de proxies
confiáveis que a Mesa recebe **sempre começa por ela**: a rede só tem o Caddy, a Mesa e o serviço de backup, então confiar no
`X-Forwarded-For` de quem fala por ela é seguro. Não depende mais de `VLADO_CONFIAR_PROXY` (que saiu do Compose).

- **A sub-rede de cada ambiente** está no exemplo (`deploy/ambientes/*.env.example`): homologação `172.29.10.0/24`, demonstração
  `172.29.20.0/24`, editorial `172.29.30.0/24`, ambiente local `172.29.40.0/24` (o padrão do Compose, sem arquivo, é `172.29.99.0/24`).
  **Ambientes na mesma máquina precisam de sub-redes diferentes.** Se a sua colidir com outra rede do Docker ou com uma VPN (o Docker
  responde "Pool overlaps with other one on this address space"), troque `VLADO_REDE_SUBNET` no `.env` por outra faixa privada livre
  (`docker network ls` e `docker network inspect` mostram as usadas).
- **Atrás de CDN ou WAF**, todos os pedidos chegam com o IP da borda e dividem o limite. No `.env`, acrescente as faixas da CDN
  (elas são **somadas** à sub-rede, não a substituem):

  ```
  VLADO_PROXIES_CONFIAVEIS=203.0.113.0/24, 2001:db8::/32      # só as faixas da CDN; a rede do Compose já vai junto
  ```

- A lista aceita IPs e redes (IPv4 e IPv6), separados por vírgula, espaço ou ponto e vírgula. Lista inválida **impede a Mesa de
  subir**, com a mensagem dizendo qual item. Uma rede que cobre quase toda a internet (`0.0.0.0/0`, `::/0`, IPv4 menor que /8,
  IPv6 menor que /16) também **impede a partida**: confiar nela deixaria qualquer cliente escolher o próprio IP e escapar do
  limite e da auditoria. Só `VLADO_PROXIES_CONFIAVEIS_AMPLAS=1` a confirma, por decisão consciente.
- Com a lista, o `X-Forwarded-For` só vale se o par TCP estiver nela, e o cliente é o **primeiro salto que não está na lista, lendo
  da direita para a esquerda**: o que o cliente escreve à esquerda não é levado em conta, então ele não consegue forjar o IP. Um salto
  ilegível interrompe a leitura e vale o par TCP. As faixas da CDN estão no site do fornecedor e mudam: revise a lista a cada trimestre.
- **O Caddy também precisa confiar na CDN**, senão ele descarta o `X-Forwarded-For` dela e escreve só o IP da borda. No
  `deploy/Caddyfile`, nas opções globais, acrescente com as mesmas faixas da CDN:

  ```
  {
  	servers {
  		trusted_proxies static 203.0.113.0/24
  	}
  }
  ```

  Depois confira com um pedido de teste e `$DC exec vlado grep login_ok /app/registro/auditoria-*.jsonl | tail -1`: o `ip` tem
  de ser o seu, não o da borda nem o do Caddy.
- **Como conferir que cada cliente é contado separado:** com o ambiente no ar, faça um pedido de login errado de dois computadores e
  veja no registro (`login_falha`) dois `ip` diferentes, nenhum igual ao do Caddy (`docker network inspect <projeto>_default`).
  Se todos os `ip` forem o do Caddy, a lista não está chegando: `$DC exec vlado printenv VLADO_PROXIES_CONFIAVEIS` deve começar pela
  sub-rede. (No Docker Desktop, em teste na própria máquina, todos os clientes locais aparecem com o endereço de entrada da rede do
  Docker: é do Docker, não da Mesa.)

## Cabeçalhos e conexões (SEG-06)

- **Cabeçalho `Server`:** nenhuma resposta o leva. A Mesa não o envia (nem nas páginas de erro do próprio servidor HTTP, que antes
  diziam `BaseHTTP/0.6 Python/3.x`) e o Caddy o remove (`header -Server`, no site e no `handle_errors`, que cobre o 502 gerado por
  ele quando a Mesa está fora do ar). Não repassamos versão de nada.
- **HSTS:** `Strict-Transport-Security: max-age=31536000; includeSubDomains` na Mesa (modo piloto) e no `deploy/Caddyfile`
  público (o Caddy manda o mesmo valor; ele substitui, não duplica). **`preload` não entra, por ora**: ele põe o domínio nas listas
  dos navegadores, que levam meses para tirá-lo, e só vale para um domínio definitivo cujos subdomínios todos falem HTTPS.
  Reavalie quando o domínio final do dono estiver estável há alguns meses. **Cuidado com `includeSubDomains`:** durante um ano, todo
  subdomínio do domínio da Mesa passa a exigir HTTPS nos navegadores que já a visitaram; não publique um subdomínio só em HTTP.
  O `Caddyfile.interno` (CA local) não fixa HSTS em nome de teste.
- **Conexão do Caddy para a Mesa:** a Mesa fecha a conexão mantida ociosa aos 10 s (CONF-03). Se o Caddy a reutilizasse no
  instante em que ela fecha, o pedido sairia como 502. Os dois Caddyfiles usam `transport http { keepalive 5s }`: o Caddy descarta a
  conexão ociosa aos 5 s, antes da Mesa. (`keepalive off` desliga a reutilização por completo, se um dia 5 s não bastar.) Ensaiado
  com um upstream que fecha aos 10 s: 1 conexão mantida aos 2 s e nenhuma aos 8 s.
- **Detalhe das falhas de conversa:** o texto cru de uma exceção (caminho do servidor, nome de arquivo, corpo do provedor) não chega
  a um convidado, nem pelos eventos nem pela situação da conversa. O convidado lê o texto em português do código de erro conhecido
  ou um **texto fixo** ("A execução falhou por um erro interno..."), mais uma referência curta, `(ref. 1a2b3c4d)`. Quem não é
  convidado lê nos eventos o tipo do erro, o nome do errno (`PermissionError (EACCES)`) e o texto sem caminho absoluto
  (`<caminho>` no lugar), com a mesma referência. O **caminho do servidor não chega a papel nenhum** (desde 04/12/2026): o texto
  inteiro fica só no log (`vlado.conversas`, `docker compose logs vlado | grep "ref 1a2b3c4d"`); peça a referência a quem viu a
  falha. Conversas gravadas antes desta versão não são reescritas.
- **Falha de uma rota:** a tela recebe uma frase fixa com referência (`falha_interna`). A linha do log (`Rota <operação>: falha
  interna ...`) traz o tipo, o nome do errno, o `strerror` (texto do sistema ou explicação do projeto, sem o caminho) e o ponto do
  código que levantou (`arquivo.py:linha`, mais o da biblioteca quando foi ela), com a mesma referência.
- **Resultado da extração:** o resultado de cada arquivo, guardado no bloco do documento e devolvido por `/api/inventario`, não
  leva caminho do servidor: o original e a cópia aparecem pelo caminho relativo ao lote, e o erro de sistema pelo tipo e errno.
  O estado do exemplo do primeiro uso (`motivo`) segue a mesma regra.
- **Recusa do apagamento definitivo com referência:** quando o sistema recusa uma leitura ou uma gravação antes de o apagamento
  mover qualquer coisa (permissão negada, disco cheio, erro de E/S), a tela mostra um **texto fixo**, "Nada foi apagado: o servidor
  não conseguiu ler ou gravar um arquivo antes de começar, e o item continua na lixeira como estava...", com uma referência,
  `(ref. 1a2b3c4d)`, e nunca o erro cru do sistema nem um caminho do servidor. Vale desde a janela de apagar: a consulta do que
  seria apagado e a conferência do nome digitado, que vêm antes do apagamento, respondem com o mesmo texto. O servidor grava no
  log (`vlado.apagamento`, `docker compose logs vlado | grep "ref 1a2b3c4d"`) a mesma referência, o id do item da lixeira, a
  etapa em que falhou (ao consultar o alcance, ao ler a lixeira, ao pegar a trava de cadastro, ao conferir o item ou ao gravar o
  manifesto), o tipo do erro e o nome do número (`EACCES`, `ENOSPC`, `EIO`); o caminho que o erro traz não é gravado, porque
  leva o id da apuração. Nada foi movido nem apagado: o item segue na lixeira, sem pendência, e a pessoa tenta de novo depois
  de a causa ser resolvida.
- **Recusa por não conseguir conferir o apagamento pela metade:** antes de apagar definitivamente um item da lixeira, e antes
  de restaurá-lo, a Mesa confere se algum apagamento ficou pela metade: lê os manifestos em `lixeira/.apagando/`, a pasta
  `.apagando/` de `casos/`, de `conversas/` e de `execucoes/`, o registro da lixeira e o registro de apagamentos. Quando o
  sistema não deixa ler um deles, o pedido é recusado com "Falha ao ler arquivos do servidor: não deu para conferir se há um
  apagamento pela metade. Nada foi feito. Tente de novo; se continuar, avise quem opera o Vlado.", e o log (`vlado.apagamento`,
  `docker compose logs vlado | grep "não deu para conferir"`) guarda uma linha por pedido recusado:
  `Apagamento ou restauração recusados: não deu para conferir se há um apagamento pela metade (PermissionError (EACCES)). Nada foi feito.`
  Entre parênteses vêm só o tipo do erro e o nome do número; a linha não traz caminho nem id. **Nada foi apagado, movido nem
  restaurado**: o item segue na lixeira como estava. **O que conferir:** com `EACCES` ou `EPERM`, a permissão e o dono dessas
  pastas e desses arquivos para o usuário que roda a Mesa (por exemplo, depois de uma cópia ou de um backup restaurado com
  outro dono);
  com `EIO`, `ENOSPC`, `ESTALE` ou outro número, o disco e o volume montado; um tipo sem número (`ValueError`, `KeyError`,
  `TypeError`) diz que um desses arquivos abriu e o conteúdo não é o esperado. Resolvida a causa, a pessoa pede de novo, sem
  reiniciar a Mesa. Enquanto durar, a lista da lixeira mostra o item como pendente e não escreve esta linha; ela é de cada
  pedido recusado, uma por pedido (a remoção do exemplo, que apaga e depois devolve, escreve uma só).
- **Apagamento definitivo à espera da leitura:** com um envio da apuração ainda na fila de extração, o apagamento definitivo
  dela e a consulta do que seria apagado são recusados com "Nada foi apagado: há arquivos enviados a esta apuração que ainda
  estão sendo lidos...", e o log (`vlado.apagamento`) guarda `Apagamento definitivo <item> recusado: o lote <lote> da apuração
  <caso> ainda está na fila de extração (<estado>)`, sem nome de arquivo. Passa sozinho: a leitura termina, o lote é recusado
  (a apuração está na lixeira) e o apagamento pedido de novo o leva junto. Se continuar, o lote ficou parado no meio da leitura
  (veja `casos/.fila/<lote>/estado.json`): reinicie a Mesa, que retoma a fila ao partir. A linha `o lote <lote> da fila de
  extração não tem plano que se leia` diz que o apagamento deixou esse lote onde estava, por não saber de qual apuração é; a
  própria fila remove os lotes que não lê quando volta a trabalhar.
- **Registro bruto das consultas ao índice:** cada busca, leitura de contexto e cobertura grava um JSON em
  `execucoes/<caso>/<rodada>/saidas/consultas_sqlite/` (é o registro editorial das consultas, que o AGENTS.md manda preservar).
  Ele **continua guardando o texto da busca e as passagens devolvidas**: mora dentro da pasta da rodada, com o mesmo acesso, o mesmo
  backup e o mesmo ciclo de vida do caso (sai quando o caso é apagado), e nunca vai para um registro global (o registro de auditoria
  da Mesa não vê a busca). Apagar ou amostrar os mais antigos quebraria a garantia de que cada resultado tem seu registro bruto; por
  isso o desenho é um **teto por rodada**: `VLADO_CONSULTAS_MAX_ARQUIVOS` (2000) ou `VLADO_CONSULTAS_MAX_MB` (256). Passado o teto, a
  consulta é recusada com a mensagem "Teto do registro de consultas desta rodada atingido... Abra uma nova rodada", nada é apagado e
  o registro já feito fica preservado. Uma rodada normal não chega perto.
- **Consulta que termina depois da conversa:** cada consulta ao acervo roda numa thread própria e pode terminar, ou receber a
  vez, depois que a conversa foi apagada de vez ou saiu da memória da Mesa por ociosidade. O resultado é descartado: nada dele
  vai ao modelo e nada é gravado no lugar do que foi apagado. O log (`vlado.conversas`) guarda `Chamada de ferramenta tardia
  descartada: a conversa <id> não está mais no gerenciador`, só com o id da conversa e, se a chamada tinha falhado, o tipo
  do erro, sem o texto. O mesmo vale quando a pessoa manda outra pergunta na mesma conversa com uma consulta da pergunta
  anterior ainda em curso, ou à espera da vez: nada dela entra na rodada nova (nem ação contada, nem número de saída, nem
  evento ou aviso), e a linha é `Chamada de ferramenta tardia descartada: a conversa <id> já está em outra rodada (a
  chamada era da rodada <rodada>)`. O registro bruto de uma consulta que chegou a rodar fica na rodada dela. Nenhuma das
  duas linhas pede ação.
- **Ponto de fecho que o disco recusa:** a Mesa não força ao disco cada arquivo que uma análise grava: de tempos em tempos
  (pergunta congelada, etapa aceita, fim da execução) um ponto de fecho leva ao disco o que a rodada gravou e refaz as
  cópias duráveis da conversa. Se o sistema recusa essa gravação (disco cheio ou erro de entrada e saída, por exemplo), a
  análise segue, sem aviso na tela, e o log (`vlado.conversas`) guarda `falha da conversa (ref <ref>): Ponto de fecho da
  conversa não gravado: <erro>`, com o texto inteiro do erro. A consulta ao acervo que termina sem execução em curso na
  rodada dela (depois do fim da execução, por exemplo) faz ela mesma o ponto de fecho do que gravou; se ele falha, a
  linha é `Ponto de fecho da chamada de ferramenta tardia não gravado na conversa <id> (<erro>)`, com o tipo do erro e o
  nome do errno (`OSError (ENOSPC)`) ou, num erro que não é do sistema, o tipo e o texto sem caminho absoluto. Nenhuma
  das duas quer dizer que algo se perdeu: os arquivos da análise foram gravados, e o que não se fez foi forçá-los ao
  disco ou refazer as cópias duráveis; uma queda de energia logo em seguida é que pode trazer de volta o estado do ponto
  de fecho anterior. As duas linhas saem em `docker compose logs vlado | grep "Ponto de fecho"`. O que fazer: ver o
  disco do servidor (`INCIDENTE.md` > Disco cheio); se a linha se repetir com espaço livre, é o disco ou o volume que
  pede atenção.
- **Retomada com o índice ilegível:** quando a Mesa retoma uma conversa (outra partida, ou a conversa que saiu da memória),
  ela refaz as passagens que o modelo já pode ler, inclusive as vizinhas das leituras. Se o índice da rodada não se lê
  (banco ou manifesto do índice apagado, estragado ou trocado), o log (`vlado.conversas`) guarda `Retomada sem as passagens
  vizinhas das leituras: índice ilegível.`, sem caminho nem conteúdo. A retomada não segue com o que a busca deu: logo
  depois ela falha no mesmo índice, como antes desta linha existir, e a conversa fica parada. A linha só diz o porquê. O
  que fazer: o índice da rodada é derivado e se preserva como prova; não apague nem refaça por cima. Veja o disco e o
  volume de dados (`INCIDENTE.md` > Disco cheio) e, se a rodada estiver inteira em `execucoes/`, peça ao jornalista uma
  pergunta nova na mesma apuração, que cria rodada e índice novos.
- **Consulta que não termina:** quando uma consulta ao acervo passa de 10 minutos em curso, o log (`vlado.conversas`) guarda
  `Ferramenta em curso na conversa <id> (apuração <caso>) há <n> s`, e repete a linha a cada 10 minutos enquanto ela durar
  (a conferência é de minuto em minuto), sem o texto da consulta. A linha não espera ninguém tentar apagar nada: no serviço
  hospedado, sem ela, a consulta presa só apareceria na recusa de um apagamento, porque lá a lista das consultas em curso
  não é mostrada a ninguém (fora dele, o dono a vê em "Detalhes técnicos"). A essa altura o provedor já deixou de esperar
  a resposta; o que resta é a thread da consulta, presa numa leitura sem prazo ou à espera de uma trava. Enquanto durar, o
  apagamento definitivo dessa apuração é recusado ("...a última consulta dela aos documentos ainda está terminando...").
  Se a linha se repetir, o provável é que a consulta não termine sozinha: reiniciar a Mesa a encerra (e interrompe as
  análises em andamento, como qualquer reinício).
- **Análise interrompida pelo reinício:** um reinício da Mesa (queda do processo, `$DC restart vlado`, a política de
  reinício do Compose) para as perguntas em andamento onde estavam, e nada se perde. A conversa aparece como
  "Interrompida" ("O backend foi reiniciado durante a execução..."), e "Tentar novamente" retoma a mesma rodada da
  primeira etapa que não chegou a ser aceita. Essa etapa recomeça do primeiro passo: as chamadas dela feitas antes da
  queda se repetem e se pagam de novo. Por isso só as duas primeiras novas tentativas depois de reinício, em cada
  rodada, não gastam a pergunta do dia do convidado; da terceira em diante, cada uma conta como pergunta. A tentativa
  interrompida fica registrada na rodada (`saidas/codex_execucao_tentativa_NN.json`, com a causa `reinicio`), como a
  cancelada. **A fonte da verdade é a conversa** (`conversas/<id>/conversa.json`). O estado do fluxo da rodada
  (`execucoes/<caso>/<rodada>/saidas/codex_fluxo_estado.json`) continua dizendo `"estado": "executando"` até alguém abrir
  a conversa; a lista não a abre, mas já a mostra interrompida. Aberta, o estado passa a `"interrompido"`, com
  `"causa": "reinicio"`. Não edite esse arquivo nem a cópia `.fecho.json` ao lado dele: a retomada o reescreve, e a cópia
  de fecho é o que a Mesa lê depois de uma queda de energia. Depois de um reinício não há nada a limpar.
- **Chamada no ar na hora da queda (limitação conhecida):** a Mesa só registra o uso de uma chamada à IA quando a
  resposta chega. Se o processo morre com uma chamada em curso, essa chamada não entra no gasto do mês, no da conta, no da
  conversa nem num `api_uso_*.json`, e o provedor pode cobrá-la mesmo assim (o painel dele a vê). É no máximo uma
  chamada por pergunta em andamento na hora da queda, porque as chamadas de uma pergunta vão uma de cada vez. Ao comparar
  o gasto da Mesa com o painel do provedor, uma diferença pequena depois de um reinício vem daí. Ideia para depois do
  lançamento: reservar o custo estimado antes da chamada e acertá-lo quando o uso chegar.

## Teto de gasto no painel do provedor (o terceiro nível)

O gasto com a IA tem três tetos. Os dois primeiros ficam na própria Mesa, em reais: o da conta de cada pessoa e o da
redação (`scripts/custo.py`). A Mesa recusa a pergunta antes de começar e para no meio quando o teto é atingido. O
terceiro fica **fora da Mesa**: é o limite mensal no painel do provedor da IA. É o último freio. Ele vale mesmo se a
Mesa errar a conta, se a chave vazar ou se outro programa usar a mesma chave. Este roteiro põe o terceiro. **O valor é
decisão do dono (P17, D2) e não está aqui.** A trava em reais da Mesa é a P104, também do dono.

Os painéis mudam de lugar. Os nomes abaixo, em inglês como na tela, são os da documentação oficial lida em 12/12/2026,
na página citada em cada passo. Se um caminho não abrir, procure pelo nome da tela no menu de cobrança.

### 1. [Dono] Anthropic (Claude Console)

1. Entre em `platform.claude.com` com a conta que administra a organização.
2. Abra **Spend limits** (`platform.claude.com/spending/spend-limits`). Ao lado de **Monthly spend limit**, da
   organização, use **Set limit** (ou **Adjust limit**). O limite não pode passar do teto do nível (tier) da conta.
   Página: `platform.claude.com/docs/en/api/rate-limits`, "Setting your own spend limit".
3. Recomendado: a chave da Mesa sai de um **workspace** só dela, um por ambiente (produção e homologação). Na mesma
   tela, em **Workspace limits**, escolha esse workspace e use **Set limit** (ou **Adjust limit**) ao lado de **Monthly
   spend limit**. O limite do workspace serve para mantê-lo abaixo do da organização e não o aumenta. O limite da
   organização vale sempre, mesmo que os dos workspaces somem mais. Página: `platform.claude.com/docs/en/manage-claude/
   workspaces`, "Setting workspace limits" (e a de rate limits, "Setting lower limits for workspaces").
4. Na mesma seção dos limites do workspace, em **Email notifications**, use **Add notification**: um aviso por e-mail
   quando o gasto chega ao valor escolhido, para quem atende os alertas. Só existe quando a Anthropic cobra a
   organização diretamente. Página: a dos workspaces, acima.

Atingido o limite, a API recusa com **400** `invalid_request_error`, com a mensagem começando por "You have reached your
specified API usage limits" (o da organização) ou "You have reached your specified workspace API usage limits" (o do
workspace). O teto do tier, que a Anthropic põe e o cliente não escolhe, recusa com **429** `enforced_spend_limit_reached`.

### 2. [Dono] OpenAI (platform)

1. Entre em `platform.openai.com` com uma conta **Owner** da organização.
2. Abra os limites da organização (`platform.openai.com/settings/organization/limits`). Em **Spend**, use **Edit spend
   limit**, ponha o **Monthly spend limit**, **ligue Enforce a hard limit** e salve (**Save**). Sem o hard limit, o
   limite não para as chamadas. Página: `developers.openai.com/api/docs/guides/spend-limits`.
3. Recomendado: um **projeto** só para a Mesa, um por ambiente. Nas configurações do projeto, em **Limits** e depois
   **Spend**, use **Edit spend limit**, ponha o **Monthly spend limit**, ligue **Enforce a hard limit** e salve. A chave
   da Mesa tem de ser desse projeto. A chave também aceita um limite próprio: em **API keys**, edite a chave e, em
   **Monthly spend limit**, use **Set hard limit**. Página: a dos spend limits, acima.
4. Ponha os avisos para quem atende os alertas: no projeto, o valor de **Alert when spend reaches**. O limite do projeto
   já cria um aviso em 100% dele; **Add Alert** acrescenta outros. O aviso sozinho não para nada. Página:
   `help.openai.com/en/articles/9186755-managing-projects-in-the-api-platform`, "Set spend limits and alerts".

Atingido o limite, a API recusa com **429**, e o `error.code` diz qual (página: `developers.openai.com/api/docs/guides/
error-codes`):
- `organization_spend_limit_exceeded`;
- `project_spend_limit_exceeded`;
- `api_key_spend_limit_exceeded`;
- `credit_balance_exhausted`, o crédito pré-pago acabado.

### 3. O que a Mesa faz quando o painel recusa

- Para a pergunta com a causa de cobrança (`cobranca_api`, situação "sem cota") e a mensagem "O limite de gasto definido
  no painel do provedor da IA foi atingido. Tentar de novo não resolve até quem administra a conta do provedor aumentar
  o limite no painel ou o mês virar". Com o crédito pré-pago acabado, a mensagem é a de conta sem crédito.
- **A Mesa não tenta de novo.** Na OpenAI, o próprio SDK refaz um 429 duas vezes em cerca de 1,5 s antes de a Mesa vê-lo,
  limite aceito na CONF-04. Pedido recusado não custa.
- O que já foi concluído fica, e o gasto das chamadas feitas está contado. Depois que o limite subir ou o mês virar, a
  pergunta é retomada da etapa em que parou.
- Os códigos e textos que a Mesa reconhece estão em `scripts/inferencia_api.py` (`CODIGOS_LIMITE_PAINEL`,
  `LIMITE_PAINEL`, `CODIGOS_COBRANCA`) e são testados sem rede em `testes/test_falhas_provedor.py`. Se o provedor mudar
  o código ou o texto, a Mesa mostra uma falha genérica. Atualize ali, conferindo a documentação oficial.

### 4. Conferir (no teste do alerta, a cada trimestre)

- No painel de cada provedor: o limite existe e é **de bloqueio**, e o aviso chega a quem atende.
- A chave da Mesa de cada ambiente pertence ao workspace ou projeto que tem o limite.
- Nunca teste estourando o limite com gasto real. A reação da Mesa já está coberta pelo teste acima.

## Disco do índice de cada pergunta (limite declarado)

Cada pergunta cria uma rodada com o próprio índice SQLite (`execucoes/<caso>/<rodada>/indice/`), refeito das cópias de trabalho do caso. Uma planilha grande pesa em cada rodada: medido em 18/12, cerca de 184 MB de `.sqlite` por milhão de células preenchidas de CSV, a cada pergunta. Por isso o teto de células do CSV ficou em 1 milhão, o mesmo do XLSX. Acompanhar o espaço em disco do volume de dados junto com o do backup. Reaproveitar o índice entre rodadas do mesmo corpus é item pós-lançamento: muda a regra de rodadas congeladas e pede decisão à parte.

## Pendências que dependem de pessoa

| | Quem |
|---|---|
| Criar conta e os dois checks no healthchecks.io, com dois canais de alerta | Dono |
| Criar o monitor de fora (UptimeRobot ou equivalente) e ligar os alertas | Dono |
| Colocar `VLADO_VIGIA_PING_URL` e `VLADO_BACKUP_PING_URL` no servidor | Dono digita, operador conduz |
| Fazer e registrar o teste do alerta (tabela acima) | Operador, com o dono |
| Decidir quem atende o alerta fora do horário comercial | Dono |
| Pôr o limite mensal de gasto, de bloqueio e com aviso, no painel da Anthropic e da OpenAI (seção "Teto de gasto no painel do provedor"; o valor é a P17/D2) | Dono |
| Informar a retenção de 30 dias do registro de auditoria (IP de pessoas) na política de privacidade | Dono |
| Atrás de CDN ou WAF: preencher `VLADO_PROXIES_CONFIAVEIS` e o `trusted_proxies` do Caddy com as faixas dela | Operador, com o dono |
