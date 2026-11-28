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

**Correções da Coruja (B1, B2, R1 do D1(b))**. (1) A ligação das frases `alterada` é **global**: as afirmações sem frase idêntica são comparadas com todos os trechos que sobraram de uma vez, e os pares valem do mais parecido para o menos, cada afirmação e cada trecho no máximo uma vez (empate: a afirmação que vem antes na Mesa). Uma afirmação não toma o trecho que é mais parecido com outra. (2) `publicacao-corrigir` com `texto` religa as afirmações **da versão da Mesa que foi publicada** (`versao_mesa`), não as da Mesa de hoje; para dizer que o texto corrigido é de outra versão da Mesa, a pessoa manda `versao_mesa` (inteiro, só junto com `texto`, de uma versão que existe), e ela fica registrada no histórico. (3) O custo: a ligação normaliza cada texto uma vez, reaproveita o cálculo por afirmação e descarta por limites baratos (tamanho, letras, pares de letras) quase todos os pares antes do cálculo caro; a divisão do texto em frases deixou de copiar o texto inteiro a cada frase. Medido numa massa de 500 afirmações contra 56 mil caracteres, a pior (metade sem par no texto publicado) levava 5,7 s e leva 1,4 s, na mesma máquina; o cálculo continua dentro da trava do registro (a escrita é exclusiva), por isso o tempo importa.

## D1(a) De onde veio cada documento (R-DOS-1): `scripts/origens.py`

Registro **à parte**, um por documento, com histórico imutável: o manifesto congelado, o `corpus_id` e as rodadas não são reescritos (`origem_informada` segue `null` no manifesto).

| Operação | Papéis | O que faz |
|---|---|---|
| `origem-listar` | dono, editor, repórter, leitor | cada documento da apuração com a origem registrada (ou `null`), a sugestão do TSV de downloads e o que falta |
| `origem-registrar` | dono, repórter | registra a origem de um documento, ou corrige a que existe |

**`origem-registrar`**: criar `{caso, requisicao_id, autor?, documento_id, documento_sha256, tipo, …}` (um só registro por documento; o par `documento_id`/`documento_sha256` tem de ser do inventário); corrigir `{caso, requisicao_id, autor?, id, anterior_sha256, tipo, …}` (o documento não muda; os campos do tipo anterior são limpos; o histórico guarda a versão anterior). Campo vazio (`null` ou `""`) vale como ausente. Tipos e campos:

| `tipo` | rótulo | campos |
|---|---|---|
| `download` | Download (URL) | `url` (http/https), `baixado_em` {data, hora, fuso} (ambos obrigatórios), `observacao?` |
| `resposta_lai` | Resposta de LAI (protocolo) | `protocolo`, `respondido_em` (data) (obrigatórios), `pedido_lai?` (id `L…` de um pedido desta apuração), `observacao?` |
| `remetente_institucional` | Remetente institucional | `remetente` (obrigatório), `recebido_em?` (data), `observacao?` |
| `fonte_protegida` | Fonte protegida | **nenhum**: nem endereço, nem remetente, nem observação (nada que permita chegar à fonte) |

Resposta: `id`, `sha256` (vai em `anterior_sha256`), `tipo`, `rotulo`, os campos do tipo (só os preenchidos; `baixado_em` traz também `utc`), `registrada_por`, `registrada_em_utc`, `atualizada_por`, `atualizada_em_utc`, `versoes`.

**`origem-listar`** (`{caso}`): `documentos[]` {`documento_id`, `sha256`, `nome_recebido` (**`null` quando a origem é `fonte_protegida`**), `origem`, `sugestao_do_download` {`url`, `baixado_em_utc`} | `null`}, `total`, `sem_origem`, `tipos[]` (`tipo`, `rotulo`, na ordem da tela) e `divergentes[]`. A sugestão vem do `casos/<caso>/procedencia_downloads.tsv`, casada pelo SHA-256 do original, e **não é registro**: a tela a oferece e a pessoa confirma com `origem-registrar`; com a origem registrada a sugestão some. Sem registro, a tela mostra "Origem não registrada", nunca inventada.

