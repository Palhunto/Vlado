# Contrato do servidor do dossiê de verificação (para a tela do Lume)

Requisitos da Lupa (`07-dossie-verificacao.md`, R-DOS-1 a 11) e desenho em `docs/design/componentes.md#dossie`. Este arquivo cresce a cada entrega do servidor (D1 a D5) e diz, rota por rota, o que a tela manda e o que recebe. Nenhuma rota chama modelo ou rede; toda rota resolve pelo `caso`; as matrizes estão na seção 5.12 do `CONTRATO_CONTAS.md`. Erro de formulário: HTTP 400 com `{"erro": "<frase para mostrar>"}`.

## D1(b) A matéria como foi publicada (R-DOS-2): `scripts/publicacao.py`, `scripts/rotas_dossie.py`

| Operação | Papéis | O que faz |
|---|---|---|
| `publicacao-listar` | dono, editor, repórter, leitor | publicações da apuração, em cartões leves (sem o texto nem os vínculos) |
| `publicacao-ver` | idem | uma publicação inteira |
| `publicacao-registrar` | dono, editor, repórter | guarda o texto publicado e liga cada afirmação ao trecho |
| `publicacao-corrigir` | dono, editor, repórter | registra uma correção publicada depois |

**`publicacao-registrar`**: `{caso, requisicao_id (32 hex), autor?, texto_id, titulo, veiculo, autores[1..10], url (http/https), publicado_em: {data, hora, fuso}, texto}`. `texto_id` é o texto da matéria na conferência (`redacao-listar`); `texto` é o texto final como saiu (colado pela pessoa, até 50.000 caracteres; CRLF vale como LF). A hora é obrigatória (o prazo de 60 dias do direito de resposta parte dela). Só uma publicação por texto: a segunda é recusada ("registre a correção"). Repetir a mesma tentativa devolve a mesma. A captura da página publicada **não** é feita aqui: só a pedido do jornalista (`AGENTS.md`).

**Resposta** (`publicacao-registrar`, `-corrigir`, `-ver`): `id`, `sha256` (do registro, vai em `anterior_sha256` da correção), `texto_id`, `titulo`, `veiculo`, `autores`, `url`, `publicado_em` {`data`, `hora`, `fuso`, `utc`}, `texto_sha256` (SHA-256 do texto guardado, tirado no registro), `texto`, `versao_mesa` (a versão do texto da Mesa em que foi registrado), `vinculos[]`, `fora_da_publicacao[]`, `correcoes[]`, `afirmacoes_ligadas`, `afirmacoes_fora_da_publicacao`, `alteradas`, `registrada_por`, `registrada_em_utc`, `texto_da_mesa` {`versao_atual`, `mudou_desde_o_registro`}, `aviso`. A lista traz os mesmos campos sem `texto`, `vinculos` e `fora_da_publicacao`, mais `total` e `divergentes[]` (registro ilegível, isolado).

- **`vinculos[]`** (na ordem do texto): `afirmacao_id`, `identificador` (`AF-<apuração>-<nº>`), `estado` (`identica`: a mesma frase, sem contar acento, caixa e espaços; `alterada`: parecida, a partir de 0,85, que a pessoa confere), `semelhanca`, `trecho` (a frase publicada), `inicio` e `fim` (posição em `texto`), `paragrafo` (1 = primeiro parágrafo; cada linha é um parágrafo).
- **`fora_da_publicacao[]`**: afirmações da Mesa que não aparecem no texto publicado (`afirmacao_id`, `identificador`, `texto`). Saem do dossiê e ficam no caso.
- A publicação fica ligada às afirmações da versão do texto em que foi registrada (`versao_mesa`); se o texto da Mesa mudou depois, `texto_da_mesa.mudou_desde_o_registro` avisa.

**`publicacao-corrigir`**: `{caso, requisicao_id, autor?, id, anterior_sha256, em: {data, hora, fuso}, o_que_mudou (até 1000), afirmacoes? (identificadores AF-… atingidos), texto? (o texto corrigido)}`. É um registro novo: `correcoes[]` ganha `{em, o_que_mudou, afirmacoes, texto_sha256 | null, registrada_por, registrada_em_utc}`; com `texto`, o texto, o hash e os vínculos passam a ser os do corrigido, e o texto anterior continua no histórico. Se outra pessoa corrigiu antes: 400 "O registro mudou…" e a tela preserva o formulário.

## D1(c) O que cada afirmação diz de si (R-DOS-3): `redacao-classificar`, `redacao-justificar`

Ver a seção 5.12 do `CONTRATO_CONTAS.md`: `redacao-classificar` (dono, repórter) registra o tipo de enunciado (`fato_documentado`, `alegacao_atribuida` com `atribuicao`, `inferencia`, `calculo` com `calculo`, `opiniao`); `redacao-justificar` (dono, editor) registra a justificativa de uma afirmação sem documento (`fonte_protegida`, `fato_notorio`, `opiniao`, `entrevista_gravada_sob_guarda`, com motivo obrigatório). `redacao-conferir` traz por afirmação `identificador`, `enunciado`, `justificativa` (cada um com `marca`: quem e quando) e `faltam_no_enunciado`; no `resumo`, `sem_tipo_de_enunciado`.

## Ainda por vir (ordem combinada)

D1(a) origem do documento (R-DOS-1, registro à parte, sem reescrever o manifesto); D1(d) conferência de OCR por trecho (R-DOS-6); D1(e) outro lado estruturado, como tipo novo de diligência (R-DOS-5); D2 o modelo do dossiê e `dossie-resumo`; D3 JSON, pacote e registro de cada geração (R-DOS-8, R-DOS-11); D4 o PDF (R-DOS-4, R-DOS-10); D5 as duas versões, as tarjas automáticas (CPF, telefone, e-mail, endereço com CEP), o bloqueio da entrega e as regras de fonte protegida (R-DOS-7). Carimbo de tempo de terceiro (R-DOS-9) fica fora do lançamento: o PDF diz "não há carimbo de terceiro".
