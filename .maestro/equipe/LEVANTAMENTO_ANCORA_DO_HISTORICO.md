# Levantamento: o último registro de um histórico se troca sem detecção

Pedido do Maestro (29/11/2026), a partir do CI do 8c686a6. **Só levantamento e opções: nenhum código de produto foi mudado e nada aqui está resolvido.** A decisão é do dono.

## 1. O mecanismo, em uma frase

Cada registro é uma pasta de eventos `NNNNNNNN_<id>.json`. O evento de número N guarda `anterior_sha256` = o SHA-256 dos **bytes** do evento N−1 (`evidencias.Colecao._evento` e `detalhe`; `lai_registro._ler_cadeia`; `diligencias.detalhe`; `revisao_humana._historico`). A leitura confere, para cada evento, a forma, a sequência e o hash do anterior. **O último evento não é guardado por ninguém**: o hash dele é só o `sha256` que a leitura devolve ao cliente. Por isso:

- trocar um evento que **tem sucessor** quebra o hash do sucessor e é recusado («Histórico do registro divergente»);
- trocar o **último** (ou o único), **desde que o arquivo continue um JSON da forma esperada**, é aceito;
- **retirar** o(s) último(s) evento(s) (truncar o histórico) também é aceito: o que sobra é uma cadeia consistente.

## 2. Sondas (reproduzíveis)

Sondas em `scratchpad` (`sonda_ancora.py` e `sonda_ancora2.py`, não versionadas; saída abaixo). Em cada coleção criei o registro pelas funções do produto, com 1 evento e, onde a coleção deixa corrigir, com 2, adulterei o arquivo e li pelo mesmo `detalhe` que a Mesa usa. Adulterações: **linha a mais** (acrescenta `\n`), **JSON quebrado**, **autor trocado**, **data forjada** (`em_utc` e `atualizado_em_utc`), **conteúdo trocado** (um campo livre do estado, com valor válido) e **retirado** (apaga o último arquivo).

| Coleção (código) | Eventos | Alvo | linha a mais | JSON quebrado | autor trocado | data forjada | conteúdo trocado | retirado |
|---|---|---|---|---|---|---|---|---|
| origens (`O`) | 1 | o único | **aceito** | recusado | **aceito** | **aceito** | **aceito** | n/a |
| origens | 2 | primeiro | recusado | recusado | recusado | recusado | recusado | |
| origens | 2 | **último** | **aceito** | recusado | **aceito** | **aceito** | **aceito** | **aceito** |
| OCR conferido (`V`) | 1 | o único | **aceito** | recusado | **aceito** | **aceito** | **aceito** | n/a |
| outro lado (`Y`) | 1 | o único | **aceito** | recusado | **aceito** | **aceito** | **aceito** | n/a |
| outro lado | 2 | primeiro / **último** | recusado / **aceito** | recusado / recusado | recusado / **aceito** | recusado / **aceito** | recusado / **aceito** | **aceito** |
| publicação (`U`) | 1 | o único | **aceito** | recusado | **aceito** | **aceito** | **aceito** | n/a |
| publicação | 2 | primeiro / **último** | recusado / **aceito** | recusado / recusado | recusado / **aceito** | recusado / **aceito** | recusado / **aceito** | **aceito** |
| dossiê, geração (`Z`) | 1 | o único | **aceito** | recusado | **aceito** | **aceito** | **aceito** | n/a |
| redação (`C`) | 1 | o único | **aceito** | recusado | **aceito** | **aceito** | **aceito** | n/a |
| redação | 2 | primeiro / **último** | recusado / **aceito** | recusado / recusado | recusado / **aceito** | recusado / **aceito** | recusado / **aceito** | **aceito** |
| hipóteses, quadros (`H`) | 1 | o único | **aceito** | recusado | **aceito** | **aceito** | **aceito** | n/a |
| hipóteses | 2 | primeiro / **último** | recusado / **aceito** | recusado / recusado | recusado / **aceito** | recusado / **aceito** | recusado / **aceito** | **aceito** |
| LAI (`lai_registro`) | 1 | o único | **aceito** | recusado | **aceito** | **aceito** | **aceito** | n/a |
| LAI | 2 | primeiro / **último** | recusado / **aceito** | recusado / recusado | recusado / **aceito** | recusado / **aceito** | recusado / **aceito** | **aceito** |
| diligências | 1 | o único | **aceito** | recusado | **aceito** | **aceito** | **aceito** | n/a |
| diligências | 2 | primeiro / **último** | recusado / **aceito** | recusado / recusado | recusado / **aceito** | recusado / **aceito** | recusado / **aceito** | **aceito** |