## D1(d) OCR conferido por trecho (R-DOS-6): `scripts/ocr_conferido.py`

Registro à parte, por trecho, com histórico imutável; o manifesto congelado não é reescrito. Nome e hora saem do servidor (conta autenticada: sem conta, ou na IA, ou no modo local, a conferência é recusada).

| Operação | Papéis | O que faz |
|---|---|---|
| `ocr-listar` | dono, editor, repórter, leitor | as conferências da apuração e o resumo por documento em PDF |
| `ocr-conferir` | dono, editor, repórter | "Conferi este trecho no original" |

**`ocr-conferir`**: `{caso, requisicao_id, autor?, documento_id, documento_sha256, pagina_pdf (inteiro ≥ 1, dentro das páginas do PDF), trecho (até 2000 caracteres), observacao?}`. O par documento/hash tem de ser do inventário e o documento tem de ser PDF. A chave é o trecho com os espaços normalizados (`trecho_sha256`): o mesmo trecho na mesma página não se confere duas vezes, e a conferência **não se corrige** (o histórico é a prova; confira outro trecho). A resposta traz `origem_da_pagina` (`ocr`, `texto_nativo` ou `desconhecida`, como o cadastro gravou) e `ocr_motor` (motor e versões, só se a página é OCR), além de `conferido_por` e `conferido_em_utc`. A tela mostra o botão no cartão da evidência cujo trecho veio de página por OCR; sem conferência o dossiê diz "OCR não conferido".

**`ocr-listar`** (`{caso}`): `conferencias[]` (`id`, `documento_id`, `pagina_pdf`, `trecho`, `trecho_sha256`, `origem_da_pagina`, `ocr_motor`, `observacao`, `conferido_por`, `conferido_em_utc`), `total`, `documentos[]` (só os PDFs: `documento_id`, `sha256`, `paginas`, `paginas_ocr`, `trechos_conferidos`) e `divergentes[]`.

## D1(e) O outro lado, estruturado (R-DOS-5): `scripts/outro_lado.py`

O contato é uma **diligência do tipo `outro_lado`** (nova entrada de `tipo` nas diligências: `diligencias-criar` com `tipo: "outro_lado"` e `destinatario` = quem foi procurado; aparece em "Pedidos e prazos" com responsável, prazo e estado). Ao lado dela fica o registro estruturado, com histórico imutável. O contato é registrado uma vez e ligado a quantas afirmações couber, pelo identificador estável `AF-…` (que sobrevive às versões do texto).

| Operação | Papéis | O que faz |
|---|---|---|
| `outro-lado-listar` | dono, editor, repórter, leitor | os contatos da apuração (ou só os ligados a uma afirmação) |
| `outro-lado-registrar` | dono, editor, repórter | registra o contato de uma diligência `outro_lado`, ou corrige o registro |

**`outro-lado-registrar`**: criar `{caso, requisicao_id, autor?, diligencia_id, canal, canal_outro?, contatado_em: {data, hora, fuso}, afirmacoes?: ["AF-…"], resposta?: {forma: "literal"|"resumo", texto, recebida_em}, sem_resposta_ate?: data, uso_na_materia?}`; corrigir `{caso, requisicao_id, autor?, id, anterior_sha256, …só os campos que mudam}` (o `diligencia_id` não muda; o histórico guarda a versão anterior). Um registro por diligência; a diligência tem de ser do tipo `outro_lado`. `canal`: `email`, `telefone`, `mensagem`, `presencial`, `oficio`, `formulario`, `outro` (este com `canal_outro`). `resposta` e `sem_resposta_ate` não convivem; `uso_na_materia` ("se e como a resposta entrou na matéria", até 1000) só vale com a resposta. `afirmacoes` aceita os identificadores dos textos da apuração, inclusive os de frases retiradas ou reescritas (o número nunca se reaproveita).

