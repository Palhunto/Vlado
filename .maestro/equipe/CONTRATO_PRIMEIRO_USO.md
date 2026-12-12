---
type: reference
title: Contrato do primeiro uso (Onda 4, item 8; PROD-10, W10 regra 7)
created: 2026-11-28
tags: [contrato, primeiro-uso, exemplo, tour, onda4]
related: ['[[CONTRATO_CONTAS]]', '[[CONTRATO_CUSTO_ONDA4]]']
---

# Contrato do primeiro uso

Servidor: Viga. Tela: Lume. Desenho: Traço, `docs/design/componentes.md#primeiro-uso` (447fcdb, na `lancamento/design-o3`). Dossiê: Prumo. Decisões do Maestro de 28/11:
- A(a): todos os papéis, menos o convidado legado, recebem um exemplo.
- B(a): a dona age como responsável só no próprio exemplo, pela marca conferida no servidor.
- C(a): as linhas em `acesso.py` ficam comigo, com revisão da Coruja.
- D(a): a pergunta feita no exemplo conta na cota.
- Marcas humanas: a origem `pacote_de_exemplo`, com três condições.
- O texto da matéria sai com três sinais semeados.

Exemplos com os dados fictícios do pacote (Vila Serena, Construtora Horizonte Azul, Lucia Prates).

## 0. Regras

- **Uma marca só, do servidor.** O exemplo é o caso que tem `casos/<caso>/exemplo.json` (`exemplo.marca`). O catálogo leva `exemplo: true` para a tela mostrar a pílula. Nada que a tela manda faz de um caso um exemplo, nem dá direito nele.
- **Só a dona vê o exemplo.** Nem o dono da redação nem os colegas o alcançam: ele não aparece no catálogo deles, em `gerenciar-listar`, na Equipe nem na atividade da equipe.
- **Fora dos limites.** O exemplo não conta no limite de documentos nem nas listas da redação. Não recebe documentos: `cadastrar`, `preparar-pdfs` e `codex-documentos-cadastrar` dão o código `exemplo_sem_documentos` (HTTP 400).
- **Custo.** A montagem não gasta nada. A pergunta feita no exemplo segue o caminho de sempre, com a estimativa do `CONTRATO_CUSTO_ONDA4`, e conta na cota.
- **Modo local** (sem contas): um exemplo da instalação, da conta `local`. O tour fica guardado para `local`.

## 1. Estado do primeiro uso: `primeiro-uso-estado`

Pedido `{}` (a própria conta; resolvedor `nenhum`, todos os papéis menos o convidado legado). Resposta:

```json
{"tour": null,
 "exemplo": {"estado": "pronto", "caso": "exemplo_6e97…", "versao_pacote": "1",
             "titulo": "Exemplo: Estrada do Campo Verde", "titulo_en": "Example: Estrada do Campo Verde",
             "conversa": "3f2a…",
             "convite_a_revisar": {"redacao_id": "C8a1…", "afirmacao_id": "F04…"},
             "capacidades": ["achados-revisao-salvar", "codex-perguntar", "redacao-revisar", "…"]}}
```

- `conversa`: a conversa concluída da análise pronta (seção 4), para Perguntar abrir nela.
- `convite_a_revisar`: a identidade da frase do passo 5 (seção 6), que não depende do texto dela.
- `capacidades`: as operações que a pessoa tem **no caso do exemplo**, calculadas pelo portão. Dentro do próprio exemplo, ela age como responsável em qualquer papel (decisão B(a)). A tela decide por esta lista, nunca pelo papel. Por exemplo, o convite do passo 5 só aparece quando `redacao-revisar` está nela.

