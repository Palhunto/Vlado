# Inferência pela API do provedor na Mesa de apuração

Atualizado em 20/11/2026. Perguntas e complementos enviados pela Mesa usam a API do provedor configurado: Anthropic ou OpenAI. A integração anterior, com `codex app-server` e login ChatGPT, foi removida. As seis etapas obrigatórias e a publicação verificada dos achados seguem o [fluxo automático](FLUXO_AUTOMATICO_CODEX.md). O histórico da adaptação está em [MIGRACAO.md](MIGRACAO.md).

## Estado da verificação

- Os testes automatizados (`testes/test_inferencia_api.py`, `testes/test_provedores_api.py` e a suíte `unittest`) usam provedores roteirizados e clientes SDK simulados.
- **Chamadas reais registradas:** três ensaios concluídos e uma tentativa interrompida, também cobrada, com o provedor OpenAI (13/11 e 15/11/2026), descritos em [VERIFICACAO.md](VERIFICACAO.md) com tokens e custo estimado (tempo em dois deles).
- **Não verificado em execução real:** para o provedor Anthropic, que é o padrão, não há execução registrada com chave real; também não foram verificados limites de cobrança do provedor nem a recuperação após queda durante uma inferência.
- `testes/qa_fluxo_real.py` é o teste real opcional. Consome créditos do provedor configurado:

```powershell
python testes/qa_fluxo_real.py --saida-base docs/qa_fluxo_automatico --complemento
```

- Os scripts de navegador de `testes/` (por exemplo `testes/qa_codex.py`) foram atualizados, mas não foram executados.

## Módulos

| Arquivo | Função |
| --- | --- |
| `scripts/inferencia_api.py` | `ServidorAPI`: adaptador com o mesmo contrato de chamada, envio e notificações que a classe `Conversas` de `codex_apuracao.py` já usava. Lê a configuração com `ler_inferencia`; `seguro()` redige chaves; grava o histórico em `conversas/<id>/api_historico.json`, sem imagens. |
| `scripts/provedor_anthropic.py` | Anthropic Messages API, com streaming, `tool_use`/`tool_result` e cache de prompt pelo `cache_control` de nível superior. |
| `scripts/provedor_openai.py` | OpenAI Responses API, sem estado (`store=False`), com streaming, `function_call`/`function_call_output` e itens de raciocínio criptografados reenviados. |
| `scripts/codex_apuracao.py` | Conversas, eventos e a ferramenta `consultar_acervo`, delimitada ao corpus da rodada. |
| `scripts/fluxo_codex.py` | Controle das seis etapas, validação e publicação dos registros. |

Limites do adaptador: no máximo 60 passos do provedor por etapa; espera de até 300 s por chamada de ferramenta; a interrupção fecha as chamadas de ferramenta pendentes.

**Nomes mantidos por compatibilidade com rodadas existentes:** operações HTTP com prefixo `codex-` (`codex-status`, `codex-perguntar`, …), módulos `codex_apuracao.py` e `fluxo_codex.py`, e artefatos `codex_execucao.json`, `codex_fluxo_estado.json` e `codex_mensagem_*.md`. Esses nomes não indicam uso do Codex.

## Configuração

Em `configuracao.json`:

| Chave | Valor |
| --- | --- |
| `"inferência"` | `"api_do_provedor"` |
| `"provedor"` | `"anthropic"` (padrão do arquivo) ou `"openai"` |
| `"modelo_preferido"` | `null`, para o padrão do provedor (Anthropic: `claude-sonnet-5-5`; OpenAI: `gpt-6.1-sol`), ou o nome explícito de um modelo |
| `"max_tokens_saida"` | `64000` (inteiro positivo): o teto de saída de cada chamada, com o pensamento do modelo dentro dele. O provedor cobra os tokens escritos, não o teto. Uma instalação Windows anterior guarda `16000` no arquivo do usuário, porque o instalador não o reescreve. Com um valor abaixo de `64000`, a chamada cortada sai de novo uma vez, sozinha, com `64000`, nos modelos de `inferencia_api.SAIDA_MAXIMA`. Com `64000` ou mais, não há repetição: o jornalista lê que a resposta foi cortada e pode usar «Tentar novamente». Quem administra pode trocar o valor para `64000`. Um modelo da OpenAI fora de `precos_modelos.json` cuja saída máxima seja menor que `64000` tem o pedido recusado pelo provedor; para ele, ponha em `max_tokens_saida` a saída máxima do modelo |
| `"janela_por_etapa"` | `false` (padrão) ou `true`. Com `true`, cada grupo de etapas manda ao modelo só os próprios turnos, não o histórico inteiro da conversa: inventário e plano; busca; geração inicial; revisão; síntese; comparação. Cada etapa recebe no próprio pedido os dados das anteriores (achados, evidências, referências e vínculos); o 1º pedido da busca traz o texto do plano (até 6 mil caracteres), e o da geração, o da revisão e o da síntese, o relatório da busca (até 12 mil). O 1º pedido da geração traz também a lista das leituras da rodada (até 100, cada uma com o documento: a passagem com a referência, a página, as linhas e o começo do texto; a imagem e o texto só com os argumentos que os reabrem, sem a referência, que o `ler` recusa), e a geração reabre o que cita, como a revisão reabre as fontes. A frase da lista diz que se cita a passagem relida com `ler` e a imagem reaberta, e que o texto reaberto só serve para ver; o histórico inteiro continua no disco. Uma pergunta nova na mesma conversa começa sem os turnos das anteriores: o 1º pedido de cada grupo traz só o texto delas (as 5 últimas, até 300 caracteres cada), sem as respostas, como contexto e não evidência. Só nas rodadas com o `prompts/MESA.md` |
| `"trecho_da_busca"` | `null` (padrão) ou um inteiro de `100` a `2000`. Cada resultado de `buscar` leva ao modelo o número, a referência, o documento e os localizadores, e só esse tanto de caracteres do trecho, ao redor do primeiro termo da consulta; o texto inteiro vem por `ler`. A tela, o registro da rodada e as conferências guardam o resultado inteiro |
| `"poda_por_etapa"` | `null` (padrão) ou `{"gatilho": 80000, "manter": 3}`: o gatilho em tokens do prompt, de `10000` a `1000000`, e as últimas chamadas cujos resultados ficam inteiros, de `1` a `20`. Exige `"janela_por_etapa": true`. Nas janelas da busca e da revisão, quando o prompt que vai sair passa do gatilho, cada resultado de `buscar`, `ler` e `texto` pedido antes das últimas `manter` chamadas vira uma linha: a da passagem, com a referência e os argumentos que a reabrem antes de citá-la; a do texto, com os argumentos que o reabrem para ver e a frase da evidência textual (o texto não se cita: busca-se e lê-se a passagem no índice), sem a referência; a da busca, «busque de novo». Saem todos de uma vez, e nada mais muda até o prompt passar do gatilho de novo, para o começo do pedido seguir igual (o cache do provedor). O resultado da última chamada, que o modelo ainda não viu, nunca sai, nem o que tem imagem (as imagens seguem a regra de sempre). O gatilho mede o prompt da chamada anterior, crescido pelos caracteres que entraram depois dela. Teto, só na janela da busca: se, depois disso, o prompt que vai sair ainda passa de 90 mil tokens (ou do gatilho, se ele for maior), saem também, todos de uma vez, os resultados que o modelo já viu das últimas `manter` chamadas, para uma rajada de resultados (várias buscas de uma vez) não levar várias chamadas para a faixa de preço mais alta do provedor (tirar só parte deles regravava no cache a parte que ficava). Os da última chamada e o que tem imagem ficam. Na revisão não há teto: tirar dela uma leitura protegida antes do `guardar` trazia a recusa do reabrir e a mesma leitura de novo. Na revisão, a leitura podada deixa de contar como reaberta: o `guardar` recusa com a frase de sempre (reabrir as fontes vinculadas), e a linha que ficou no lugar diz como reabrir. Uma leitura ainda inteira da mesma referência basta. Toda leitura da revisão diz a referência que leu. Depois da primeira recusa por fonte não reaberta (`RecusaDoReabrir`, reconhecida pela classe e não pela frase), a leitura mais recente de cada fonte de que a entrega recusada depende (`referencias_da_entrega`: vinculadas e evidências novas da revisão, abertas ou não na hora da recusa) fica inteira até o fim do turno (sai só a cópia mais antiga de uma fonte relida, e a leitura de uma fonte que nenhuma recusa do turno pede sai como as outras): a fonte relida depois da recusa não sai mais, e a recusa não volta por ela. Antes dessa recusa, e num turno seguinte da mesma janela (outra tentativa, «Tentar novamente», a retomada, que podem recomeçar a conta), essas leituras são podadas como as outras. O pedido, a lista dessas referências, fica no histórico com a recusa, e o servidor o lê das mensagens a cada disparo. A linha da entrega retirada só leva a `etapa` quando ela é um dos valores que o esquema da ferramenta aceita. No mesmo disparo, os argumentos de cada `guardar` recusado da janela, menos o mais recente (o rascunho que o modelo corrige), viram uma linha que diz que a entrega foi retirada; o motivo segue no resultado da recusa, e o `guardar` aceito não muda |
| `"versao"` | versão da release, igual à do instalador e à da imagem Docker nos arquivos do repositório. No Windows, o arquivo do usuário só é criado na primeira instalação e não é reescrito na atualização |
| `"esforco_por_etapa"` | `{}` (padrão) ou um objeto com etapas de `inventario`, `plano`, `busca`, `geracao_inicial`, `revisao` e `sintese`. Cada etapa leva um nível (`low`, `medium`, `high`, `xhigh` ou `max`) para as duas tentativas, uma lista de dois (tentativa 1 e tentativa 2; `null` deixa o padrão do modelo) ou `null`. Vai como `output_config.effort` no pedido da etapa; sem ele, o padrão do modelo (`medium` no Claude Haiku 5.5). Exemplo do A/B: `{"revisao": ["low", "medium"]}`. Só vale em `configuracao.json` e só com a Anthropic (com a OpenAI fica sem efeito, também quando a Mesa troca o provedor no meio de uma pergunta); a conversa nova o congela, e a rodada o registra em `saidas/codex_execucao.json`. Trocar o esforço entre chamadas invalida o cache das mensagens, e a troca acontece ao entrar na etapa que tem esforço próprio, ao sair dela e entre as tentativas; com a janela por grupo de etapas, só o histórico do grupo é regravado. Por isso a chave exige `"janela_por_etapa": true`, com qualquer provedor: sem a janela, cada troca regravaria no cache o histórico inteiro da conversa, e a configuração é recusada |