**Resposta**: `id`, `sha256`, `diligencia_id`, `contato` {`quem`, `prazo`, `responsavel`, `estado`, `acao`, `disponivel`} (da diligência), `canal`, `canal_outro`, `contatado_em` {…, `utc`}, `resposta`, `sem_resposta_ate`, `uso_na_materia`, `afirmacoes[]`, `situacao` (`respondeu` | `sem_resposta` | `aguardando`), `registrada_por`, `registrada_em_utc`, `atualizada_por`, `atualizada_em_utc`, `versoes`. **`outro-lado-listar`** (`{caso, afirmacao?}`): `contatos[]`, `total`, `canais[]`, `por_situacao` e `divergentes[]`. Afirmação sem contato ligado: "Sem registro de busca do outro lado." (é o que o dossiê diz; o campo é obrigatório e o vazio aparece, nunca some).

## D2 O modelo do dossiê e o resumo (R-DOS-4, R-DOS-10): `scripts/dossie.py`

`dossie.montar(root, caso, texto_id, conferir_hashes=False)` monta, do estado salvo e sem chamar a IA, o modelo da **versão interna** de onde saem o JSON, o PDF e o pacote (D3 e D4). Nesta entrega a tela usa só o resumo:

| Operação | Papéis | O que faz |
|---|---|---|
| `dossie-resumo` | dono, editor, repórter, leitor | por texto da matéria: contagens, afirmações incompletas com o que falta e o que bloqueia a entrega |

**`dossie-resumo`** (`{caso, texto_id?}`; sem `texto_id`, todos os textos): `textos[]` {`texto_id`, `titulo`, `versao_do_texto`, `publicacao_registrada`, `publicado_em`, `resumo` {`afirmacoes`, `por_estado` {`sustentada`, `parcial`, `sem_suporte_documental`, `apoiada_em_fonte_protegida`}, `incompletas`, `bloqueiam_a_entrega`, `documentos_usados`, `paginas_citadas`, `paginas_conferidas_no_original`, `outro_lado` {`procurados`, `responderam`}, `fora_da_publicacao`}, `incompletas[]` {`identificador`, `trecho`, `faltam[]`, `faltam_rotulos[]`, `bloqueia_a_entrega`}, `bloqueios_da_entrega[]`, `entrega_liberada`, `motivo_da_entrega_bloqueada`}, `total` e `faltas` (código → texto). É a pílula "5 incompletas para o dossiê" e o diálogo "Dossiê de verificação". O resumo só conta o que está salvo: não recalcula o hash dos arquivos.

**O que torna uma afirmação incompleta** (`faltam`): `tipo_de_enunciado` (R-DOS-3), `outro_lado` (R-DOS-5: sem contato ligado), `ocr_nao_conferido` (trecho de página lida por OCR que ninguém conferiu, R-DOS-6) e `justificativa` (sem suporte documental e sem a justificativa do editor: **é também o que bloqueia a versão de entrega**). A incompleta aparece no dossiê com o que falta e nunca é omitida. A entrega só é liberada com a publicação registrada, ao menos uma afirmação e nenhum bloqueio ("Registre a publicação para gerar a versão de entrega.", "O texto ainda não tem afirmações a conferir.", "Há afirmação sem suporte documental e sem justificativa.").

**O modelo** (para as próximas entregas): `cabecalho` (título, versão do texto na Mesa, `corpus_id`, hash do manifesto, `snapshot_sha256`, rodadas usadas, a publicação com hash do texto e correções, `antes_da_publicacao` com o aviso "Antes da publicação: texto da versão N na Mesa, não o publicado."), `resumo`, `afirmacoes[]` (os campos 1 a 11 da Lupa: `identificador`, `trecho_publicado` {texto, parágrafo, posição}, `tipo_de_enunciado`, `estado_do_suporte` e `quem_decidiu` (pessoa ou `ia_somente`, sempre separados), `justificativa_do_editor`, `evidencias[]` (documento, localizador, trecho, hash do original e do derivado, origem do documento, recebido no Vlado, captura web, origem do texto da página com a conferência do OCR; a que não se resolve mais continua listada, com o motivo), `o_que_o_corpus_traz_contra` (ou "nada encontrado", com a ressalva), `outro_lado` (ou "Sem registro de busca do outro lado."), `atribuicao`, `calculo`, `historico` (versões da afirmação e correções publicadas), `limitacoes`, `pedido_de_ajuste_aberto`, `completa`, `faltam`, `bloqueia_a_entrega`), `fora_da_publicacao`, `anexos` (A documentos, B capturas web, C contatos do outro lado e pedidos de LAI), `declaracoes_fixas` e `gerado_em_utc`. O documento de **fonte protegida** sai como "Documento de fonte protegida D00N", sem nome, e a afirmação como "apoiada em fonte protegida".

