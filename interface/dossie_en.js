'use strict';
// English UI strings of the verification dossier screens (dossie*.js), keyed by the exact Portuguese text. Data never goes here.
// Not a <script> of index.html: i18n.js loads it with the English dictionary and joins it to it, without overwriting a key the main dictionary already has.
window.VLADO_I18N_EN_DOSSIE = {
  textos: {
    // Dialog and common pieces (dossie.js)
    "Dossiê de verificação": "Verification dossier",
    "Carregando o dossiê…": "Loading the dossier…",
    "Esta apuração ainda não tem texto da matéria.": "This investigation has no article text yet.",
    "Texto da matéria": "Article text",
    "Seu nome (opcional)": "Your name (optional)",
    "Versão {n} do texto": "Text version {n}",
    "publicado em {data}": "published on {data}",
    "sem publicação registrada": "no publication recorded",
    "{n} incompleta": "{n} incomplete",
    "{n} incompletas": "{n} incomplete",
    "Último: {versao}, {quando}, por {quem}": "Latest: {versao}, {quando}, by {quem}",
    "para entrega": "for delivery",
    "interno": "internal",
    "Falta o tipo de enunciado.": "Statement type missing.",
    "Falta o registro do outro lado.": "No record of the other side.",
    "OCR não conferido.": "OCR not checked.",
    "Sem suporte documental e sem justificativa.": "No documentary support and no justification.",
    // The internal version (dossie_gerar.js)
    "Interno": "Internal",
    "Para editor e advogado: leva os pedidos de ajuste e as justificativas por inteiro.": "For the editor and the lawyer: includes the adjustment requests and the full justifications.",
    "Gerar": "Generate",
    "Montando o dossiê…": "Building the dossier…",
    "Dossiê número {n}": "Dossier number {n}",
    "por {quem}": "by {quem}",
    "Antes da publicação": "Before publication",
    "Retirada: um documento citado virou fonte protegida depois desta geração. O pacote, o JSON e o PDF não são mais entregues; gere o dossiê de novo.":
      "Withdrawn: a cited document became a protected source after this generation. The package, the JSON and the PDF are no longer delivered; generate the dossier again.",
    "Baixar PDF": "Download PDF",
    "Baixar pacote (ZIP)": "Download package (ZIP)",
    "Baixar JSON": "Download JSON",
    "SHA-256 do PDF": "PDF SHA-256",
    "SHA-256 do pacote": "Package SHA-256",
    "Em {n} trecho(s) o recorte do original ainda não estava pronto e ficou sem imagem. Gere o dossiê de novo para incluí-los.":
      "For {n} passage(s) the crop of the original was not ready and has no image. Generate the dossier again to include them.",
    "Antes da publicação: o dossiê sai marcado «Antes da publicação», com o texto da versão {n} da Mesa, não o publicado.":
      "Before publication: the dossier is marked “Before publication” and carries text version {n} from the Mesa, not the published text.",
    "Você baixa o que já foi gerado. Gerar é de quem trabalha na matéria.": "You can download what was already generated. Generating is for those working on the article.",
    "O texto ainda não tem afirmações a conferir.": "The text has no claims to check yet.",
    "Gerações deste texto": "Generations of this text",
    "Não foi possível montar o dossiê. Nada foi alterado. Tente de novo.": "The dossier could not be built. Nothing was changed. Try again.",
    "Nada mudou desde o dossiê número {n}: esta é a geração que já existia.": "Nothing changed since dossier number {n}: this is the generation that already existed."
  },
  padroes: [],
  // Server errors by stable code (scripts/erros.py); {name} takes `parametros`.
  erros: {
    dossie_original_mudou: "The dossier was not generated: the original of {documento} is no longer the file that was received. Tell the newsroom owner.",
    dossie_limite_de_geracoes: "This text already has {limite} dossier generations, the limit. Use the latest one, or ask the newsroom owner to archive the investigation.",
    dossie_arquivo_mudou: "This generation's file changed or is not accessible: generate the dossier again. Nothing was delivered.",
    dossie_geracao_retirada: "A document cited in this generation became a protected source after it. The package, the JSON and the PDF are no longer delivered: generate the dossier again, which comes out without the files and without that document's name.",
    dossie_entrega_nao_gerada: "The delivery version was not generated. Record the publication and justify every claim without documentary support.",
    dossie_destinatario_invalido: "Recipient: enter valid text, up to 200 characters.",
    tarja_motivo_obrigatorio: "Give the reason for undoing the redaction.",
    tarja_termo_invalido: "Enter the term to redact, from {minimo} to {maximo} characters.",
    tarja_termo_repetido: "This term is already redacted."
  }
};
