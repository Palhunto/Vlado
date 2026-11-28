# Contrato das rotas de LAI (para a tela do Lume)

Seis operações `POST /api/<operação>`, em `scripts/rotas_lai.py`; as regras estão em `scripts/lai.py` (o motor de prazos, puro) e em `scripts/lai_registro.py` (o pedido e a linha do tempo). Sem modelo, sem rede, nada é enviado: o Vlado calcula e avisa, nunca protocola nem conclui que o órgão errou. Papéis na matriz: seção 5.12 de `CONTRATO_CONTAS.md`.

| Operação | Papéis | Faz | Toca em `casos/` |
|---|---|---|---|
| `lai-perfis` | dono, editor, repórter, leitor | perfis de prazos conferidos, "ver as regras" e a tabela de feriados | não |
| `lai-calcular` | idem | prévia do cálculo com o que o formulário já tem; não grava | não |
| `lai-listar` | idem | pedidos da apuração (cartões leves) e o contador | lê |
| `lai-detalhe` | idem | um pedido completo | lê |
| `lai-criar` | dono, editor, repórter | grava o protocolo (primeiro evento) | grava |
| `lai-evento` | dono, editor, repórter | grava um registro novo no pedido (imutável) | grava |

Todas levam `caso` (id da apuração). Leitor e convidado ficam de fora da escrita (403); o convidado não alcança nenhuma das seis. Fora do alcance da conta, a recusa é a de "apuração indisponível" (404), igual à de um id que não existe. Erro de formulário: HTTP 400 com `{"erro": "<frase para mostrar>"}`; a frase já é para o repórter, sem jargão.

## Corpos

**`lai-perfis`**: `{caso}`. Resposta: `perfis[]` (`id`, `versao`, `sha256`, `ente`, `instancias[]`, `normas[]`, `regras[]`, `contagem`, `conferido_em`, `origem_da_conferencia`), `feriados` (`nacionais`, `pontos_facultativos_federais`, por ano) e `poderes_sem_perfil_padrao` (legislativo, judiciário, Ministério Público, tribunal de contas: a LAI, art. 18, deixa cada um regular os seus recursos). Cada item de `regras[]` traz `campo`, `dias`, `norma`, `artigo`, `url`, `conferida_em`: é o "Ver as regras".

**`lai-calcular`**: `{caso, esfera, poder, uf?, municipio?, orgao?, data?, hora?, fuso?, prazos_informados?, autor?}`. Resposta: `estado` (`calculado` | `incompleto` | `sem_perfil` | `pendente`), `perfil` (id, versão, `conferido`, `informado_por`, `sha256`; `null` sem perfil), `ente`, e `calculo` (`d0`, `movido`, `motivo`, `texto_da_data_base`, `resposta.inicial` e `.prorrogado` com `data`/`bruta`/`dias`/`ajustado`/`motivo_do_ajuste`/`nome_do_dia`/`norma`, `reclamacao_por_omissao` com `abre`, `abre_util?`, `fecha`, `autoridade`, e `avisos[]`). `incompleto`: falta a data (`falta: ["data"]`). `sem_perfil`: ente sem perfil conferido; `poder_sem_perfil_padrao` diz se é um dos poderes do art. 18. Ente com perfil conferido recusa `prazos_informados`.

**`lai-criar`**: `{caso, requisicao_id (32 hex, gerado pela tela), diligencia_id, esfera, poder, uf?, municipio?, orgao, data, hora, fuso, canal, canal_outro?, identidade_preservada?, numero?, prazos_informados?, observacao?, ocorrido_em?, anexos?}`. `hora` e `fuso` são obrigatórios (o corte das 19h depende deles). O pedido nasce ligado ao cartão de diligência do tipo "Pedido via LAI"; o mesmo cartão devolve o pedido que já existe (`existente: true`). Campo fora desta lista (`autor` só no modo local; a conta da sessão assina), inclusive `reencaminhado`, `veio_de` e `sem_hora`, é recusado: a marca de pedido reencaminhado só nasce do evento `reencaminhamento`.