**R-DOS-4** (hash antes de gerar): `dossie.verificar_originais` recalcula o hash de cada original citado; se algum não bate com o do cadastro, a geração (D3) recusa com "O dossiê não foi gerado: o original de D004 não é mais o arquivo recebido. Avise o dono da redação."

## D3 O pacote verificável e o registro de cada geração (R-DOS-8, R-DOS-11): `scripts/dossies.py`, `scripts/dossie_pacote.py`

| Operação | Papéis | O que faz |
|---|---|---|
| `dossie-gerar-interno` | dono, editor, repórter, leitor (como `caderno-exportar`) | monta o modelo, junta o pacote e **registra a geração** |
| `dossie-geracoes` | idem | as gerações da apuração, da mais recente para a mais antiga |
| `dossie-baixar` | idem | o arquivo de uma geração (resposta de download) |

**`dossie-gerar-interno`**: `{caso, requisicao_id, autor?, texto_id}`. Recalcula o hash de cada original citado; se algum mudou, **não gera** e responde 400 "O dossiê não foi gerado: o original de D004 não é mais o arquivo recebido. Avise o dono da redação." (nada é gravado). Repetir a mesma tentativa (`requisicao_id`) devolve a geração que ela fez; outra tentativa gera a próxima e **nunca sobrescreve** a anterior. Resposta (a geração): `id` (`Z…`), `sha256` (do registro), `texto_id`, `versao_do_dossie` (`interno`; `entrega` no D5), `numero` (por texto e versão), `destinatario` (só na entrega), `publicacao_id`, `texto_publicado_sha256`, `json_sha256`, `pdf_sha256` (`null` até o D4), `pacote_sha256`, `pacote_bytes`, `arquivos[]` (`caminho`, `sha256`, `bytes`: o que está no pacote), `afirmacoes`, `incompletas`, `bloqueiam_a_entrega`, `antes_da_publicacao`, `gerado_por`, `gerado_em_utc` e `arquivos_para_baixar[]` (`pacote`, `json`, `pdf` se houver). A tela mostra os SHA-256 do PDF e do pacote em fonte monoespaçada.

**Regras de segurança da geração (Coruja, B1/R1/R2 do D3)**. (1) `dossie-gerar-interno` é de quem trabalha (dono, editor e repórter); o leitor só lista e baixa o que já existe. (2) Se nada mudou desde a última geração do mesmo texto (o conteúdo do modelo, sem o identificador, o número, quem e quando, tem o mesmo `conteudo_sha256`), a resposta é a geração que já existe, sem gravar outra; a que está retirada nunca é devolvida como "igual". (3) Teto de 50 gerações por texto, com a recusa «Este texto já tem 50 gerações do dossiê, o limite…». (4) O registro guarda `documentos_expostos`: os documentos cujo arquivo, nome ou hash a geração carrega (os citados que **não** eram fonte protegida na hora). Se algum deles vira fonte protegida depois, a geração passa a vir **`retirada: true`**, com `motivo_da_retirada`, `arquivos: []` e `arquivos_para_baixar: []`, e `dossie-baixar` recusa o pacote, o JSON e o PDF dela com o mesmo motivo; a tela mostra «Retirada» no cartão e oferece gerar de novo (a nova sai sem o arquivo e sem o nome). (5) O servidor valida o pedido de arquivo dentro da trava do cadastro e **lê, confere o hash e envia fora dela** (`dossies.localizar` e `dossies.ler`). (6) O hash de documento de fonte protegida que o JSON interno traz sai na versão de entrega (D5).