- `tour`: `null` (nunca visto), `"visto"` ou `"pulado"`. A tela começa o tour com `null`, depois do primeiro acesso, já dentro do exemplo. Quem escolhe outra apuração (ou começa uma nova) durante o preparo fica onde está: a tela não troca para o exemplo, grava `pulado` e o tour fica em Ajuda (decisão do Maestro, 03/12).
- `exemplo.estado`:
  - `pronto`: o exemplo existe, com `caso`;
  - `ausente`: a pessoa ainda não tem exemplo. A tela chama `exemplo-criar` e mostra "Preparando a apuração de exemplo…" enquanto espera;
  - `montando`: o exemplo está sendo montado em segundo plano (decisão (b) do Maestro, 28/11). Vem só `{"estado": "montando"}`, sem `caso`. A tela mantém "Preparando a apuração de exemplo…" e consulta `primeiro-uso-estado` de novo (sugestão: a cada 1 s, por até 2 minutos) até `pronto` ou `erro`. A montagem leva de alguns segundos a cerca de 20 s, conforme a máquina;
  - `removido`: a pessoa removeu o exemplo. A tela não o recria sozinha, e em Ajuda há "Recriar a apuração de exemplo";
  - `dispensado`: a pessoa já usava a Mesa quando esta versão chegou (decisão do Maestro de 03/12; a regra 7 do W10 é do primeiro acesso de uma conta nova). A tela não cria o exemplo sozinha, não troca o contexto e não abre o tour (o `tour` vem `"pulado"`). Em Ajuda há "Criar a apuração de exemplo" (`exemplo-criar`, que segue para `montando` e `pronto`) e "Ver o tour" (`primeiro-uso-tour` `reiniciar` e, como o tour acontece dentro do exemplo, `exemplo-criar` em seguida). Regra do servidor, na primeira subida desta versão (`primeira_subida` em `ajustes/primeiro_uso.json`): se a instalação já tem uma apuração real (que não é exemplo), as contas que já existem e a conta `local` ficam `dispensado`; quem já tinha estado de primeiro uso fica como estava. Numa instalação nova, e para toda conta criada depois (o convite), vale a regra 7: `ausente` e o exemplo. A marca é gravada uma vez e não muda nas subidas seguintes;
  - `erro`: a última criação falhou, e vem `motivo`. A tela mostra "A apuração de exemplo não ficou pronta. Tente de novo em Ajuda.", e o tour não começa. Também é `erro` a montagem interrompida (o servidor parou no meio): a consulta seguinte descarta o que ficou pela metade e diz o motivo;
  - `remocao_pendente` (04/12/2026, decisão do Maestro): a remoção do exemplo não terminou e espera a próxima partida da Mesa. O exemplo está na lixeira, onde a própria dona não o abre nem o restaura. Nenhuma rota põe um exemplo lá: é o que sobra de uma remoção recusada com parte dele já separada para apagar, ou de uma parada do servidor no meio da remoção. Vem `{"estado": "remocao_pendente"}`, sem `caso` (o catálogo não o lista), e, quando um apagamento dele ainda está por resolver, vem também `apagamento_seguram`: `[{"item": "<32 hex>", "fase": "renomeando" | "conflito" | "removendo" | null}]`, os mesmos ids e fases da lista da lixeira (`gerenciar-listar`), para a pessoa passar a quem opera a Mesa. As fases `conflito` e `null` esperam uma pessoa, não só a partida. A tela não oferece Abrir, Remover nem Recriar, não cria outro exemplo sozinha e não começa o tour; a frase é da Lume. Enquanto dura, `exemplo-criar` devolve este mesmo estado, sem montar nada, e `exemplo-recriar` e `exemplo-remover` são recusados (seção 3). Na partida seguinte o servidor acerta sozinho, depois de retomar os apagamentos: o exemplo inteiro na lixeira, sem apagamento por resolver, volta para fora dela (`pronto`, e Remover funciona de novo); o que foi apagado de vez fica `removido`. Se a partida não conseguiu retomar os apagamentos na hora (ela tenta de novo em segundo plano), o exemplo é acertado na partida depois dessa.

## 2. O tour: `primeiro-uso-tour`

Pedido `{"estado": "visto" | "pulado" | "reiniciar", "requisicao_id": "<32 hex>"}`; a resposta é o estado da seção 1.
- `visto` quando a pessoa termina, `pulado` quando ela pula (inclusive com Esc).
- `reiniciar` é "Ver o tour de novo": o tour volta a `null`.

O estado fica no servidor, por conta (`ajustes/primeiro_uso.json`), e vale em qualquer aparelho. Não depende da chave da IA.

## 3. Criar, remover e recriar

