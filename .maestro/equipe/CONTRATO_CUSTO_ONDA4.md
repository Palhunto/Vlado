---
type: reference
title: Contrato do custo da pergunta em reais (Onda 4, item 4; CUS-02, W03 regra 3)
created: 2026-11-28
tags: [contrato, custo, cota, onda4]
related: ['[[CONTRATO_CONTAS]]']
---

# Contrato do custo da pergunta em reais

Servidor: Viga. Tela: Lume. A especificação da tela é `docs/design/componentes.md#custo-pergunta`, do Traço (ed11df8, na `lancamento/design-o3`). A regra do W03: **estimativa antes, gasto durante, valor depois, sempre em reais**. O saldo continua só no cartão da cota (`GET /api/cota`, sem mudança).

Exemplos com dados sintéticos (caso `vila_serena`, conversa `c0…`). Valores em reais são **texto decimal com duas casas e ponto** (`"1.32"`), como em `/api/cota`. A tela formata com `reais()` (`interface/conta.js`).

## 0. Regras que valem para tudo

- **Nunca "R$ 0,00" por falta de dado.** Campo ausente ou `null` quer dizer "sem valor": a tela não mostra número (Traço, estados Erro e Vazio). Um custo real abaixo de um centavo vem como `"0.00"` com `abaixo_de_um_centavo: true` (seção 2), e a tela diz "menos de R$ 0,01".
- **Quem vê.** A estimativa usa só o histórico **desta apuração** (nunca o de outra apuração ou redação) e só é dada a quem a pode ler. O valor de cada análise é parte do registro da conversa: vê quem vê a conversa. O aviso de cota é calculado sobre a cota **de quem pergunta** e não traz número.
- **Rodadas antigas abrem como sempre.** Uma análise feita antes desta entrega não tem valor gravado e volta sem `custo_brl`, e a tela não mostra valor.
- **Erros** seguem o padrão: HTTP 400 com `erro`, `codigo` e, quando houver, `parametros`. Sem a capacidade, `operacao_proibida` (403), como hoje.

## 1. Antes de enviar: a operação `codex-estimativa`

Pedida como `codex-listar` (`api('codex-estimativa', {caso, conversa, retomar})`). Campos: `caso` (obrigatório), `conversa` (opcional) e `retomar` (opcional, booleano, só com `conversa`); outro campo é recusado. Com `conversa` de uma conversa que já tem rodada, a estimativa é do **complemento**; sem ela, de uma **pergunta nova**. Com `retomar: true`, é a de "Tentar novamente a partir de «etapa»": só as etapas que faltam, da primeira não aceita em diante (seção 6); uma conversa que não se retoma é recusada com a frase de `codex-retomar`. A tela pede uma vez, quando a área de pergunta abre, e de novo quando a conversa muda. A resposta não depende do texto digitado.

Capacidade: a mesma linha de leitura de `codex-listar` (`caso`, L), e o convidado também, nos casos liberados para ele. Linha em `autorizacao.py`, `rotas_conversa.py` e `CONTRATO_CONTAS.md` 5.11 com o aval do Maestro. A operação entra em `test_rotas_modulos` e `test_matriz_contas`.

```json
{"estimativa": {
   "tipo": "pergunta",
   "base": "historico",
   "minimo_brl": "0.90",
   "maximo_brl": "1.40",
   "analises_comparadas": 7,
   "modelo": "claude-sonnet-5-5",
   "modelos": ["claude-sonnet-5-5"],
   "chave": "servico"},
 "aviso": null}
```

