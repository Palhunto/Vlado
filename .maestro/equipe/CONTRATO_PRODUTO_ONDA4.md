# Contrato de produto da Onda 4 (Prumo): envio, reabertura e limites

Para a tela (Lume) e para o Frontend. Cada entrega acrescenta uma seção.

## PROD-06 O OCR de imagem avulsa pelo envio da Mesa

**O que muda no envio** (`cadastrar`, pelo corpo JSON e pela linha de manifesto do envio em fluxo): um campo novo, **`ocr_imagens`**, booleano estrito (`true` ou `false`; ausente é `false`). Qualquer outro valor (`"sim"`, `1`, `null`) é recusado com 400 «Indicação de OCR de imagens inválida: marque ou desmarque a caixa.» e nada é cadastrado. Com `true`, as imagens avulsas do lote (PNG, JPG…) passam por OCR na extração; sem ele (o padrão), a imagem só é guardada. O OCR roda no **trabalhador isolado** da extração (SEG-01), com os mesmos tetos de CPU e memória do PDF, e nunca roda sem a marca.

**A sonda para a caixa**: a resposta de **`inventario`** (que a tela de envio já chama) ganhou **`ocr_imagens`**: `{disponivel: bool, motivo: string|null, aviso: string}`. `disponivel: false` quando o Tesseract ou o idioma português não estão no computador (ou o OCR está desligado): a caixa vem **desligada**, com `motivo` embaixo («O OCR de imagens não está disponível neste computador (…). As imagens serão guardadas, mas o texto delas não será lido.»). **`motivo_codigo`** (`tesseract_ausente`, `idioma_ausente` [com `idiomas_ausentes: ["por"]`], `ocr_desligado`, `sem_motor`, `nao_verificado`; `null` quando disponível) é o que a tela **traduz**: em inglês, o `motivo` em português não serve, porque traz o texto do ambiente. `aviso` é o texto do próprio OCR, para mostrar ao lado da caixa:

> Texto de reconhecimento automatico (OCR), sujeito a erros; conferir no original antes de usar como evidencia.

**O que a tela mostra depois**: o recibo do lote já traz **`ocr_imagens_resumo`**: `{solicitado, imagens, processadas_agora, extraido, sem_texto, pendente, erro, sem_ocr, aviso}`. «pendente» é OCR pedido que não pôde rodar (Tesseract ausente); o original fica guardado e o texto não foi lido. A tela diz, por exemplo, «2 imagens lidas, 1 sem texto, 1 pendente (sem Tesseract)».

**Pedido ao Lume** (caixa no envio): «Ler o texto das imagens (OCR)», desmarcada por padrão, com o `aviso` embaixo; desligada e com o `motivo` quando `ocr_imagens.disponivel` for `false`. Enviar `ocr_imagens` junto com o restante do corpo. A imagem já cadastrada sem OCR não é relida pela Mesa neste lançamento (fica para depois).

**Não muda**: MATRIZ, papéis, limite de 100 arquivos e 50 MB por lote, aviso de sigilo.

## PROD-02 A nova versão do texto e a reabertura com confirmação (fase 10, P47)

**O que o servidor já tinha** (sem mudança): o seletor de evidência é `evidencia-buscar` (caderno e achados da IA) e o vínculo se grava com `redacao-vincular`, com o preenchimento da IA e a marca «alterado por pessoa»; a nova versão é `redacao-nova-versao` `{caso, requisicao_id, id, anterior_sha256, texto?, titulo?}`, que parte do texto atual (a tela pré-preenche com o `texto` do registro); a frase igual mantém vínculos e revisão, a alterada **reabre** (os vínculos seguem; a revisão humana não vale para o texto novo); o rascunho fica no servidor (`rascunhos-salvar`, `-ler`, `-listar`, `-descartar`).

**Novo: `redacao-nova-versao-previa`** (leitura, **só dono e repórter**, que são os que gravam uma versão nova; o editor e o leitor recebem 403; resolve pela apuração): `{caso, id, texto}` → o que aconteceria com cada afirmação, **sem gravar**: `ficam[]` (`identificador`, `frase`), `reabertas[]` (`identificador`, `frase_anterior`, `frase_nova`, `perde_a_revisao` {`decisao`, `por`, `em_utc`, `observacao`} ou `null`, `vinculos_que_seguem`, `pedido_de_ajuste_aberto`), `novas[]` (`frase`), `removidas[]` (`identificador`, `frase`, `perde_a_revisao`, **`perde_os_vinculos`** [quantas evidências ligadas saem com a frase; a reaberta as mantém, em `vinculos_que_seguem`], `pedido_de_ajuste_aberto`: a revisão, os vínculos e o pedido de ajuste aberto se perdem junto com a frase), `versao_atual`, `versao_nova`, `texto_mudou`, **`revisoes_afetadas`**, `precisa_confirmar` e `confirmar_reabertura` (o número a confirmar).