**`dossie-baixar`**: `{caso, id, arquivo: "pacote"|"json"|"pdf"}`; responde o arquivo (ZIP, JSON ou PDF) com `Content-Disposition: attachment`. O hash do arquivo no disco é conferido contra o do registro: arquivo trocado não é entregue ("O arquivo desta geração mudou ou não está acessível: gere o dossiê de novo. Nada foi entregue.").

**`dossie-geracoes`**: `{caso, texto_id?}` → `geracoes[]` (como acima), `total`, `divergentes[]`.

**O pacote (ZIP determinístico)**: `dossie.json` (os mesmos campos do modelo, mais `geracao`, `vlado` {`versao_dos_prompts`, `commit`} e `pacote` {`arquivos`, `nao_incluidos`}), `dossie.pdf` (D4), `originais/<ID>.<ext>` e `derivados/<ID>/…` dos documentos citados, `COMO_CONFERIR.txt` (o anexo D: `certutil -hashfile <arquivo> SHA256` no Windows, `sha256sum <arquivo>` no Linux e macOS) e `hashes.txt` (`<sha256>  <caminho>`, no formato do `sha256sum`). O hash do pacote não pode estar dentro dele: vem no registro da geração. O documento de **fonte protegida nunca entra no pacote** (o arquivo carrega os metadados que levariam à fonte): fica em `pacote.nao_incluidos` com `motivo: "fonte_protegida"`, e o nome recebido não aparece em lugar nenhum. O modelo e a IA "como informados no registro da rodada" vão em `cabecalho.ia_como_informada_no_registro_da_rodada` (`null` quando a rodada não os registrou: nada é inventado).

## D4 O PDF (R-DOS-4, R-DOS-10): `scripts/dossie_pdf.py`, `scripts/dossies.py`

Toda geração traz agora o `dossie.pdf` (`pdf_sha256` deixa de ser `null`; `arquivos_para_baixar` inclui `pdf`; `dossie-baixar arquivo=pdf` o entrega, com o hash conferido). A4 retrato, margens de 20 mm, preto sobre branco, nenhum estado só por cor: cada um leva sinal e palavra (`[+] Sustentada`, `[±] Suporte parcial`, `[–] Sem suporte documental`, `[#] Apoiada em fonte protegida`). Cabeçalho de toda página: «Dossiê de verificação · interno · versão N · título»; rodapé «Página X de Y · gerado em dd/mm/aaaa, hhHmm UTC (hhHmm em Brasília)». Capa com a identificação (hashes em fonte monoespaçada), o resumo e as declarações fixas numa caixa (inclui «Este dossiê não é parecer jurídico.» e «Não há, nesta versão, carimbo do tempo de terceiro.»); uma seção por afirmação publicada, na ordem do texto; anexos A a D. O PDF e o JSON saem do **mesmo modelo** (teste compara os campos) e o mesmo modelo dá os mesmos bytes.

**O recorte do original (SEG-01)**: a imagem da página recortada na área do trecho citado, ao lado do trecho literal, é feita no **processo isolado da extração** (`fila_extracao.recortar_pagina(pdf, pagina, trecho)`, tarefa `recortar` do trabalhador, da Viga). A Mesa **não abre PDF** e nenhum módulo do dossiê importa o PyMuPDF (um teste confere); o reportlab só escreve. Antes de pedir o recorte, o original é conferido contra o hash do inventário (`caderno._original`): se mudou, a geração não acontece. O de **fonte protegida nunca tem imagem**. Onde o processo isolado não sobe (a Mesa congelada do Windows) ou o recorte falha, a evidência sai sem a imagem, com a frase «Imagem do original indisponível neste ambiente.», e o resto do dossiê sai normal. O trecho que não é achado na página vem com a página inteira (`achou: false`). Teto de 150 recortes por dossiê. Os metadados de cada recorte (`documento_id`, `pagina_pdf`, `achou`, `retangulo` em pontos, `png_sha256`) vão em `dossie.json` → `pacote.recortes`; a imagem em si só existe dentro do PDF.