- `exemplo-criar` `{"requisicao_id"}`: começa a montar o exemplo, se a pessoa não tiver um, e responde **na hora** com o estado da seção 1 em `montando`; a tela consulta `primeiro-uso-estado` até `pronto` ou `erro`. Um segundo pedido durante a montagem (outro clique, outra aba) não abre outra: responde `montando`. Repetir com o mesmo `requisicao_id` devolve o mesmo resultado. O estado guarda só o último `requisicao_id`: depois de um `exemplo-remover`, a idempotência daquele pedido acaba, e repetir o mesmo `exemplo-criar` monta um exemplo novo. É pedida no primeiro acesso, quando o estado é `ausente`; nenhum `GET` cria nada.
- `exemplo-remover` `{"caso", "requisicao_id"}`: apaga o exemplo de vez, sem lixeira, depois do diálogo "Remover a apuração de exemplo?". Durante a montagem, é recusado com "O exemplo ainda está sendo montado. Espere ficar pronto para removê-lo." (400). Só a dona pode pedir; para outra pessoa, ou para um caso real, a resposta é `operacao_proibida` (403). O estado passa a `removido`. Recusada antes de mover qualquer arquivo (uma conversa do exemplo em andamento, uma consulta aos documentos ainda em curso), a remoção deixa o exemplo como estava: ele não fica na lixeira, onde a própria dona não o abriria nem o restauraria (04/12/2026; antes ficava, até o clique seguinte).
- `exemplo-recriar` `{"requisicao_id"}`: remove o exemplo atual, se houver, e monta um novo, do zero, com outro `caso`, também em segundo plano (responde `montando`). Os registros do anterior não voltam.
- **A remoção que responde erro** (em `exemplo-remover` e na remoção que o `exemplo-recriar` faz) é acertada pelo que ficou no disco, nunca pela frase do erro (04/12/2026, decisão do Maestro):
  - o apagamento já tinha passado do ponto sem volta (confirmado; a partida seguinte o conclui): a remoção vale. A resposta é o estado da seção 1 com `removido`, sem erro (no `exemplo-recriar`, a montagem do novo segue); o exemplo não volta, e o erro fica no registro do servidor. Antes vinha o erro e nada era gravado: o estado lia `ausente`, e a tela montava o exemplo de novo sozinha;
  - o exemplo ficou na lixeira (parte dele separada para apagar, que volta na partida): a resposta é 400 com "A remoção da apuração de exemplo não terminou, e se resolve na próxima partida da Mesa: até lá não dá para removê-la nem recriá-la. Reinicie a Mesa; se isso não cabe a você, avise quem opera o Vlado.", e o estado passa a `remocao_pendente`. Enquanto ele dura, `exemplo-recriar` responde essa mesma recusa. No `exemplo-remover`, quem responde é o portão, antes da rota, com a frase de sempre para apuração que está na lixeira ("Este item está na lixeira. Restaure-o em Gerenciar para continuar."): por isso a tela não oferece Remover nesse estado;
  - recusada antes de mover qualquer arquivo: como já era, a recusa do apagamento, e o exemplo como estava.
- **Na partida** (`rotas_primeiro_uso.acertar_exemplos`, chamado depois da retomada dos apagamentos): o exemplo inteiro na lixeira e sem apagamento por resolver volta para fora dela; o exemplo que o registro de contas ainda dá à conta, cuja pasta saiu e cujo apagamento foi confirmado, é marcado apagado no registro e a conta fica `removido`. Só o exemplo de conta que existe. No modo local não há registro de contas: quem diz de quem é o exemplo é o catálogo e a marca, e o exemplo de apagamento confirmado já não conta como "na lixeira". Por isso a remoção confirmada que a rota não chegou a registrar (uma queda de energia) lê `ausente`, e a tela monta outro (limite conhecido). O exemplo que a partida não devolve (um apagamento dele por acertar, a marca que não se lê ou é de outra conta, a devolução que falha) continua `remocao_pendente`, e a partida escreve uma linha por exemplo que fica, com o motivo (12/12/2026, R1 da Coruja). As sete linhas que o servidor escreve nesses casos (cinco na partida, duas na hora da remoção), com o erro dito pelo tipo, pelo nome do errno e pelo lugar do código, nunca pelo caminho do arquivo, e o que fazer com cada uma estão em `deploy/MONITORAMENTO.md`, "O exemplo na partida".

A montagem leva alguns segundos (cadastro, rodada e índice). A tela espera a resposta.

## 4. O que há no exemplo (pacote versão 2)