- `tipo`: `pergunta` ou `complemento`.
- `base`: `historico` ou `precos`.
  - **historico**: há pelo menos 3 análises **concluídas** desta apuração, do mesmo tipo e dos mesmos modelos em cada etapa (seção 6), **entre as das conversas que quem pergunta vê em `codex-listar`** (B1 da Coruja sobre 9cbfcea, decisão do Maestro): a equipe e o leitor, a apuração inteira; o convidado, só as conversas dele. Assim a faixa nunca entrega o custo exato da análise de outra pessoa. A faixa vai do percentil 25 ao 75 do custo das últimas 20, com interpolação linear. `analises_comparadas` diz quantas entraram (de 3 a 20).
  - **precos**: sem histórico suficiente, ou numa retomada. A faixa sai das chamadas da pergunta típica da régua, cada uma pelo modelo da sua etapa, até elas vezes a margem de segurança (seção 6); modelo sem preço é contado pelo preço mais alto da tabela, como hoje. `analises_comparadas` é `null`. Texto do Traço: "pelos preços do modelo (ainda sem perguntas para comparar)"; com mais de um modelo em `modelos`, "dos modelos".
- `minimo_brl` ≤ `maximo_brl`. **Iguais**, a tela mostra um valor só: "Custo estimado: R$ 1,32".
- `minimo_abaixo_de_um_centavo` e `maximo_abaixo_de_um_centavo`: o limite da faixa é real e menor que R$ 0,01; ele vem como `"0.00"`, e a tela diz "menos de R$ 0,01" (N1 da Coruja).
- `modelo`: o que a próxima pergunta vai usar, o mesmo que `codex-perguntar` escolhe.
- `modelos`: os modelos que entram na conta, na ordem das etapas: o da conversa e o de cada etapa que usa outro (os congelados na conversa, num complemento ou numa retomada; os da configuração, numa conversa nova). Com um modelo só, `[modelo]`.
- `retomada` e `etapas`: só com `retomar: true`; `retomada` é `true` e `etapas` lista as que faltam.
- `chave`: `redacao` quando a chave própria da redação paga (só no piloto, P3c), ou `servico`. Com `redacao`, a tela usa "pago pela chave da redação". A cota da pessoa continua valendo (P40 b).
- `aviso`, sobre a cota de quem pergunta, sem número:
  - `null`: a faixa cabe;
  - `{"codigo": "pode_parar_no_meio"}`: o máximo passa do que resta, mas o mínimo cabe. Linha de aviso do Traço, e "Enviar" continua disponível;
  - `{"codigo": "limite_atingido", "causa": "limite_cota_conta" | "limite_cota_organizacao" | "limite_cota_instalacao", "mensagem": "…"}`: a estimativa mínima não cabe. Na base `precos` ela é a de `estimativa_minima_tokens`, não o mínimo da faixa: a tela nunca trava uma pergunta que o servidor aceitaria (uma trava em reais é a P104, do dono); na base `historico`, o p25. É a mesma regra e a mesma frase com que `codex-perguntar` recusaria (`custo.conferir_antes`), com os números só para quem os pode ver (CONTRATO_CONTAS 4.5). A tela mostra "Limite atingido" e desabilita campo e "Enviar".

**Sem estimativa** (nenhum modelo configurado, tabela de preços ilegível, modo sem custo):

```json
{"estimativa": null, "motivo": "sem_modelo_configurado", "aviso": null}
```

`motivo`: `sem_modelo_configurado`, `precos_ilegiveis` ou `sem_custo`. É só para o registro; a tela fica com "Trechos vão ao provedor de IA" e não mostra o motivo. Um erro da rota (rede, 5xx) dá o mesmo resultado na tela.

## 2. Durante: o gasto até agora

Sem rota nova. O evento `uso` de `codex-eventos` já traz `custo_brl` de cada chamada, e a tela soma. Para a tela que abre no meio de uma análise ou se reconecta, a conversa passa a trazer:

```json
{"conversa": {"id": "c0…", "estado": "executando", "rodada": "R002",
  "custo_rodada_brl": "0.48", "abaixo_de_um_centavo": false}}
```

- `custo_rodada_brl`: a soma da rodada **em curso** até agora, na `conversa` que toda resposta de `codex-eventos` traz. Ausente antes da primeira chamada cobrada.
- Não é região viva: a tela atualiza o número sem anunciar (Traço).