**Correções da Coruja (B1, R1, R2 do D4)**. (1) A declaração fixa do OCR deixou de prometer imagem: ela vem calculada do próprio pacote, «Imagem do original: N de M trechos citados. Sem imagem: x de documento que não é PDF; y de fonte protegida (nunca têm imagem); z porque o recorte do original não estava disponível neste ambiente.» (`dossies.contar_imagens` e `declaracao_do_ocr`); o texto estático do modelo, antes da geração, não promete nada. (2) O PDF passou a trazer, por evidência, o suporte, o estado do vínculo e a justificativa do vínculo («não registrada» se não há), e, por afirmação, «Bloqueia a entrega: sim/não»; a capa traz «Bloqueiam a entrega: N». O teste compara o texto extraído do PDF gerado com uma lista de campos escrita no próprio teste. (3) A citação sai **literal**: o PDF embute a fonte DejaVu 2.37 (`modelos/fontes/`, com a licença e os hashes ao lado); só se desenha o que, copiado do PDF, volta igual ao que se lê (latim, grego e cirílico até U+04FF e U+1E00 a U+23FF; um teste confere o ida e volta de cada um); o resto, emoji inclusive, sai como `‹U+XXXX›` (nunca `?`), a capa avisa, e o `dossie.json` traz o texto literal. O conteúdo que decide se «nada mudou» (D3) inclui se havia recortador, para que a mesma geração refeita num ambiente com imagens não devolva a antiga sem elas.

Para a tela: nada novo a chamar. O botão «Gerar dossiê» (`dossie-gerar-interno`) já devolve o `pdf_sha256`, e a lista de gerações (`dossie-geracoes`) oferece o `pdf`. A geração com recortes leva segundos (uma tarefa isolada por evidência com página): a tela mostra «Gerando…» e não duplica o clique (a mesma `requisicao_id` devolve a mesma geração).

## D5 A versão de entrega, as tarjas e a fonte protegida (R-DOS-7, R-DOS-11): `scripts/dossie_entrega.py`, `scripts/dossie_tarjas.py`, `scripts/dossies.py`

A **entrega** é o dossiê que vai a quem não é da redação (um advogado, um órgão, o outro lado). Só o **dono e o editor** a veem, geram e baixam; o repórter e o leitor não a alcançam (nem a lista, que traz o destinatário).

| Operação | Papéis | O que faz |
|---|---|---|
| `dossie-tarjas` | dono, editor | o que a entrega tarjaria neste texto: as automáticas (o que foi achado, onde, se o editor as desfez) e as que o editor marcou |
| `dossie-tarja` | dono, editor | o editor marca um termo, desfaz uma tarja automática (com motivo) ou a restaura |
| `dossie-gerar-entrega` | dono, editor | gera a versão de entrega |
| `dossie-entregas` | dono, editor | as gerações de entrega do texto (a lista do interno, `dossie-geracoes`, **não** as traz) |
| `dossie-baixar-entrega` | dono, editor | baixa o pacote, o JSON ou o PDF de uma entrega (`dossie-baixar` recusa uma entrega e `dossie-baixar-entrega` recusa uma geração interna) |

**`dossie-gerar-entrega`**: `{caso, requisicao_id, autor?, texto_id, destinatario (obrigatório, até 200 caracteres: "Para quem vai"), incluir_originais? (booleano, padrão não), hash_de_fonte_protegida? (lista de identificadores AF-… em que o editor marca o hash do documento de fonte protegida)}`. Só gera com a **publicação registrada**, ao menos uma afirmação e **nenhuma afirmação publicada sem suporte e sem justificativa**; se não, responde 400 «A versão de entrega não foi gerada. Registre a publicação… / Há afirmação publicada sem suporte documental e sem justificativa: AF-alpha-03. O editor justifica…» e não grava nada. A resposta é a geração (como a do interno) com `versao_do_dossie: "entrega"` e o `destinatario`. A mesma regra de «nada mudou» (D3) vale: repetir a entrega para o mesmo destinatário, sem mudança, devolve a existente; outro destinatário gera outra. O teto de 50 gerações por texto conta as duas versões.