**Com um registro só, o primeiro é o último**: qualquer adulteração que deixe um JSON válido da forma esperada passa, em todas as coleções. **Com dois ou mais, só o último** fica exposto.

**As outras coleções** que usam o **mesmo código** (`evidencias.Colecao`, mesma `_evento` e `detalhe`) valem pelo mesmo motivo, sem sonda própria: tarjas (`W`), entrevistas (`J`), linha do tempo (`T`), tabelas (`Q`), entidades (`P`), relações (`L`), sugestões (`K`). **Revisão humana** (`revisao_humana._historico`) é uma cópia do mesmo laço (mesma forma, mesmo furo, lido do código; a sonda não a cobriu).

**Âncoras parciais que já existem** (não mudam a regra acima):

1. o **`sha256` que a leitura devolve** e que o cliente manda de volta em `anterior_sha256` ao corrigir: quem guardou o hash velho vê «O registro mudou…» **na próxima gravação**, mas ninguém confere na leitura;
2. a **referência humana** a uma nota do caderno leva o `sha256` da nota, e `caderno._carregar` o confere ao resolver (a nota **ligada** a uma afirmação não se troca sem aviso; a não ligada, sim);
3. a **referência da IA** leva `registros_sha256` da rodada (o manifesto congelado da rodada é conferido);
4. o dossiê entregue (PDF, ZIP) é uma **cópia fora do servidor**, com `hashes.txt`; o registro da geração guarda `pdf_sha256`/`pacote_sha256` e `dossie-baixar` confere o arquivo contra ele, **mas o registro é um dos que se trocam**;
5. `fontes_web/registro.jsonl` só acrescenta (sem encadeamento).

## 3. O que cada teste adultera de fato (o que prova e o que não prova)

Nenhum teste da suíte adultera o **último ou o único** evento com um **valor válido** e espera recusa.

| Teste | O que adultera | O que prova |
|---|---|---|
| `test_origens`, `test_ocr_conferido`, `test_outro_lado`, `test_publicacao`, `test_dossies` (`…isola_um_registro_ilegivel`) | **JSON quebrado** no único arquivo | só que o registro ilegível é isolado na listagem; **nada sobre conteúdo trocado** |
| `test_lai_entrega_c:513` | JSON quebrado no único evento | idem |
| `test_dossie_enunciados` (`…primeiro_texto_fica_ilegivel`) | JSON quebrado no 1º | a renumeração não acontece |
| `test_dossie_enunciados` (`…historico_do_primeiro_texto_nao_fecha`) | **linha a mais no 1º de 2** | detecção de adulteração **com sucessor** (era o teste instável do CI: o `next(glob)` às vezes pegava o último, que passa) |
| `test_quadros_evidencia:125` | troca `estado.situacao` do 1º **e cria um 2º evento falso** | recusa por causa do 2º evento inventado (sequência/hash errados), **não** porque a troca do 1º foi notada |
| `test_sugestoes_quadros:356` | `estado.alterados = ['adulterado']` no **único** evento | recusa porque o **validador do estado** rejeita o valor; um valor válido passaria |
| `test_revisao_humana:108` | `estado = 'inventado'` no único | recusa pelo **validador de enumeração**; um estado válido passaria |
| `test_rascunhos:105` | só confere que o texto descartado não está no arquivo | não é teste de adulteração |

Ou seja: **valor inválido** é pego pelos validadores (e os testes provam isso); **valor válido trocado, no último evento**, não é pego e não há teste que o diga.

## 4. O que o produto promete (e onde)

- **«histórico imutável»** nas docstrings e nos contratos: `origens.py`, `ocr_conferido.py`, `outro_lado.py`, `dossies.py` («cada geração é um registro novo, com histórico imutável»), `dossie_tarjas.py`; `CONTRATO_DOSSIE.md` (D1(a) e D1(d): «com histórico imutável»); `evidencias.py:356` («o histórico continua íntegro»).
- A mensagem **«Histórico do registro divergente; nenhuma atualização foi aplicada»** sugere que a divergência é sempre detectada.
- No **PDF e no JSON do dossiê**, tudo o que atribui um ato a alguém e a um instante sai desses registros: «Conferida por pessoa: Ana Lima, 26/11/2026, 17h40 UTC», «Conferido no original por … em …» (OCR), a data e a hora da publicação, o hash do texto publicado, o contato do outro lado com a resposta e a data, as justificativas do editor, o `Histórico: as versões da afirmação (autor, data, motivo)` da spec do Traço, a geração (`gerado_por`, `gerado_em_utc`, `pdf_sha256`, `pacote_sha256`).
- **O PDF não promete integridade do histórico.** As declarações fixas dizem só: o hash prova que **o arquivo** não mudou desde o recebimento (o hash do original vem do manifesto congelado, que também não é encadeado); «as datas e horas são registradas pelo servidor do Vlado, **não há carimbo do tempo de terceiro**» (declaração honesta sobre o relógio); «a conferência por pessoa está marcada em cada afirmação».
- **A tela** (Lume e os módulos do dossiê) não usa a palavra «imutável»; mostra «Registrado por X em …», «Conferido por X em …», «Uma resposta registrada não se apaga» (esta, vale para a rota; não para o disco).
- **Fonte protegida (P56/P61): sondada.** A proteção de um documento lê, direto do disco, todos os eventos de todos os registros de origem e protege o documento se **qualquer** evento o marca `fonte_protegida`; o que não se atribui com certeza protege **todos** os documentos da apuração (`fonte_protegida._varrer_origens`). A sonda (`sonda_prot.py`; `fonte_protegida.protegidos` sobre um registro criado pelo produto, com o `D001` marcado) deu:

| Adulteração | Registro com **1** evento (`fonte_protegida`) | Registro com **2** eventos (`download` e depois `fonte_protegida`) |
|---|---|---|
| intacto | `[D001]` | `[D001]` |
| o **último** trocado por `remetente_institucional` **válido** (remetente preenchido) | **`[]` (perde a proteção, sem aviso)** | **`[]` (perde a proteção, sem aviso)** |
| o último trocado por valor que **fica inválido** (por exemplo, `remetente_institucional` sem remetente) | TODOS protegidos (falha fechada) | TODOS |
| o último com JSON quebrado | TODOS | TODOS |
| o **último evento apagado, a pasta do registro fica** | **TODOS** (a pasta vazia não se atribui: falha fechada) | **`[]` (perde a proteção)**: sobra o 1º evento, `download`, uma cadeia consistente |
| o **primeiro** evento apagado, o último fica | n/a | TODOS (a cadeia quebra) |
| o **primeiro** trocado por valor válido, com o último `fonte_protegida` intacto | n/a | TODOS (a cadeia quebra) |
| a **pasta do registro inteira apagada** | **`[]` (perde a proteção; não há nada a atribuir)** | **`[]`** |

Quatro conclusões, corrigindo o que eu tinha dito antes:

1. **Trocar o único (ou o último) evento por um `remetente_institucional` válido tira a proteção sem aviso**, com 1 ou com 2 eventos. Só a troca que deixa o estado inválido, o JSON quebrado ou a quebra da cadeia protegem todos.
2. **Apagar o arquivo do único evento e deixar a pasta protege TODOS**: «retirar o evento tira a proteção» **não vale** nesse caso (o que eu escrevi antes estava errado). **Vale** com **dois** eventos: apagar o último deixa um histórico consistente de `download` e a proteção some.
3. **Apagar a pasta do registro inteira tira a proteção** (com 1 ou com 2 eventos): sem pasta, não há o que atribuir, e a varredura não tem como saber que havia um registro. Isto não estava no documento.
4. Com **dois** eventos, o furo é o do **último**: trocá-lo por valor válido, ou apagá-lo. O primeiro, com sucessor, protege todos quando mexido.

O «limite declarado por desenho» do R2 do P61 (histórico truncado sem âncora) é, portanto, este furo; e a pasta apagada é uma variante que a regra da união não alcança, porque ela só enxerga o que está no disco. Uma âncora que registre a existência do registro (A não basta: a `PONTA` está dentro da pasta apagada; B ou D+livro, sim) é o que fecha as quatro linhas em negrito.

## 5. Ameaça considerada

Quem altera o arquivo **fora do servidor**: acesso ao disco, restauração de backup, sincronizador de arquivos, ferramenta de manutenção, erro humano, ou um agente/script com permissão de escrita na pasta de dados. **Não** é a ameaça de quem controla o processo do servidor (esse pode reescrever tudo, inclusive qualquer âncora local); contra ele só vale uma âncora **fora** da máquina.

## 6. Opções de âncora, com custo e limite

Estimativas em dias de desenvolvimento de uma pessoa, incluindo testes, sem a migração operacional. Todas precisam de uma regra para o histórico **já existente** (o que existe na ativação vale «atestado na ativação»).