## 3. Depois: o valor de cada análise

Cada análise (rodada) passa a ter o valor gravado na conversa, somado chamada a chamada (os `api_uso_N.json` da rodada). Ele vai em três lugares:

- `codex-listar`, em cada conversa: `"custos": {"R001": {"custo_brl": "1.32", "estado": "concluido"}, "R002": {"custo_brl": "0.95", "estado": "interrompido", "etapa": 4, "etapas": 6}}`;
- `continuidade-resumo`, no painel "O que já foi feito e o que falta": `rodada` (a atual) e cada item de `conversas_interrompidas` ganham `custo_brl` (e `abaixo_de_um_centavo`) da rodada deles, quando houver valor gravado;
- `codex-eventos`: quando o estado da `conversa` deixa de ser ativo, `custo_rodada_brl` é o valor final da rodada.

`estado`: `concluido`, `interrompido` (pelo "Parar"), `teto` (parou por teto de custo ou de tokens) ou `erro`. Fora de `concluido`, a tela usa "Parou na etapa 4 de 6 · R$ 0,95 até aqui", com `etapa` e `etapas` dando a posição. `abaixo_de_um_centavo: true` acompanha um valor real menor que R$ 0,01.

A rodada sem valor gravado (anterior a esta entrega, ou sem nenhuma chamada cobrada) não aparece em `custos`. A tela não mostra valor para ela.

**Qual valor vale** (N2 da Coruja). O valor da rodada que a pessoa vê é o da conversa (`custo_por_rodada`, somado chamada a chamada), em `codex-listar` e em `codex-eventos`. Se o registro de uma chamada (`api_uso_N.json`) não pôde ser gravado, o aviso sai na conversa, e o valor dos arquivos (o `custo_brl` da rodada atual no `continuidade-resumo`) fica menor que o da conversa: vale o da conversa. O histórico da estimativa (seção 1) ignora a rodada sem registro de chamada.

O cartão da cota se atualiza ao fim de cada análise pedindo `GET /api/cota` de novo, sem mudança no servidor.

## 4. O que a tela mostra em cada momento

| Momento | Campo | Texto do Traço |
|---|---|---|
| Compositor, pergunta nova | `estimativa.tipo = pergunta`, `base = historico` | "Custo estimado: R$ 0,90 a 1,40 · trechos vão ao provedor de IA" |
| Compositor, complemento | `tipo = complemento` | "Custo estimado do complemento: …" |
| Compositor, sem histórico | `base = precos` | "…, pelos preços do modelo (ainda sem perguntas para comparar) · …" |
| Compositor, chave da redação | `chave = redacao` | "…, pago pela chave da redação · …" |
| Compositor, faixa passa do saldo | `aviso.codigo = pode_parar_no_meio` | "! Custo estimado: …, mais do que resta na sua cota. A análise pode parar no meio." |
| Compositor, mínimo não cabe | `aviso.codigo = limite_atingido` | bloco "Limite atingido" com `aviso.mensagem`; campo e "Enviar" desabilitados |
| Compositor, sem estimativa | `estimativa = null` ou erro da rota | "Trechos vão ao provedor de IA" |
| Progresso | soma de `uso.custo_brl`, ou `custo_rodada_brl` ao abrir | "Gasto até agora: R$ 0,48" |
| Linha de execução, fim | `custo_rodada_brl` do fim, ou `custos[rodada]` | "Leu 12 documentos em 1 min 48 s · R$ 1,32" |
| Parou | `custos[rodada].estado` diferente de `concluido` | "Parou na etapa 4 de 6 · R$ 0,95 até aqui" |
| Lista de análises e painel de retomada | `custos[rodada].custo_brl` | "· R$ 1,32" depois da data |
| Análise antiga | sem entrada em `custos` | sem valor |

## 5. Códigos novos