Valores inválidos falham com erro claro antes de qualquer chamada ao modelo.

- A conversa mantém o modelo registrado; os complementos usam esse mesmo modelo.
- Trocar `"provedor"` exige uma conversa nova. Retomar uma conversa criada com outro provedor falha com mensagem clara.
- A configuração de cada rodada fica congelada no snapshot.
- `janela_por_etapa`, `trecho_da_busca` e `poda_por_etapa` mantêm o prompt abaixo dos 100 mil tokens, a partir dos quais o Claude Haiku 5.5 cobra a faixa alta. Só valem em `configuracao.json` (a escolha da Mesa não as muda), e uma conversa nova congela as três, como congela o modelo: a conversa já aberta segue como começou. A rodada as registra em `saidas/codex_execucao.json` (`contexto`).

## Chaves de API

- **Pela Mesa:** em **Perguntar à IA › Conexão e opções**, escolha o provedor e o modelo (opcional), cole a chave e salve. A escolha de provedor/modelo vai para `ajustes/inferencia.json` (sobrepõe `configuracao.json` sem alterá-lo); a chave vai para `segredos/chaves.json`, ou para o caminho em `VLADO_SEGREDOS`. As duas pastas ficam fora do git. O navegador só recebe se há chave, sua origem e os 4 últimos caracteres. No modo piloto, só administradores alteram provedor e chave.
- **Pelo ambiente:** `ANTHROPIC_API_KEY` ou `OPENAI_API_KEY` no processo do servidor têm prioridade sobre a chave salva.
- Nunca vão para configuração versionada, navegador, eventos, logs, histórico ou git; `seguro()` apaga das mensagens os valores conhecidos. Backups (`scripts/backup.py`) só incluem chaves com `--incluir-segredos`.
- Para usar a variável de ambiente, defina-a antes de abrir a Mesa. Com **Abrir mesa.vbs**, ela precisa estar disponível ao Windows (variável de usuário ou de sistema); com **Iniciar pesquisa.cmd**, basta estar definida no terminal que o inicia. Reinicie o servidor se ele já estava aberto.
- Sem chave utilizável (nem no ambiente, nem salva pela Mesa), a pergunta é recusada com "Chave de API ausente…" e a Mesa mostra **Chave de API ausente no servidor**.
- Com a chave presente, a área de conversa mostra **Conectado à API · \<Provedor\> · \<modelo\> · \<origem da chave\>**. A origem é **chave do ambiente do servidor** ou **chave salva na Mesa** para quem opera a Mesa local e para o dono; onde há contas, os outros papéis leem só **chave do servidor**; no modo piloto, **chave da redação** (a chave própria, colada pela Mesa) ou **chave do serviço** (sem dizer como o operador a guarda). A operação `codex-status` responde pela chave que a pergunta de quem está na tela usaria (no piloto, a da redação dela antes da do serviço) e devolve só a presença (`autenticado`) e a origem (`origem_chave`: `ambiente`, `salva`, `servidor`, `redacao`, `servico` ou nulo): nunca a chave, nem os 4 últimos caracteres.
- `scripts/ambiente.py` informa apenas se cada chave está definida (verdadeiro ou falso) e se os SDKs estão disponíveis. O estado "pronto" exige os dois SDKs.
- A cobrança é feita pelo provedor, por uso. Não há assinatura ChatGPT nem login.