| Opção | O que faz | Detecta | Não detecta | Custo |
|---|---|---|---|---|
| **A. Ponta por registro** | cada gravação escreve `PONTA` (o hash do último evento e o número) na pasta do registro; a leitura confere | troca do último evento por quem **não** edita a `PONTA`; truncar, se a `PONTA` ficar | quem edita os dois arquivos | ½ a 1 dia; baixo risco |
| **B. Livro-razão da apuração** | `casos/<caso>/livro.jsonl` só acrescenta: cada linha = (instante, coleção, registro, sequência, hash do evento, hash da linha anterior). A leitura confere que o último evento consta no livro; um verificador percorre tudo | troca do último evento, **truncar** (o livro tem o evento), apagar/reordenar linhas do livro (a cadeia das linhas quebra) | quem reescreve o livro inteiro **e** todos os eventos (só uma âncora externa pega) | 2 a 3 dias (gravação sob a trava da Mesa, leitura incremental, verificador, migração) |
| **C. Âncora externa do livro** | a ponta do livro (um hash) sai da máquina: (i) vai **dentro de cada dossiê entregue** (PDF e JSON: «estado do caso: ponta N, hash H»), de graça, depois do B; (ii) e/ou e-mail ou export periódico da ponta para o dono; (iii) e/ou **carimbo do tempo de terceiro** (RFC 3161 ou ICP-Brasil, o R-DOS-9, hoje «sem decisão») | quem controla o servidor: o hash entregue **fora** não muda | — | (i) ½ dia depois do B; (ii) 1 dia; (iii) 2 a 3 dias + **custo recorrente** e **decisão do dono** (R-DOS-9) |
| **D. Evento assinado (HMAC)** | cada evento leva `assinatura = HMAC(chave do servidor, bytes do evento)`; a chave fica em `segredos/` (já há o armazém de segredos); a leitura confere | qualquer edição **sem a chave** (inclusive troca do último, do único e a data forjada); **não** pega truncar (só um livro ou a PONTA pega) | quem tem a chave (o processo do servidor) | 1 a 2 dias + **operação da chave** (guardar, copiar no backup, trocar) |
| **E. O dossiê congela o que usou** | cada geração (e o PDF/JSON) lista `registros_usados: [{coleção, id, sequência, sha256 do evento}]` de todos os registros de que se serviu; um verificador compara o disco com a lista | adulteração **depois** da geração, contra o artefato entregue (é a promessa que o jornalista faz ao advogado) | **o que veio antes da geração**: a lista nasce do disco do momento, então um registro já trocado (ou truncado, ou apagado) antes de gerar entra na lista **já adulterado** e o verificador o confirma. **Sem B, E é só uma fotografia do que o servidor tinha ao gerar, não uma prova de que aquilo é o que foi registrado.** Com B, a lista passa a poder ser conferida contra o livro, que viu cada evento nascer | 1 dia; **só vale como prova junto com B** (sozinha, é fotografia) |
| **F. Testes de adulteração genéricos** | um teste por mecanismo (`Colecao`, LAI, diligências, revisão humana) que troca o último e o único com valor válido e trunca, e **hoje falharia** | não muda o produto; fixa o que se promete | — | ½ dia; **faz parte de qualquer das opções acima** |

**Combinações que fazem sentido:** *mínima*: A + F (barata, pega o erro e a edição descuidada, não a deliberada; **não** pega pasta apagada nem, se a `PONTA` for editada junto, o último evento). *Prática*: **B + E + F** (livro encadeado; o dossiê carrega a ponta do livro e o hash de cada registro; a promessa ao advogado fica verificável fora do servidor sem custo recorrente; **o E só tem valor por causa do B**). *Forte*: B + D + C(iii) (inclui terceiro e chave; é o R-DOS-9 do dono). A pasta apagada só se pega com um livro que registre a **existência** do registro (B): A e D não pegam, porque a `PONTA` e a assinatura moram dentro da pasta que sumiu.

**Efeito sobre o que o produto diz hoje:** com qualquer das opções, «histórico imutável» continua sendo uma promessa **do servidor**, e o PDF precisa de uma declaração fixa nova que diga exatamente o que a âncora cobre (por exemplo, «os registros que sustentam este dossiê constam do livro de registros do caso, ponta N, hash H»). Sem âncora, o texto honesto é: «o histórico é encadeado; o último registro de cada histórico não é protegido».

## 7. O que preciso do dono para seguir

1. **Qual ameaça** conta (só erro e edição descuidada, quem tem o disco, ou quem controla o servidor).
2. **Qual combinação** das opções (A+F, B+E+F, B+D+C).
3. Se a **âncora de terceiro** (carimbo) entra, com o custo recorrente e a escolha do prestador (R-DOS-9).
4. A **regra do histórico existente** (atestado na ativação) e se a **fonte protegida** merece, já, a âncora mais forte (a proteção é a que mais perde com a troca do único evento).
