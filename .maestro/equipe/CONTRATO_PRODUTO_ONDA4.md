# Contrato de produto da Onda 4 (Prumo): envio, reabertura e limites

Para a tela (Lume) e para o Frontend. Cada entrega acrescenta uma seção.

## PROD-06 O OCR de imagem avulsa pelo envio da Mesa

**O que muda no envio** (`cadastrar`, pelo corpo JSON e pela linha de manifesto do envio em fluxo): um campo novo, **`ocr_imagens`**, booleano estrito (`true` ou `false`; ausente é `false`). Qualquer outro valor (`"sim"`, `1`, `null`) é recusado com 400 «Indicação de OCR de imagens inválida: marque ou desmarque a caixa.» e nada é cadastrado. Com `true`, as imagens avulsas do lote (PNG, JPG…) passam por OCR na extração; sem ele (o padrão), a imagem só é guardada. O OCR roda no **trabalhador isolado** da extração (SEG-01), com os mesmos tetos de CPU e memória do PDF, e nunca roda sem a marca.

**A sonda para a caixa**: a resposta de **`inventario`** (que a tela de envio já chama) ganhou **`ocr_imagens`**: `{disponivel: bool, motivo: string|null, aviso: string}`. `disponivel: false` quando o Tesseract ou o idioma português não estão no computador (ou o OCR está desligado): a caixa vem **desligada**, com `motivo` embaixo («O OCR de imagens não está disponível neste computador (…). As imagens serão guardadas, mas o texto delas não será lido.»). `aviso` é o texto do próprio OCR, para mostrar ao lado da caixa:

> Texto de reconhecimento automatico (OCR), sujeito a erros; conferir no original antes de usar como evidencia.

**O que a tela mostra depois**: o recibo do lote já traz **`ocr_imagens_resumo`**: `{solicitado, imagens, processadas_agora, extraido, sem_texto, pendente, erro, sem_ocr, aviso}`. «pendente» é OCR pedido que não pôde rodar (Tesseract ausente); o original fica guardado e o texto não foi lido. A tela diz, por exemplo, «2 imagens lidas, 1 sem texto, 1 pendente (sem Tesseract)».

**Pedido ao Lume** (caixa no envio): «Ler o texto das imagens (OCR)», desmarcada por padrão, com o `aviso` embaixo; desligada e com o `motivo` quando `ocr_imagens.disponivel` for `false`. Enviar `ocr_imagens` junto com o restante do corpo. A imagem já cadastrada sem OCR não é relida pela Mesa neste lançamento (fica para depois).

**Não muda**: MATRIZ, papéis, limite de 100 arquivos e 50 MB por lote, aviso de sigilo.