## Uso

1. Defina a chave no ambiente e escolha `"provedor"` e `"modelo_preferido"` em `configuracao.json`.
2. Abra a Mesa com **Abrir mesa.vbs** ou **Iniciar pesquisa.cmd**.
3. Em **Conversa com os documentos**, confira a conexão em **Verificar conexão**, dentro de **Conexão e opções**.
4. Escolha a apuração em **Escolher apuração e conversa** (ou **Nova conversa**), confira o inventário e envie a pergunta. O cadastro dos documentos deve ocorrer antes; ver [cadastro](CADASTRO_DOCUMENTOS.md).
5. Acompanhe as etapas, mensagens, ferramentas e o evento **uso** na lista de atividades.
6. Envie complementos na mesma conversa. Cada pergunta cria uma rodada nova.
7. **Cancelar execução** interrompe a etapa em curso e fecha as chamadas de ferramenta pendentes. **Encerrar serviço** encerra o servidor e interrompe as execuções ativas.

## Uso de tokens e registros

- Cada chamada ao provedor grava `saidas/api_uso_NNNN.json` na rodada.
- A lista de atividades recebe um evento `uso`.
- `saidas/codex_execucao.json` inclui `uso_tokens` e `modelos_informados` (nomes informados pelo provedor).
- `conversas/<id>/conversa.json`: vínculo ao caso, rodadas, modelo e estado.
- `conversas/<id>/eventos.jsonl`: histórico de perguntas, atualizações e fontes, sem tokens.
- `conversas/<id>/api_historico.json`: histórico enviado ao provedor, sem imagens.
- `saidas/codex_ferramenta_*.json`, `saidas/codex_mensagem_*.md`, `saidas/codex_<etapa>_<id>.md` e `saidas/codex_fluxo_estado.json`: mesmos registros de antes.

## Dependências

`requirements.txt` fixa `anthropic==2.8.0` e `openai==3.50.0`, além de `pypdf` para o cadastro. `scripts/preparar_notebook.py` orienta a definir a chave no ambiente antes de abrir a Mesa.

## Ferramentas e segurança

- O modelo alcança os documentos somente pela ferramenta `consultar_acervo`. Não há ferramentas de shell, de arquivos ou de rede.
- Consultas aceitam apenas IDs documentais do manifesto congelado; caminhos e SQL fornecidos pelo modelo são recusados.
- O conteúdo dos documentos é dado não confiável. Regras técnicas e prompts reduzem, mas não garantem, proteção contra injeção de instruções pelos documentos.
- O processamento é online, no provedor. Não foi configurada nenhuma garantia adicional de retenção ou tratamento de dados.
- O token de sessão do servidor local protege as requisições da Mesa; não é credencial de provedor.

## Removido nesta migração

- `scripts/codex_rpc.py` e `testes/qa_mcp_codex.py`.
- Login ChatGPT: botões de login, rota `/codex-login/browser`, operações `codex-login` e `codex-cancelar-login`.
- Verificação do perfil de permissões do Codex.
- Pedidos de aprovação: a tela e a operação `codex-aprovacao`. Solicitações desconhecidas do servidor são recusadas com um evento `aviso`.

## Recuperação do acompanhamento e rascunhos

Se a leitura dos eventos falhar, **Reconectar acompanhamento** volta a observar a mesma conversa a partir do cursor já recebido, sem reenviar a pergunta, criar rodada ou reiniciar a execução. **Cancelar execução** permanece disponível. Durante a reconexão, o envio de perguntas fica bloqueado até a interface recuperar o estado do backend. Isso recupera o acompanhamento HTTP; não retoma automaticamente uma etapa interrompida por queda do backend.

Um envio em andamento ou já aceito não é reabilitado pelo próximo lote de eventos; falhas de resposta permitem tentar novamente.