Nenhum código de erro novo para a tela: `limite_cota_*` já existem. Os `motivo` da seção 1 não vão a `erros.py`, porque não são mostrados.

## 6. A estimativa pelos preços (base `precos`)

Recalibrada em 03/12 (CUS-02; proposta da Viga, `Working/viga-estimativa.md`, E1 a E5, aprovada pelo Maestro).

**O perfil.** `orcamento_padrao.perfil_estimativa` em `precos_modelos.json` traz as chamadas da pergunta típica da régua
sintética (`testes/linha_de_base.py`, perfil `sem_recusa`, gravado em `testes/linha_de_base.json`): 27 chamadas. A primeira
é a do classificador de escopo (as travas da conversa, antes da rodada), com modelo próprio e só entrada sem cache; as outras
26 têm etapa, tokens lidos do cache, gravados e de saída com o raciocínio suposto. `python testes/perfil_estimativa.py` o
refaz do esperado gravado, quando a régua muda; um teste confere que o perfil é igual à régua.

**A conta** (`custo.faixa_por_precos`):
- cada chamada vai pelos preços do modelo da sua etapa (o da conversa, ou o da etapa que usa outro), na faixa do próprio
  prompt nos modelos de duas faixas (Haiku acima de 100 mil tokens, GPT Sol acima de 272 mil);
- a primeira chamada depois de trocar de modelo não lê nada do cache e grava tudo o que manda; a primeira de uma retomada
  também (o cache da parada expirou);
- a gravação conta pela validade mais curta que o modelo lista (5 minutos na Anthropic, 30 na OpenAI);
- o **mínimo** da faixa é essa soma; o **máximo**, ela vezes `margem_estimativa` (padrão 2,0, em `orcamento_padrao`,
  configurável em `configuracao.json`): uma margem de segurança sobre a régua, que não mede o tokenizador de verdade
  nem quantas chamadas o modelo faz, conferida fora do repositório. Nenhum número de rodada paga entra no git (P82 b).

Na régua do item 13 (com o classificador), ao câmbio de 5,50: Sonnet 5.5 em tudo, R$ 5,62 a 11,25; Haiku 5.5 em tudo,
R$ 0,93 a 1,86; Haiku com a síntese no Sonnet, R$ 3,00 a 6,00; GPT Sol, R$ 5,62 a 11,25 (o classificador vai sempre no
seu modelo; nenhuma chamada da régua passa de 272 mil tokens). O fator de tokens
do Haiku que a régua supõe (+30%) não entra: a fonte pública compara cada modelo com o antecessor, não o Haiku com o
Sonnet 5.5; a diferença, se houver, fica dentro da margem.

**A retomada** (`retomar: true`): só as etapas que faltam, sempre pelos preços (o histórico tem análises inteiras). Uma
etapa que o perfil não conhece (a comparação da continuidade) conta a pergunta inteira, um teto.

**O histórico** (base `historico`): entra a análise concluída em que cada chamada com preço rodou no modelo que esta
pergunta usaria na mesma etapa; um registro sem etapa (de antes do modelo por etapa) só vale para uma pergunta com um
modelo só. A chamada estimada (P94) fica fora.

**Sem o perfil** (`orcamento.perfil_estimativa: null` em `configuracao.json`), volta a conta de antes: de `estimativa_minima_tokens`
(sem cache) a `estimativa_tipica_tokens` (`{"entrada": 600000, "fracao_cache": 0.9, "saida": 8000}`, medida antes do
MESA.md em `docs/VERIFICACAO.md` l. 20, 35 e 51), R$ 1,10 a 1,40 no Sonnet 5.5. Nos modelos de duas faixas essa conta vai
pela faixa alta (P101 c): R$ 1,98 a 2,57 no GPT Sol. A estimativa mínima da recusa antes de começar
(`custo.conferir_antes`) é sempre a de `estimativa_minima_tokens`: R$ 1,10 no Sonnet 5.5, R$ 1,98 no GPT Sol.