**O que a entrega tem de diferente do interno**: (1) sem o pedido de ajuste aberto e sem a observação da revisão; (2) **sem imagem do original** (o recorte mostra a página inteira, com o que há nela fora do trecho) e a declaração do OCR diz isso; (3) **sem os arquivos originais**, a menos que o editor mande `incluir_originais` sabendo que as tarjas valem para o texto do dossiê e não para dentro dos arquivos (`pacote.originais_incluidos`; sem eles, a declaração «Os arquivos originais não acompanham esta versão» e o hash de cada documento continuam, para a pessoa conferir o arquivo que recebeu); (4) **fonte protegida**: o original nunca vai em pacote nenhum, e o documento sai também **sem hash, sem órgão emissor, sem data de recebimento e sem captura web**, a menos que o editor marque o hash afirmação por afirmação (`hash_de_fonte_protegida`); o nome do arquivo nunca aparece (nem no interno); (5) as **tarjas** sobre todo o texto do modelo (menos hashes e caminhos de arquivo) e o **anexo E**; (6) cabeçalho «Dossiê de verificação · para entrega · versão N», a linha «Para» e duas declarações fixas a mais (`tarjas`, e `sem_originais` quando for o caso).

**As tarjas**. Saem **sozinhos** só os padrões objetivos: CPF (formatado, ou 11 dígitos com dígito verificador válido), telefone (`(11) 98765-4321`, `11 98765-4321`, `+55 …`, `98765-4321`; nunca um número de 8 dígitos solto, que se confunde com ano e valor), e-mail e endereço com CEP (o logradouro até o CEP, ou o CEP sozinho). O **resto o editor marca**: `dossie-tarja` com `acao: "marcar"` e `termo` (3 a 200 caracteres; vale sem diferenciar maiúsculas nem espaços; nenhum nome de pessoa é adivinhado). A tarja aparece como `[tarja: CPF]`, `[tarja: telefone]`, `[tarja: e-mail]`, `[tarja: endereço]` ou `[tarja: marcada pelo editor]`, **no modelo antes de virar JSON e PDF**: o dado não está em nenhum dos dois. **Desfazer** uma automática: `acao: "reverter"`, `chave` (da lista `dossie-tarjas`) e `motivo` (obrigatório); o motivo, quem desfez e quando vão no anexo E; `acao: "restaurar"` volta a tarjar. O histórico de cada decisão é imutável. As decisões valem por texto da matéria. A mesma `requisicao_id` devolve o que ela fez.

**`dossie-tarjas`** (`{caso, texto_id}`): `automaticas[]` (`chave`, `tipo` [`cpf`, `telefone`, `email`, `endereco`], `rotulo`, `exemplo` [o que foi achado, para o editor decidir], `ocorrencias`, `onde` [identificadores AF-…, `cabeçalho`, `anexos`], `situacao` [`tarjada` ou `revertida`], `motivo`, `decidida_por`), `do_editor[]` (`id`, `termo`, `situacao`, `motivo`, `por`, `em_utc`), `total` e `aviso` («Saem sozinhos só CPF, telefone, e-mail e endereço com CEP. O que mais identifica alguém, o editor marca aqui.»). A tela mostra «O que vai tarjado» antes do botão «Gerar versão de entrega» e pede o «Para quem vai».

**Anexo E** (só na entrega; `anexos.tarjas` no JSON): `tarjas[]` (`ordem`, `tipo`, `rotulo`, `origem` [`automatica` ou `editor`], `ocorrencias`), `por_tipo`, `total_de_ocorrencias`, `revertidas[]` (`tipo`, `rotulo`, `motivo`, `revertida_por`, `revertida_em_utc`) e o `aviso`. **Nunca traz o que foi tarjado.**

**A retirada** (D3) vale para a entrega: se um documento cujo nome ou hash ela carrega vira fonte protegida depois, a geração vem `retirada` e não se baixa.

**Ficou de fora, por decisão**: o carimbo de tempo de terceiro (R-DOS-9; o PDF diz «Não há, nesta versão, carimbo do tempo de terceiro»); a tarja **dentro** dos arquivos originais e a imagem do original na entrega (tarjar imagem de PDF é outro trabalho; por ora a entrega não a traz); o nome de pessoa tarjado sozinho.

