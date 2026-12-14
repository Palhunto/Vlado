# Contrato da rota `achados-fidelidade` (Onda 4, entrega 0c, itens 1 e 3) e de `achados-fidelidade-medir`

Para a tela que mostrará a fidelidade ao corpus de uma revisão (a Lume desenha depois). O código está em
`scripts/fidelidade.py`; os testes, em `testes/test_fidelidade.py`, numa rodada sintética da Mesa, sem modelo.

## O que mede, e o que não mede

O artigo de base (Hagar, Diakopoulos e Gilbert, "On-Premise AI for the Newsroom", arXiv:2509.25494) mede quatro
números de fidelidade ao corpus. Esta rota calcula por programa os dois que não exigem julgamento e acrescenta os
erros da síntese que se veem sem modelo:

| Métrica do artigo | Aqui | Campo |
|---|---|---|
| Taxa de citação inválida | medida | `medida.citacoes` |
| Aderência ao plano | medida | `medida.plano` |
| Erros que nascem na síntese (5.3) | medidos no que é mecânico | `medida.sintese` |
| Documentos auxiliares deixados de lado (5.4.1) | cobertura do corpus | `medida.cobertura_corpus` |
| Taxa de suporte | **não medida**: exige julgar cada afirmação | `medida.nao_medido_sem_pessoa.taxa_de_suporte` |
| Índice de severidade de alucinação (HSI) | **não medido**: exige classificar cada alucinação | `medida.nao_medido_sem_pessoa.indice_de_severidade_de_alucinacao` |

A tela mostra os dois últimos como "não medido sem pessoa" e nunca como número. A revisão da própria IA (r2) não
é independente e não entra em nenhuma conta.

## Pedido

`POST /api/achados-fidelidade`, com os mesmos cabeçalhos de sessão das outras rotas `achados-*`.

```json
{"caso": "<id do caso>", "rodada": "R001", "revisao": "r3_sintese"}
```

- `revisao` é obrigatória e explícita: a rota não escolhe a revisão. As revisões da rodada vêm do catálogo
  (`achados-catalogo`). Para o painel da rodada, use a revisão mais nova da cadeia; uma revisão sem síntese (como
  `r1_busca`) é medida também, com `sintese.estado = "sem_sintese"`.
- Permissão L (leitura), tabela 5.9 do `CONTRATO_CONTAS.md`: dono, editor, repórter e leitor; o convidado não.
- O servidor confere caso e rodada (formato e lixeira) antes de chamar a rota, como nas outras `achados-*`.

## Resposta

A rota é leitura: devolve a medida **gravada** da revisão e nunca mede nem grava no pedido. Corre sob a trava
compartilhada da Mesa, como as outras leituras puras (`interface_pesquisa.LEITURAS_PURAS`). Revisão de segurança da
Tranca, A2: medir a cada chamada, sob a trava exclusiva da Mesa e sem prazo, deixava um leitor segurar a Mesa de
todas as redações numa rodada grande.

```json
{"estado": "medido",
 "arquivo": "saidas/fidelidade/fidelidade_<20 hex>.json",
 "gravado_agora": false,
 "medida_sha256": "<64 hex>",
 "medido_em_utc": "2026-12-03T22:00:00+00:00",
 "medida": {"...": "abaixo"}}
```

- A medida devolvida é a gravada para o hash atual da revisão (o sha256 do `registros.json` dela, que a medida
  guarda em `entrada.registros_sha256`) e para a implementação atual (`medida.implementacao`). Havendo mais de uma
  (uma medida refeita que deu diferente), vem a mais recente. Só vale o arquivo cujo nome e `medida_sha256` são o
  hash da medida que ele guarda.
- `arquivo`: o arquivo derivado da rodada que guarda esta medida (caminho relativo à pasta da rodada). O nome sai
  do hash da medida; nenhum arquivo é reescrito.
- `gravado_agora` vem sempre `false` da rota (o campo fica por compatibilidade): quem grava é a medida em segundo
  plano.
- Na Mesa, a medida da revisão publicada roda sozinha logo depois do fim da conversa (ver "Ligada à publicação"): o
  pedido da tela costuma achar essa medida.

Sem medida gravada para devolver, a resposta vem sem medida (`arquivo`, `medida_sha256`, `medido_em_utc` e `medida`
em `null`, `gravado_agora: false`), com `estado` e `aviso`:

- `medindo`: a medida desta revisão está sendo feita, a ligada à publicação ("A medida desta rodada está sendo feita
  agora, logo depois da publicação.") ou uma pedida em segundo plano ("A medida desta revisão está sendo feita agora,
  em segundo plano."). Vem com `tentar_de_novo_em_s` (2): a tela mostra "ainda medindo" e pede de novo depois disso.
  Sem medida gravada e sem medida em curso, a própria rota pede a medida em segundo plano e responde `medindo`. É a
  mesma medida da publicação, com o mesmo prazo (30 s), fora de qualquer trava da Mesa e uma por vez no processo do
  servidor. Costuma durar menos de 1 s; numa rodada de 200 documentos, uns 8 s; com outras na fila, mais.

  ```json
  {"estado": "medindo", "arquivo": null, "gravado_agora": false, "medida_sha256": null,
   "medido_em_utc": null, "medida": null, "tentar_de_novo_em_s": 2,
   "aviso": "A medida desta revisão está sendo feita agora, em segundo plano."}
  ```

- `sem_medida`: a medida pedida em segundo plano não ficou gravada. Ela não se repete sozinha até o servidor
  reiniciar; quem pode escrever pede de novo (`achados-fidelidade-medir`, abaixo). `motivo`: `tempo_esgotado`
  (passou do prazo), `falhou` (um erro, por exemplo `registros.json` ou o briefing da revisão divergentes do
  manifesto), `preservada` (já existe um arquivo com o nome desta medida e outro conteúdo; ele fica como está) ou
  `nao_encontrada` (a medida foi feita, mas o arquivo dela não está mais na rodada). `ref`: a referência da linha
  do log do servidor, nos três primeiros motivos; o `aviso` a cita em `falhou`. O `aviso` termina com "A resposta
  publicada não muda; quem pode editar a apuração pode pedir a medida de novo."

  ```json
  {"estado": "sem_medida", "arquivo": null, "gravado_agora": false, "medida_sha256": null,
   "medido_em_utc": null, "medida": null, "motivo": "falhou", "ref": "1a2b3c4d",
   "aviso": "A medida desta revisão falhou e não foi gravada (ref. 1a2b3c4d). A resposta publicada não muda; quem pode editar a apuração pode pedir a medida de novo."}
  ```

- Com medida gravada, se a última medida pedida de novo para a revisão não ficou gravada, a gravada antes volta com
  `aviso`: "A última medida pedida para esta revisão não foi gravada; esta é a medida gravada antes."
- No pedido, a rota não grava registro de consulta e não muda nenhum arquivo da rodada (há teste disso).
- Chame ao abrir o painel e, enquanto vier `medindo`, de novo depois de `tentar_de_novo_em_s`; fora isso, sem
  repetir em intervalo.

Erros (HTTP 400, com a mensagem): revisão ausente, inválida ou inexistente; caso ou rodada inexistente ou na
lixeira. Nesses casos nada é medido nem gravado. Antes do A2, `registros.json` ou o briefing divergentes do
manifesto também davam 400; agora a rota só lê, e quem os encontra é a medida em segundo plano (`sem_medida`,
`falhou`).

## "Medir de novo": `achados-fidelidade-medir`

`POST /api/achados-fidelidade-medir`, com o mesmo corpo de `achados-fidelidade` (`caso`, `rodada`, `revisao`).

- Permissão E (escrita), tabela 5.9 do `CONTRATO_CONTAS.md`: dono, editor e repórter. Leitor e convidado não: o
  servidor recusa antes de chegar aqui (`capacidades` da sessão diz se o botão aparece).
- Pede a medida da revisão de novo, em segundo plano, mesmo havendo medida gravada; não mede no pedido. Uma vez a
  cada 60 s por revisão (`fidelidade.INTERVALO_MEDIR_DE_NOVO_S`), contados do último pedido, de qualquer conta.
- Resposta: `medindo`, como acima, também quando a medida desta revisão já está em curso. Dentro do intervalo:

  ```json
  {"estado": "aguarde", "arquivo": null, "gravado_agora": false, "medida_sha256": null,
   "medido_em_utc": null, "medida": null, "tentar_de_novo_em_s": 41,
   "aviso": "A medida desta revisão foi pedida de novo há pouco; peça outra vez em 41 s."}
  ```

- Depois, a tela pede `achados-fidelidade` como sempre. Uma medida refeita igual à gravada não gera arquivo novo;
  diferente (por exemplo, o índice que voltou a abrir), gera, e a rota passa a devolver essa.

## `medida`

Convenção: `null` quer dizer "sem medida" (faltou o registro de que a conta depende) e nunca zero. Taxas vão de 0
a 1, com quatro casas, e vêm sempre com as contagens; mostre `invalidas/total` ao lado da porcentagem. Listas de
itens vêm cortadas em 200; as contagens são sempre inteiras.

- `aviso`: o texto que a tela mostra junto da medida (medida por programa; não julga sentido nem qualidade).
- `implementacao`: a versão da medida. `fidelidade-1.3.0` traz tudo o que está aqui; a `1.2.0` (arquivos gravados
  antes) traz o texto cru da exceção em `detalhe` e em `entrada.indice.erro`, sem `ref`; a `1.1.0` não tem
  `localizador` e `achados` nas evidências nem `documento_id` e `pagina_pdf` nas fontes; a `1.0.0` não tem
  `cobertura_corpus`. Uma versão nova vira outro arquivo, e a rota sempre devolve a medida da versão atual.
- `entrada`: a identidade do que foi medido: `registros_sha256` da revisão, `snapshot_sha256` da rodada, o índice
  (`geracao`, `indice_id`, `banco_sha256`; quando o índice não abre, `geracao`, `erro` e `ref`, ver "Erros dentro
  da medida"), os registros de ferramenta
  (`registros`, `ilegiveis`, `sha256`), de onde veio a ligação entre evidência e `[fonte:...]`
  (`referencias_por_evidencia`: `estado_do_fluxo`, `leituras_registradas` ou `null`) e os artefatos do `plano` e do
  `briefing` (`arquivo`, `sha256`).

### Erros dentro da medida (revisão de segurança da Tranca, A4)

O texto cru de uma exceção (caminho do servidor, nome de arquivo, erro do SQLite) não vai na medida. Vão um texto
fixo e uma referência curta de 8 caracteres hexadecimais, e o detalhe fica no log do servidor
(`vlado.fidelidade`), com a mesma referência, para quem administra a instalação:

- evidência recusada: `detalhe` = "A conferência técnica recusou esta evidência; o detalhe está no registro do
  servidor (ref. 1a2b3c4d)." e `ref` = "1a2b3c4d". O que a tela explica é o `motivo`; o `detalhe` serve para pedir
  ajuda;
- índice que não abre: `entrada.indice.erro` = "O índice desta rodada não abriu para a conferência; o detalhe está no
  registro do servidor (ref. 1a2b3c4d)." e `entrada.indice.ref`.

A referência sai do próprio erro: o mesmo erro tem a mesma referência, e a mesma rodada, a mesma medida (e o mesmo
arquivo). O log tem uma linha por erro distinto, com as evidências que o tiveram.

### `citacoes` (taxa de citação inválida)

`total`, `invalidas`, `taxa_invalida`: a soma das três conferências abaixo (a de fontes só entra quando medida).

- `evidencias`: cada evidência dos achados da revisão, conferida contra o índice congelado pela mesma regra da
  publicação: o localizador existe e o trecho está nas linhas citadas da passagem indexada.
  `total`, `conferidas`, `validas`, `invalidas`, `taxa_invalida`, `visuais` (válidas pela página e região, sem
  trecho: conferir no original), `nao_conferidas` (indexadas sem índice disponível; fora da taxa) e `itens`, um
  por evidência inválida:
  - `evidencia_id`, `documento_id`, `motivo`, `detalhe` e `ref` (ver "Erros dentro da medida");
  - `achados`: os A-ID ligados à evidência pelos vínculos da revisão, em ordem; sempre presente, pode vir `[]`;
  - `localizador`: o objeto gravado na evidência, com as chaves que ele tiver entre `tipo`, `pagina_pdf`,
    `linha_inicio`, `linha_fim` e `descricao`, e os valores como gravados (`null` inclusive; `descricao` cortada em
    500 caracteres). Evidência sem localizador gravado: a chave não vem (a tela diz "localizador não informado").
    É o localizador que a evidência declara, não o conferido: num motivo como `localizador_fora_da_passagem` é ele
    que está errado.

  Motivos:
  - `fonte_divergente`: o original ou a fonte textual não é o congelado na rodada (arquivo, documento ou hash);
  - `passagem_inexistente`: a referência do índice não existe nesta geração;
  - `localizador_divergente`: a passagem é de outro documento, fonte ou página;
  - `localizador_fora_da_passagem`: as linhas citadas saem da passagem indexada;
  - `localizador_inexistente`: página, unidade ou linhas que não existem na fonte;
  - `trecho_fora_da_passagem`: o trecho literal não está nas linhas citadas (desde fidelidade-1.5.0, com
    qualquer sequência de espaços contada como um espaço, dos dois lados, como na publicação; desde 1.5.2 contam
    como espaço os separadores de espaço do Unicode (categoria Zs: espaço, U+00A0, U+1680, U+2000 a U+200A,
    U+202F, U+205F, U+3000) e tab, LF, tab vertical, quebra de página e CR; não contam os separadores de
    informação U+001C a U+001F, os de linha U+0085, U+2028 e U+2029 nem o U+200B:
    `registros_achados.ESPACOS_DO_TRECHO`). Desde a citacao-trecho-original, o trecho de cada evidência textual
    nova (indexada ou, desde a citacao-modo-chat, de leitura direta) gravado na revisão, pela Mesa ou pelo
    `achados.py registrar`, é o texto do próprio documento, recortado das linhas citadas, quando só conferia com
    os espaços normalizados (o recibo do `registrar` lista esses IDs em `trechos_recortados`); a evidência visual
    guarda o trecho como veio. As saídas brutas da chamada (entrega e registro da ferramenta) e os relatórios que
    o agente de chat escreve guardam o que o modelo escreveu;
  - `indice_divergente`: a passagem confere, mas a identidade do índice gravada na evidência é de outro índice;
  - `localizador_visual_invalido`: página, região ou célula que não existe ou não cabe no formato;
  - `outro`.
- `fontes_no_briefing`: cada `[fonte:...]` do briefing (cada ocorrência conta) contra as leituras que a rodada
  registrou (`ler`, `texto`, `imagem`). `estado`: `medido`, `sem_sintese` ou `sem_registro_de_ferramentas` (rodada
  sem registros das chamadas: `invalidas` e `taxa_invalida` vêm `null`). Motivos: `fonte_so_devolvida_pela_busca`
  (a busca devolveu, ninguém leu), `fonte_inexistente`, `passagem_inexistente`, `marca_fora_da_forma` (um `[fonte:`
  sem fechar, vazio, cortado por quebra de linha ou com mais de 200 caracteres; `referencia` é o começo da marca, até 40
  caracteres; desde fidelidade-1.4.0). Cada item (uma referência
  inválida): `referencia` (até 80 caracteres), `ocorrencias`, `motivo` e, quando a rodada viu a referência (lida ou
  devolvida pela busca; vale o registro da leitura, e sem ela o da busca), `documento_id` e `pagina_pdf`.
  `pagina_pdf` só vem quando é número (TXT, MD e afins não têm página); com `fonte_inexistente`, as duas chaves não
  vêm.
- `documentos_no_texto`: IDs no formato dos do corpus (D001, W001) escritos no briefing fora das marcas; inválido o
  que não existe no corpus (`documento_inexistente`).

### `plano` (aderência ao plano)

`estado`: `medido`, `sem_plano` (rodada sem plano aceito) ou `plano_divergente` (o arquivo do plano não confere
com o hash que o fluxo guardou). `artefato`: o plano medido.

- `frentes`: uma por frente do plano (`numero`, `titulo`, `documentos`, `achados`, `achados_no_briefing`,
  `consultas_planejadas`, `consultas_nao_feitas`, `sem_achado`). Uma frente começa na linha que diz "Frente"
  (título, item ou negrito); sem nenhuma, nos itens numerados do primeiro nível; sem os dois, o plano inteiro é uma
  frente. `sem_achado` é `null` quando a frente não nomeia documento do corpus (pelo ID ou pelo nome do arquivo).
- `frentes_total`, `frentes_com_documento`, `frentes_sem_achado`, `taxa_frentes_sem_achado` (sobre as frentes com
  documento).
- `documentos_do_plano`, `documentos_sem_achado`, `taxa_documentos_sem_achado`, `documentos_sem_leitura` (nenhuma
  leitura registrada; `null` sem registros de ferramenta).
- `consultas_planejadas` (quantas), `consultas_nao_feitas` (as do plano entre aspas que nenhuma busca da rodada
  contém, palavra por palavra) e `taxa_consultas_nao_feitas`.

### `sintese` (erros que nascem na síntese)

`estado`: `medido` ou `sem_sintese`. `briefing`: o artefato medido.

- `marcas`: quantas marcas `[A001@v1]` há (cada marca uma vez por seção).
- `marca_sem_incluido`: `total` e `itens` (`marca`, `secao`: `texto` ou `lista`, `motivo`): `achado_inexistente`,
  `destino_<destino>` (pendência, retirado, fora do briefing, substituído), `versao_sem_destino`, `sem_destino`.
- `incluidos`: quantos achados estão incluídos no briefing.
- `incluido_so_na_lista`: incluídos cuja marca (ou "A001 v1") só aparece na lista "Outros achados sustentados".
- `incluido_sem_marca`: incluídos sem marca no texto principal nem na lista.
- `incluido_sem_fonte_no_texto`: incluídos sem a `[fonte:...]` de nenhuma evidência de suporte no texto principal
  (`null` sem a ligação entre evidência e fonte).
- `fontes_sem_evidencia`: `[fonte:...]` do briefing que não é de evidência nenhuma da revisão (`null` idem).
- `erros`: a soma dos cinco acima.

### `cobertura_corpus` (os documentos nunca citados e os lidos só em parte)

`estado`: `medido`, `sem_registro_de_ferramentas` (sem os registros das chamadas, só a parte dos achados é
medida; o resto vem `null`) ou `indice_indisponivel` (idem, sem as páginas).

Um PDF conta por página física. Os demais documentos (TXT, MD, CSV, TSV e os derivados de DOCX e XLSX) contam por
linha com texto: um arquivo de texto é uma unidade só do índice, e uma passagem devolvida não diz que o resto foi
visto. Duas palavras, com sentidos diferentes:

- **devolvida**: a página (ou a linha) de alguma passagem que uma busca da rodada devolveu;
- **alcançada**: devolvida, ou recebida pelo modelo sem a busca: a unidade inteira de cada `ler` (a página toda,
  ou o arquivo de texto todo), as linhas de cada `texto` e as páginas de cada `imagem`.

Resumo:

- `documentos_total`, `documentos_nunca_citados` (nenhuma evidência dos achados da revisão) e
  `taxa_documentos_nunca_citados`.
- `documentos_sem_achado_no_briefing`: citados nos achados, mas nenhum desses achados está no briefing (incluído
  ou fora dele). `null` numa revisão sem síntese.
- `documentos_nunca_alcancados`, `documentos_lidos_em_parte`, `documentos_integrais`, `documentos_sem_texto`: os
  IDs por situação (ver abaixo).
- `paginas` e `linhas`: `com_texto`, `nunca_devolvidas`, `taxa_nunca_devolvidas` e `nunca_alcancadas`, somados
  sobre os PDFs (`paginas`) e sobre os demais documentos (`linhas`).

`documentos`: um item por documento do corpus (até 1000), na ordem do manifesto:

- `documento_id`, `granularidade` (`pagina_pdf` ou `linha`), `com_texto` (páginas ou linhas), `sem_texto` (faixas
  de páginas sem texto; para conferir no original), `trechos` (passagens do índice), `achados`,
  `achados_no_briefing` (`null` sem síntese);
- `devolvidas` (quantas páginas ou linhas), `trechos_devolvidos`, `leituras` (`ler`, `texto`, `imagem`);
- `nunca_devolvidas` e `nunca_alcancadas`, com os totais `nunca_devolvidas_total` e `nunca_alcancadas_total`. No
  PDF, faixas de páginas: `[[1, 1], [3, 7]]`. Nos demais, por unidade do índice:
  `[{"unidade": 1, "linhas": [[11, 20]]}]`;
- `situacao`: `integral` (todas as páginas ou linhas com texto alcançadas), `parcial` (alguma alcançada, alguma
  não: é o "lido só em parte"), `nunca_alcancado` ou `sem_texto` (nada a buscar: conferir no original).

Com `sem_registro_de_ferramentas`, os campos de devolução, leitura e situação vêm `null` (exceto `sem_texto`).

### `nao_medido_sem_pessoa`

`taxa_de_suporte` e `indice_de_severidade_de_alucinacao`, cada um com `estado: "não medido sem pessoa"` e
`motivo`. Nenhum número.

## Limites (para a tela dizer)

- Citação válida não prova que o trecho sustenta a redação; isso é a taxa de suporte, que fica com a pessoa.
- A página escrita por extenso no briefing ("p. 3") não é conferida: pode ser a numeração impressa, não a página
  física do PDF.
- Frentes e documentos do plano se reconhecem pelo texto: um plano escrito de outro jeito pode ter frentes sem
  documento identificável (`sem_achado: null`).
- "Devolvida pela busca" é o que está no registro da chamada, que guarda o resultado inteiro, mesmo quando o que
  foi ao modelo saiu cortado no limite de caracteres da resposta da ferramenta. Pela mesma razão, "alcançada" não
  prova que o modelo leu: diz que a página ou linha estava no que ele recebeu.
- A cobertura vem só das chamadas do modelo (`codex_ferramenta`); as consultas que uma pessoa faz pela interface
  não entram.

## Comando

```
python scripts/fidelidade.py --caso <id> --rodada R001 --revisao r3_sintese [--gravar]
python scripts/fidelidade.py --caso <id> --todas --gravar
```

`--todas` mede cada rodada do caso na revisão mais nova da cadeia; `--gravar` guarda o arquivo derivado como a
medida em segundo plano (sem prazo).
Os dois gravam só o que falta: a medida que já está gravada volta com `gravado_agora: false`, sem arquivo novo.

## Ligada à publicação (decisão do Maestro, 03/12)

Na Mesa, a medida da revisão publicada (`r3_sintese`) roda sozinha logo depois do fim da conversa:

- quando: depois de gravada a publicação, emitidos os eventos `publicacao` e `resposta` (o briefing já está na
  tela) e de a conversa passar a `concluido`. O fim não espera a medida: ela roda em seguida, na mesma linha de
  execução do servidor;
- enquanto roda, a rota responde `estado: "medindo"` para essa revisão (ver "Resposta") e o apagamento definitivo do
  caso espera ("Há uma execução em andamento..."), porque a medida lê a rodada e grava nela. A marca
  (`fidelidade.em_medicao`) entra antes do fim, para quem vê o fim nunca a perder;
- tempo: menos de 1 s nas rodadas dos testes. Numa rodada sintética grande, no limite real de uma rodada (200
  documentos, 6000 páginas de PDF e 10 mil linhas, 477 chamadas de ferramenta somando ~250 MB, 480 evidências):
  8,0 s dentro da Mesa simulada, de 2,5 s a 4,9 s medida sozinha;
- sem modelo e com prazo (`fidelidade.LIMITE_APOS_PUBLICACAO_S`, 30 s). Como a medida não segura o fim, o prazo só
  limita o trabalho em segundo plano. As voltas longas conferem o prazo e as consultas ao índice param nele. Vencido
  o prazo em qualquer ponto, a medida inteira é descartada: nada se grava;
- só o encerramento do servidor interrompe a medida (a da publicação e as pedidas pela rota); o "parar" da conversa
  vale para a execução seguinte;
- a publicação não muda: nem o estado da rodada (`codex_fluxo_estado.json`), nem `codex_execucao.json`, nem os
  eventos da publicação, nem o estado final da conversa. Uma falha, o prazo vencido ou a interrupção viram um evento
  `aviso` depois do evento `estado` final (o convidado lê só o texto fixo "A medida de fidelidade da rodada R001 não
  foi gravada agora; a resposta publicada não muda, e a medida pode ser refeita depois.", com o número da rodada) e
  uma linha no log do servidor com a mesma referência. Deu certo: uma linha no log, sem evento. A tela que parou de
  ouvir os eventos no fim não vê esse aviso; a rota, chamada depois, pede em segundo plano a medida que faltou;
- a gravação é atômica: um temporário na mesma pasta ligado ao nome final. Quem lê ao mesmo tempo (a rota) nunca vê
  o JSON pela metade. Uma rodada apagada no meio da medida não volta: a gravação nunca recria a pasta da rodada.

Fora da Mesa (a rodada do agente de chat) nada mede sozinho: use o comando.

## O que ainda não está ligado

- A tela (Lume).