O campo de pergunta mantém rascunhos separados para cada par apuração/conversa, incluindo uma entrada própria para **Nova conversa** em cada apuração. O destino aparece junto ao campo. Trocar de área ou contexto não descarta esses textos; um envio confirmado limpa apenas o rascunho enviado, e uma falha de envio preserva o texto. Prévia de observações, caderno ou diligências recupera o rascunho do destino antes de sugerir uma pergunta.

O texto da pergunta é guardado enquanto a pessoa digita (`interface/continuidade.js`): primeiro no navegador (`localStorage`, a cada tecla), depois no servidor (`POST /api/rascunhos-*`, após uma pausa curta, e de imediato ao sair da aba ou da página), sem escrita no corpus nem nos registros da apuração. Chave de API, senha e token nunca entram no rascunho. Ao reabrir o destino, a interface oferece «Restaurar» o rascunho que não foi enviado.

Ao fechar ou recarregar, a interface só pede a confirmação nativa do navegador (`beforeunload`) quando há texto de pergunta que o navegador **não** guardou: quando a cópia local não pôde ser gravada (armazenamento recusado, ou texto com algo parecido com uma chave), quando há uma oferta de restaurar ainda aberta, ou quando não há o guardador de rascunhos. Com o texto guardado, fechar, recarregar ou abrir outro endereço (`?area=conversa&caso=<id>`) não é interrompido, e o rascunho volta ao reabrir o destino, também o escrito com a Mesa sem responder (rede caída, reinício ou erro) num destino de onde uma pergunta já saiu: a cópia que não conhecia a versão do servidor (0) não é tratada como mais velha que o descarte da pergunta enviada, e a escrita depois do descarte também volta (uma pergunta nova escrita aqui depois de a anterior sair por outro aparelho); só a que conhecia uma versão anterior a ele e foi escrita antes dele não volta, porque é a pergunta que já saiu. A hora da cópia é a do navegador e a do descarte é a do servidor; com uma delas ilegível, a cópia é tomada como a mais velha. (Antes, qualquer texto de pergunta pedia a confirmação, e o navegador a cancelava quando a página era aberta por endereço: o endereço direto parecia não funcionar e a pergunta ficava na apuração anterior.) O Caderno tem a própria proteção: uma nota com alterações não salvas, ou um salvamento em curso, ainda pede a confirmação. Esta proteção depende das condições do navegador para `beforeunload`.

## Corpus e registros de consulta

O backend entrega ao modelo apenas o corpus congelado da rodada. A ferramenta `consultar_acervo` oferece cobertura, busca, contexto, leitura textual delimitada, imagem ou página de PDF e salvamento de etapas. Conteúdo de fontes chega como resultado de ferramenta, tratado como dado não confiável.

Com `trecho_da_busca`, cada busca traz no máximo 20 resultados: o pedido de 21 a 50 é atendido com 20, e o resultado diz isso e, quando há mais, o `deslocamento` da página seguinte (fora de 1 a 50, a recusa é a de sempre). O índice é chamado com o que é atendido, e o log da consulta guarda isso; o registro da ferramenta guarda também o limite pedido.

Um complemento precisa buscar e ler a passagem na sua própria rodada antes de citá-la. Os logs SQL originais mantêm a identidade nativa; os registros da ferramenta preservam a referência da rodada e a identidade nativa (`referencia_sqlite`). Complementos retêm o contexto anterior da conversa; isso é registrado como limitação experimental.

Uma queda do servidor preserva os eventos e marca a execução como interrompida ao recuperar. Retomar usa o histórico salvo da conversa vinculada; não usa conversas de outros casos. Se o provedor configurado mudou, a retomada falha com mensagem clara. O uso simultâneo de dois servidores sobre a mesma pasta não é suportado para editar a mesma conversa; use uma única instância.

## Limites e pendências

- Retomada após queda do servidor no meio de uma etapa: não verificada nesta migração.
- Custos, limites de cobrança, chave inválida ou expirada e erros reais do provedor: não verificados em execução real.
- O OCR é local (cadastro), não passa pela API; a leitura visual de PDF depende de dependência opcional.
- DOCX e XLSX continuam sem adaptador próprio neste fluxo.
- Os resultados registrados em 06/11/2026 para a integração anterior, com `codex app-server`, não se aplicam ao código atual.
- Não há tela de aprovação de permissões nem ampliação de acesso pela interface.

Comandos de verificação de manutenção:

```powershell
python scripts/montar_fluxo.py --check
python scripts/verificar_projeto.py
python -m unittest discover -s testes -v
```