- Três documentos fictícios: o contrato com texto nativo, o boletim de medição digitalizado e o aditivo. O boletim depende de OCR: até o pacote trazer a leitura congelada, gerada com Tesseract, ele aparece como página sem texto, e o passo 2 do tour aponta para ele assim. O OCR nunca é inventado.
- Uma análise pronta, a R001, com cinco achados revisados pela IA: quatro incluídos e uma pendência, o valor pago. O quinto (A005, versão 2 do pacote) é a contratada e a data de assinatura, com os trechos das linhas 4 e 8 do contrato. O briefing tem a lacuna, e o índice de achados é o g1.
- A conversa dessa análise, concluída: `estado` e `situacao` concluido, `rodada` R001, `rodadas` [R001], a pergunta e a resposta, que é o briefing com as citações abrindo o original pela conversa, como numa análise real. Ela não tem entrada em `custos`, porque nada foi cobrado: nunca "R$ 0,00" (pedido do Lume).
- O achado A001 conferido no original pela **Revisora fictícia do exemplo**, com a origem `pacote_de_exemplo`.
- Uma sugestão da IA aberta no mapa: a Construtora Horizonte Azul, citando o trecho que a nomeia (E005, linha 4 do contrato). Na montagem, a sugestão passa pela mesma conferência de trecho que as do modelo (`sugestoes_quadros.conferir_pedidos`): se o nome não estiver no trecho citado, a montagem para com erro. O teste do pacote compara cada nome, data e valor com o trecho que ele cita.
- Nos quadros, feitos pela autoria declarada do exemplo ("Apuração de exemplo"), cada um ligado ao trecho publicado que diz o que ele diz: uma hipótese em aberto (o acréscimo se deve só às chuvas e à drenagem, com a justificativa do aditivo como suporte parcial e uma lacuna), o acontecimento datado da assinatura (3 de março de 2025, data de assinatura) e uma tabela com o valor global, o acréscimo e o novo valor. Assim os sete quadros abrem com conteúdo.
- Uma diligência a solicitar, sobre a pendência.
- O texto da matéria, com três sinais semeados (com fonte, exagero e sem fonte) e uma quarta frase com fonte, deixada para a pessoa revisar.

## 5. A pessoa fictícia (condições do Maestro)

1. A origem `pacote_de_exemplo` só é gravada pelo servidor, ao montar o exemplo, num caso com a marca. Nenhuma rota a aceita: `achados-revisao-salvar` recusa qualquer pedido que traga o campo `origem`.
2. **Lume e Traço.** Na tela, a marca é `origem: "pacote_de_exemplo"` com `responsavel: "Revisora fictícia do exemplo"`, e nunca aparece como pessoa real. Esses dois campos vêm na marca da conferência dos achados (`revisao_humana`), na listagem e no detalhe dos achados. A tela separa pela **origem**, nunca pelo nome. A proposta de texto é "Conferido no exemplo · Revisora fictícia do exemplo" / "Checked in the example · Fictitious reviewer of the example", no lugar de "Conferido no original · {nome}". Ela só vale se o Traço confirmar.
3. **Prumo.** O dossiê do exemplo sai com "Exemplo com documentos fictícios." na primeira página. Na linha da conferência, o nome vem como "Revisora fictícia do exemplo (conferência fictícia)". O dossiê reconhece o exemplo pelo `exemplo: true` do catálogo, ou pela origem da marca.

## 6. Passo 5 do tour (decisão (b) do Maestro)

O texto da matéria não traz o sinal "revisada": ele aparece quando a própria pessoa revisa uma frase. A proposta para o Traço é que a legenda do passo 5 convide: "Revise esta frase para ver o quarto sinal." / "Review this sentence to see the fourth mark.", ancorada na frase com fonte que o pacote marca como `convite_a_revisar`. A tela acha essa frase pela identidade em `primeiro-uso-estado.exemplo.convite_a_revisar` ({redacao_id, afirmacao_id}), não pelo texto. O convite só aparece com `redacao-revisar` em `exemplo.capacidades`.

## 7. Códigos novos

- `exemplo_sem_documentos`: "O exemplo não recebe documentos. Para os seus, crie uma apuração." / "The example does not accept documents. To use your own, create an investigation." (a linha EN vai com o Lume no mesmo commit).

## 8. Capacidades (aval do Maestro)

- `primeiro-uso-estado` (L), `primeiro-uso-tour` (A), `exemplo-criar` (E) e `exemplo-recriar` (E) têm resolvedor `nenhum`, como as `conta-*`. Valem para dono, editor, repórter e leitor, não para o convidado legado.
- `exemplo-remover` (A) resolve pelo caso, e só a dona pode.
- Dentro do próprio exemplo, a dona age como responsável em qualquer papel: pode conferir, marcar, editar e perguntar. Numa apuração real, o papel dela vale como sempre; um leitor, por exemplo, só lê.
- No mesmo commit das rotas vão a fixture de capacidades, o `test_matriz_contas` e o `test_isolamento_redacoes`.