**`lai-evento`**: `{caso, id, requisicao_id, anterior_sha256, tipo, dados, observacao?}`. `anterior_sha256` é o `sha256` do pedido que a tela leu: se outra pessoa registrou antes, a resposta é 400 "O pedido mudou. Atualize antes de registrar; seu formulário foi preservado." (a tela guarda o formulário). Reenviar o mesmo `requisicao_id` devolve o pedido sem duplicar. Tipos e `dados`: `prorrogacao` (`comunicada_em`, `justificativa` bool), `resposta` (`resposta`: concedida|parcial|negada|nao_possui|reencaminhada; `motivo` só se negada; `ciencia_em?`), `reclamacao` (`apresentada_em`, `hora?`, `fuso?`), `recurso` (`instancia`, `apresentado_em`, `hora?`, `fuso?`, `recebido_em?`, `autuada_em?`), `decisao` (`instancia` ou `reclamacao`, `resultado`, `ciencia_em?`), `reencaminhamento` (`novo_orgao`, `recebido_em`, `hora?`, `fuso?`; cria o pedido novo, `novo_pedido` na resposta), `cumprimento` (`em`, `entregue`), `suspensao` (`inicio`, `fim?`, `fonte` {`norma`, `artigo?`, `url` https}: a fonte é obrigatória), `ciencia` (`alvo`, `ciencia_em`), `dia_sem_expediente` (`data`, `tipo_de_dia`, `hora?`, `fonte`), `dia_com_expediente` (`data`, `fonte`), `dia_sem_expediente_retirado` (`alvo`, `motivo`), `correcao` (`corrige` = sequência do registro, `motivo`, `dados`; no protocolo só órgão, data, hora, fuso, número, canal e identidade). O que o menu "Registrar evento" mostra vem pronto em `eventos_disponiveis[]` (`tipo`, `disponivel`, `razao` quando não, `instancia?`, `a_partir_de?`).

Datas em `AAAA-MM-DD` entre 2000 e 2100 (fora disso é erro de formulário), hora `HH:MM`.

## O pedido (`lai-criar`, `lai-evento`, `lai-detalhe`)

`id`, `diligencia_id`, `ente`, `orgao`, `protocolo` {data, hora, fuso, numero, canal}, `registrado_por`, `situacao`, `selo` (`encerrado` | `sem_calculo` | `vencido` | `vence` | `falta_ciencia` | `em_dia` | `sem_prazo`; `situacao`: `encerrado` | `sem_calculo` | `pendente` | `suspenso` | `em_recurso` | `respondido` | `aguardando_resposta`), `proximo_prazo` {`etapa`, `nome`, `data`, `norma`, `estado`, `dias`, `segunda_data?` (com prorrogação)}, `perfil` {…, `conferido`, `informado_por`}, `avisos[]`, `sha256`, `linha_do_tempo[]` (cada registro com `dados` originais e `dados_efetivos` depois das correções, `substituido_por`, `retirado_por`), `prazos_calculados[]` (item "prazo calculado": `como_contado` com a conta passo a passo), `eventos_disponiveis[]`, `dias_sem_expediente[]`, `cadeia`. `lai-evento` acrescenta `mudancas_de_prazo[]` (`prazo`, `de`, `para`): o que mudou nas datas por causa do registro; é o texto "o prazo de X mudou de A para B". Corrigir a hora do protocolo recalcula D0, a resposta e a janela da reclamação (testado); nada é guardado, tudo é derivado a cada leitura.

`lai-listar`: `pedidos[]` (o mesmo cartão sem a linha do tempo), `total`, `resumo` {`vencem` (terminam em até 5 dias), `vencidos`} para o contador.

## O que mudou nesta entrega e a tela precisa tratar

- **Aviso com a marca do prazo informado**: aviso de prazo calculado com os prazos que a pessoa informou traz `informado_pela_pessoa: "<nome>"` e o texto termina em "(Pelos prazos que <nome> informou, não conferidos pelo Vlado.)". A fonte desses prazos leva `informada_em`, nunca `conferida_em`.
- **Suspensão sem data de fim**: já não esconde o pedido todo. O prazo que termina antes do início da suspensão aparece normal (hoje antes ou depois do início); só a etapa que atravessa o início fica sem data. Aviso `prazos_suspensos` (texto diferente se a suspensão ainda não começou). Etapa de recurso nessa situação: `estado: "prazo_suspenso"` (sem `fecha`); resposta prorrogada que atravessa: `prorrogado_sem_data: {suspensa_desde}` e sem `vencimento_prorrogado`; `eventos_disponiveis` da reclamação sem janela: `razao: "janela_sem_data_por_suspensao"`.
- **Vencimento que cai em dia sem expediente** passa ao próximo dia útil que não esteja suspenso; quando pulou dias suspensos o prazo traz `ajustado_por_suspensao: true` (o `motivo_do_ajuste` segue o do dia bruto).
- **Quarta-Feira de Cinzas**: `nota_do_dia` vem no prazo que termina nela, também quando chegou lá vindo do Carnaval.
- **Dia do Servidor**: 30/10/2026 (Portaria MGI 8.821/2026, DOU de 27/10/2026), fonte oficial na tabela.
- **Reclamação por omissão**: `abre` é o 30º dia; quando cai em dia sem expediente `abre_util` traz o primeiro dia útil dali (a tela mostra "a partir de 04/01"); o fecho não muda.

## Para a tela não fazer

Não calcular prazo nem feriado no navegador; não afirmar que o órgão descumpriu a lei (o texto dos avisos já diz "o prazo de X, previsto em Y, venceu sem resposta registrada"); não esconder `norma`/`artigo`/`url` ("Ver as regras" mostra); não tratar `selo`/`situacao` como texto livre: são códigos.