**Novo: a confirmação.** `redacao-nova-versao` aceita `confirmar_reabertura` (inteiro). Se a nova versão **apaga a revisão humana de alguma afirmação** (a reabre ou a remove), o pedido só passa com `confirmar_reabertura` **igual a `revisoes_afetadas`**; do contrário a resposta é 400 com o código **`reabertura_pendente`** (`{afetadas: N}`: «Reabertura pendente: esta versão apaga a revisão de N afirmação(ões)… confirme enviando confirmar_reabertura = N. Nada foi gravado.») e nada é gravado. Sem revisão afetada, o campo não é preciso (e uma troca só de título nunca pede). O campo não vai para o registro. **Para o Lume**: ao «Enviar nova versão», chame a prévia, mostre a lista (reabertas, removidas, novas), e só mande `confirmar_reabertura` depois que a pessoa confirmar; se vier `reabertura_pendente`, mostre a lista de novo (a revisão mudou no meio do caminho).

**Convenção do rascunho da nova versão** (sem código): a tela `rascunhos-salvar` com `tela: "redacao-texto/<id do texto>"` e, dentro de `conteudo`, o `anterior_sha256` do registro em que o rascunho começou (e o `texto`, o `titulo`). Ao reabrir o rascunho, compare esse `anterior_sha256` com o `sha256` atual do registro: se mudou, avise «o texto mudou desde o seu rascunho» antes de enviar (o servidor já recusa o envio com o `anterior_sha256` velho, com a mensagem de conflito). O rascunho cabe até 1 MB (o texto vai a 50 mil caracteres).

**Código novo para o i18n**: `reabertura_pendente` (`afetadas`).

## PROD-05 O limite de documentos por apuração

**Onde se conta**: por **apuração** (não por redação), numa função única, `limites.documentos_por_apuracao(root, caso)` → `{limite, de_onde}`, que o cadastro (na entrada do lote e na publicação), a análise (`Corpus excede o limite configurado`) e a criação do caso leem; antes eram cinco leituras do mesmo número. Conta **só o documento novo** (pelo hash): reenviar um arquivo já cadastrado não pede vaga.

**O padrão** subiu de 20 para **200** (`limites.documentos_por_apuracao` em `configuracao.json`; o `maximo_documentos_inicial` antigo, se um arquivo ainda o tiver, continua valendo e já saiu do arquivo do projeto). **O operador ajusta por redação**, sem tela de dono (o dono não aumenta o próprio limite): em `configuracao.json`, `limites.documentos_por_apuracao_por_organizacao: {"<id da redação>": 500}`. Ordem: o da redação dona da apuração (`de_onde: "organizacao"`), o da instalação (`"instalacao"`), o padrão (`"padrao"`). Um valor inválido (zero, texto, objeto malformado) é recusado com a mensagem da configuração.

**No limite**: o lote **inteiro** é recusado antes de qualquer arquivo ser confirmado, com a conta: «Lote não cadastrado: a apuração tem 18 de 20 documentos (definido nesta instalação); este lote traz 5 novo(s) e faltam 3 vaga(s). Nenhum arquivo deste lote foi confirmado. Divida o lote ou peça ao operador para ampliar o limite.» (400, com o código **`limite_de_documentos`** e os parâmetros `usados`, `limite` e `faltam`, para a tela traduzir; o texto em português muda só nos números e em «definido para a sua redação» / «definido nesta instalação» / «o padrão da instalação»).

**Para a tela (Lume)**: `inventario` ganhou **`limite_de_documentos`**: `{usados, limite, restante, de_onde}`. Mostre «18 de 200 documentos» no envio e avise quando `restante` for pequeno; com `restante: 0` o envio de documentos novos vai ser recusado. **O custo visível**: mais documentos, mais leitura da IA; a estimativa em reais do `CONTRATO_CUSTO_ONDA4` já cresce com o acervo, e a tela pode dizer «a análise de uma apuração maior custa mais» ao lado do contador.

**Não muda**: o limite de 100 arquivos e 50 MB por lote; MATRIZ e papéis.
