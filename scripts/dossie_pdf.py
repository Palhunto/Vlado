"""O PDF do dossiê de verificação (D4; R-DOS-4, R-DOS-10).

Escreve, com o reportlab (que só escreve) e a fonte DejaVu embutida (``modelos/fontes``: a citação tem de ser literal), o PDF legível do modelo de ``dossie.montar``: A4 retrato, margens de 20 mm, texto preto sobre
branco, cinza só em filetes, nenhum estado só por cor (cada um tem sinal e palavra). Cabeçalho de toda página, rodapé com "Página X de Y" e a hora
em UTC e em Brasília. Capa com a identificação, o resumo e as declarações fixas; uma seção por afirmação publicada, na ordem do texto, com o
trecho, o estado, as evidências (cada uma com o trecho citado ao lado do **recorte do original**), o outro lado, o histórico e as limitações; e os
anexos A a D (E, das tarjas, é da versão de entrega).

**Este módulo não abre PDF.** O recorte do original (a página recortada na área do trecho) é feito por quem roda no processo isolado da extração
(SEG-01; ``fila_extracao.recortar_pagina``, com o PyMuPDF): aqui só chega o PNG pronto, por um ``recortador`` injetado. Sem recortador, ou onde o
processo isolado não sobe, a evidência sai com a frase "Imagem do original indisponível neste ambiente", nunca com um PDF aberto na Mesa. O PDF é
determinístico: o mesmo modelo dá os mesmos bytes. Sem modelo de IA e sem rede.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
import re
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import (BaseDocTemplate, Frame, Image, KeepTogether, PageBreak, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle)

BRASILIA = timezone(timedelta(hours=-3), 'Brasília')
SINAIS = {'sustentada': '[+]', 'parcial': '[±]', 'sem_suporte_documental': '[–]', 'apoiada_em_fonte_protegida': '[#]', 'ajuste_pedido': '[!]'}
LARGURA = A4[0] - 40 * mm
LIMITE_DO_RECORTE_PX = 4_000_000
INDISPONIVEL = 'Imagem do original indisponível neste ambiente.'
SEM_IMAGEM_NA_ENTREGA = 'Esta versão não traz a imagem do original.'
OMITIDO = 'Omitido nesta versão (fonte protegida).'


FONTES = Path(__file__).resolve().parents[1] / 'modelos' / 'fontes'
_ARQUIVOS_DAS_FONTES = {'DejaVu': 'DejaVuSans.ttf', 'DejaVu-Bold': 'DejaVuSans-Bold.ttf', 'DejaVu-Oblique': 'DejaVuSans-Oblique.ttf',
                        'DejaVu-BoldOblique': 'DejaVuSans-BoldOblique.ttf', 'DejaVuMono': 'DejaVuSansMono.ttf'}
_cobertura: set | None = None
# O que se copia do PDF tem de ser o que se lê: só se desenha o caractere cujo texto copiado volta igual (o mapa ToUnicode do reportlab erra fora do plano
# básico, como no emoji, e fora destes blocos não foi conferido). Latim, grego e cirílico (até U+04FF), e do latim estendido adicional aos símbolos
# técnicos (U+1E00 a U+23FF: grego estendido, pontuação, moedas, setas, matemática). O resto sai como ``‹U+XXXX›``; o JSON traz o literal.
BLOCOS_FIEIS = ((0x20, 0x4FF), (0x1E00, 0x23FF))


def _registrar_fontes() -> set:
    """Registra a DejaVu (uma vez) e devolve os caracteres que as três fontes de texto têm: o que está fora delas não se desenha."""
    global _cobertura
    if _cobertura is None:
        for nome, arquivo in _ARQUIVOS_DAS_FONTES.items():
            if nome not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(nome, str(FONTES / arquivo)))
        pdfmetrics.registerFontFamily('DejaVu', normal='DejaVu', bold='DejaVu-Bold', italic='DejaVu-Oblique', boldItalic='DejaVu-BoldOblique')
        faces = [pdfmetrics.getFont(n).face.charToGlyph for n in ('DejaVu', 'DejaVu-Bold', 'DejaVu-Oblique')]
        _cobertura = {c for c in faces[0] if all(c in f for f in faces[1:]) and any(a <= c <= b for a, b in BLOCOS_FIEIS)}
    return _cobertura


def seguro(valor) -> str:
    """O texto como a fonte o desenha: o caractere que a fonte tem sai como é (a citação é literal); o que nenhuma fonte tem sai como
    ``‹U+XXXX›``, nunca como "?". Controles (menos a quebra de linha e a tabulação) viram espaço."""
    cobertura = _registrar_fontes()
    saida = []
    for c in str(valor if valor is not None else ''):
        if ord(c) in cobertura or c in '\n\t':
            saida.append(c)
        elif ord(c) < 32 or 0x7F <= ord(c) < 0xA0 or c == '\u00ad':
            saida.append(' ')
        else:
            saida.append(f'‹U+{ord(c):04X}›')
    return ''.join(saida)


def sem_glifo(modelo) -> set:
    """Os caracteres de texto do modelo que a fonte do PDF não tem (e que o PDF mostra como ``‹U+XXXX›``)."""
    cobertura = _registrar_fontes()
    achados = set()

    def varrer(v):
        if isinstance(v, str):
            achados.update(c for c in v if ord(c) not in cobertura and c not in '\n\t' and not (ord(c) < 32 or 0x7F <= ord(c) < 0xA0 or c == '\u00ad'))
        elif isinstance(v, dict):
            for x in v.values():
                varrer(x)
        elif isinstance(v, list):
            for x in v:
                varrer(x)
    varrer(modelo)
    return achados


def _p(texto) -> str:
    return escape(seguro(texto))


def hash_em_grupos(valor, tamanho=8) -> str:
    return ' '.join(valor[i:i + tamanho] for i in range(0, len(valor or ''), tamanho)) if valor else ''


def data_hora(utc_iso) -> str:
    """``26/11/2026, 17h40 UTC (14h40 em Brasília)``: toda data e hora do dossiê sai nos dois fusos."""
    if not utc_iso:
        return 'não registrado'
    d = datetime.fromisoformat(str(utc_iso).replace('Z', '+00:00')).astimezone(timezone.utc)
    b = d.astimezone(BRASILIA)
    return f'{d:%d/%m/%Y}, {d:%H}h{d:%M} UTC ({b:%H}h{b:%M} em Brasília)'


def so_data(iso) -> str:
    return datetime.fromisoformat(iso).strftime('%d/%m/%Y') if iso else 'não registrado'


def _estilos():
    base = getSampleStyleSheet()
    mk = lambda nome, pai='Normal', **k: ParagraphStyle(nome, parent=base[pai], **k)
    return {
        'corpo': mk('corpo', fontName='DejaVu', fontSize=8.8, leading=12, alignment=TA_LEFT),
        'pequeno': mk('pequeno', fontName='DejaVu', fontSize=7.5, leading=10, textColor=colors.HexColor('#444444')),
        'h1': mk('h1', 'Heading1', fontName='DejaVu-Bold', fontSize=17, leading=21, spaceAfter=6),
        'h2': mk('h2', 'Heading2', fontName='DejaVu-Bold', fontSize=12.5, leading=16, spaceBefore=8, spaceAfter=4),
        'h3': mk('h3', 'Heading3', fontName='DejaVu-Bold', fontSize=10, leading=13, spaceBefore=4, spaceAfter=2),
        'trecho': mk('trecho', fontName='DejaVu-Oblique', fontSize=10.5, leading=14, leftIndent=10 * mm, rightIndent=4 * mm, spaceBefore=3, spaceAfter=4),
        'citado': mk('citado', fontName='DejaVu-Oblique', fontSize=9, leading=12),
        'mono': mk('mono', fontName='DejaVuMono', fontSize=7, leading=9),
        'caixa': mk('caixa', fontName='DejaVu', fontSize=8.5, leading=11),
    }


class _Numerado(pdfcanvas.Canvas):
    """Canvas que sabe o total de páginas: o rodapé diz "Página X de Y"."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._estados = []

    def showPage(self):
        self._estados.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._estados)
        for estado in self._estados:
            self.__dict__.update(estado)
            self._rodape(total)
            super().showPage()
        super().save()

    def _rodape(self, total):
        self.setFont('DejaVu', 7.5)
        self.setFillColor(colors.HexColor('#444444'))
        self.drawString(20 * mm, 11 * mm, seguro(f'Página {self._pageNumber} de {total}'))
        self.drawRightString(A4[0] - 20 * mm, 11 * mm, seguro(f'gerado em {self._gerado}'))


def _rotulo_da_versao(modelo) -> str:
    return 'para entrega' if modelo.get('versao') == 'entrega' else 'interno'


def _numero(modelo):
    return (modelo.get('geracao') or {}).get('numero') or 1


def _cabecalho(modelo):
    texto = f'Dossiê de verificação · {_rotulo_da_versao(modelo)} · versão {_numero(modelo)} · {modelo["cabecalho"]["titulo"]}'

    def desenhar(canvas, doc):
        canvas.saveState()
        canvas.setFont('DejaVu', 7.5)
        canvas.setFillColor(colors.HexColor('#444444'))
        canvas.drawString(20 * mm, A4[1] - 12 * mm, seguro(texto)[:130])
        canvas.setStrokeColor(colors.HexColor('#BBBBBB'))
        canvas.setLineWidth(0.5)
        canvas.line(20 * mm, A4[1] - 14 * mm, A4[0] - 20 * mm, A4[1] - 14 * mm)
        canvas.line(20 * mm, 14 * mm, A4[0] - 20 * mm, 14 * mm)
        canvas.restoreState()
    return desenhar


def _tabela(linhas, larguras, estilo_extra=()):
    t = Table(linhas, colWidths=larguras, hAlign='LEFT')
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('FONTSIZE', (0, 0), (-1, -1), 9), ('LEFTPADDING', (0, 0), (-1, -1), 3),
                           ('RIGHTPADDING', (0, 0), (-1, -1), 3), ('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2), *estilo_extra]))
    return t


def _caixa(elementos):
    t = Table([[elementos]], colWidths=[LARGURA])
    t.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), 0.7, colors.HexColor('#888888')), ('LEFTPADDING', (0, 0), (-1, -1), 6), ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                           ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]))
    return t


LARGURA_MAXIMA_DO_RECORTE_PX = 900  # a imagem ocupa menos de metade da largura da página: mais pixels só pesam no PDF e na trava


def recorte_utilizavel(png: bytes) -> bool:
    """Se o recorte cabe no PDF: abre, só pelo cabeçalho, e confere o tamanho em pixels. Uma imagem grande demais (a bomba de descompressão, 15000x13000)
    ou que não abre não vira imagem: o dossiê a trata como "sem imagem", com o motivo, e segue."""
    from PIL import Image as Pillow
    try:
        with Pillow.open(io.BytesIO(png)) as imagem:
            return imagem.width * imagem.height <= LIMITE_DO_RECORTE_PX
    except (Pillow.DecompressionBombError, OSError, ValueError, SyntaxError, Warning):
        return False


def reduzir_recorte(png: bytes) -> bytes:
    """O recorte com no máximo ``LARGURA_MAXIMA_DO_RECORTE_PX`` de largura (a imagem de um recorte chega a 2000 px), em PNG, para embutir no PDF. O
    que já cabe volta como veio. O recorte que não abre volta como veio: quem embute o recusa."""
    from PIL import Image as Pillow, ImageChops
    try:
        with Pillow.open(io.BytesIO(png)) as imagem:
            if imagem.width <= LARGURA_MAXIMA_DO_RECORTE_PX:
                return png
            alto = max(1, round(imagem.height * LARGURA_MAXIMA_DO_RECORTE_PX / imagem.width))
            reduzida = imagem.convert('RGB').resize((LARGURA_MAXIMA_DO_RECORTE_PX, alto), Pillow.LANCZOS)
        r, g, azul = reduzida.split()
        if max(ImageChops.difference(r, g).getextrema()[1], ImageChops.difference(r, azul).getextrema()[1]) <= 10:
            reduzida = reduzida.convert('L')  # escaneado em tons de cinza: um canal só, um terço dos bytes
        saida = io.BytesIO()
        reduzida.save(saida, 'PNG', compress_level=6)
        return saida.getvalue()
    except (Pillow.DecompressionBombError, OSError, ValueError, SyntaxError, Warning):
        return png


def _imagem(png: bytes, largura_max: float):
    """A imagem do recorte, na largura que cabe, sem passar de meia página de altura."""
    from reportlab.lib.utils import ImageReader
    if not recorte_utilizavel(png):
        return None
    png = reduzir_recorte(png)
    leitor = ImageReader(io.BytesIO(png))
    larg, alt = leitor.getSize()
    if larg * alt > LIMITE_DO_RECORTE_PX:
        return None
    escala = min(largura_max / larg, (110 * mm) / alt, 1.0 if larg > largura_max else largura_max / larg)
    return Image(io.BytesIO(png), width=larg * escala, height=alt * escala)


def chave_do_recorte(documento_id, pagina, trecho) -> tuple:
    return (documento_id, pagina, ' '.join(str(trecho or '').split()))


def _vinculo(e, est):
    """O que o vínculo diz da evidência: o suporte que ela dá, o estado dele e a justificativa de quem a ligou."""
    return [Paragraph(_p(f'Suporte: {e.get("suporte") or "não informado"} · estado do vínculo: {e.get("estado") or "não informado"}'), est['pequeno']),
            Paragraph(_p(f'Justificativa do vínculo: {e.get("justificativa") or "não registrada"}'), est['pequeno'])]


def _evidencia(e, est, recortes, entrega=False):
    """Uma evidência numa caixa com filete: documento, força, localizador, trecho e recorte lado a lado, origem do texto da página, hashes, origem,
    recebimento, captura web e de onde vem o suporte. A que não se resolve mais continua listada, com o motivo."""
    if not e.get('disponivel'):
        documento = f'Documento de fonte protegida {e.get("documento_id")}' if e.get('documento_protegido') else f'documento {e.get("documento_id")}'
        return _caixa([Paragraph(f'<b>Evidência indisponível:</b> {_p(e.get("erro"))}', est['caixa']),
                       Paragraph(_p(f'Papel: {e.get("papel")} · {documento}'), est['pequeno']),
                       *_vinculo(e, est)])
    d = e['documento']
    nome = d['rotulo'] or f'{d["id"]} · {d["nome"]}'
    cabeca = [Paragraph(f'<b>{_p(nome)}</b>', est['caixa']),
              Paragraph(_p(f'Natureza e órgão: {OMITIDO.lower()}' if entrega and d['rotulo'] else
                           f'Natureza do documento: {d["natureza_do_documento"] or "não informada"} · órgão: {d["orgao_emissor"] or "não informado"}'), est['pequeno']),
              Paragraph(_p(f'Força da evidência: {e["forca"] or "não classificada"} · papel: {e["papel"]}'), est['pequeno']),
              Paragraph(_p(f'Localizador: {(e["localizador"] or {}).get("legivel")}'), est['pequeno']), *_vinculo(e, est)]
    chave = chave_do_recorte(e['documento_id'], (e['localizador'] or {}).get('pagina_pdf'), e['trecho'])
    png = recortes.get(chave)
    esquerda = [Paragraph(f'“{_p(e["trecho"])}”', est['citado'])]
    direita = []
    if isinstance(chave[1], int):
        imagem = _imagem(png, LARGURA * 0.46) if png else None
        direita = [imagem] if imagem else [Paragraph(_p(SEM_IMAGEM_NA_ENTREGA if entrega else INDISPONIVEL), est['pequeno'])]
    lado = Table([[esquerda, direita]], colWidths=[LARGURA * 0.48 if direita else LARGURA - 12, LARGURA * 0.48 if direita else 0])
    lado.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 4)]))
    pagina = e['texto_da_pagina']
    if pagina['origem'] == 'ocr':
        motor = pagina.get('ocr_motor') or {}
        c = pagina.get('conferencia')
        quem = (f'conferido no original por {c["conferido_por"]}{" (autor declarado)" if c.get("origem_autoria") == "humana_declarada_na_interface" else ""} em {so_data(c["conferido_em_utc"][:10])}' if c else 'OCR não conferido')
        origem = f'OCR: {motor.get("motor", "motor não registrado")} {" ".join(f"{k} {v}" for k, v in (motor.get("versoes") or {}).items())} · {quem}'
    elif pagina['origem'] == 'texto_nativo':
        origem = 'Texto do próprio arquivo'
    else:
        origem = 'Origem do texto da página não registrada'
    o = e.get('origem_do_documento')
    if o is None:
        origem_doc = 'Origem não registrada'
    elif o['tipo'] == 'download':
        origem_doc = f'Baixado de {o["url"]} em {data_hora(o["baixado_em"]["utc"])}'
    elif o['tipo'] == 'resposta_lai':
        origem_doc = f'Resposta de LAI, protocolo {o["protocolo"]}, de {so_data(o["respondido_em"])}'
    elif o['tipo'] == 'remetente_institucional':
        origem_doc = f'Enviado por {o["remetente"]}'
    else:
        origem_doc = 'Fonte protegida, sob guarda do responsável editorial'
    rec = e.get('recebido_no_vlado')
    recebido = (f'Recebido no Vlado em {data_hora(rec["recebido_em_utc"])}, lote {rec["lote_id"]}' if rec else
                OMITIDO if entrega and d['rotulo'] else 'Recebimento não registrado')
    base = [Paragraph(_p(origem), est['pequeno']), Paragraph(_p(origem_doc), est['pequeno']), Paragraph(_p(recebido), est['pequeno']),
            Paragraph('SHA-256 do original:', est['pequeno']),
            Paragraph(_p(hash_em_grupos(e['hash_do_original'])), est['mono']) if e['hash_do_original'] else Paragraph(_p(OMITIDO), est['pequeno'])]
    if e.get('hash_do_derivado'):
        base += [Paragraph('SHA-256 do derivado:', est['pequeno']), Paragraph(_p(hash_em_grupos(e['hash_do_derivado'])), est['mono'])]
    if e.get('captura_web'):
        c = e['captura_web']
        base += [Paragraph(_p(f'Captura web{_do_site(c)}: pedida em {c["url_solicitada"]}, final {c["url_final"]}, acessada em {data_hora(c["acessado_em_utc"])}, '
                              f'status HTTP {c["status_http"]}. {c["nota"]}'), est['pequeno'])]
    ligou = e.get('ligado_por')
    quando = f' em {data_hora(ligou["em_utc"])}' if ligou and e['de_onde_vem_o_suporte'] in ('ia_aceita', 'pessoa') else ''
    base.append(Paragraph(_p(f'De onde vem o suporte: {e["rotulo_da_origem_do_suporte"]}{quando}'), est['pequeno']))
    if e.get('a_ia_disse'):
        ia = e['a_ia_disse']
        base.append(Paragraph(_p(f'A IA disse: suporte «{ia["suporte"]}», natureza «{ia["natureza"]}»'), est['pequeno']))
    conferencia = e.get('conferencia_do_achado')
    if conferencia:
        base.append(Paragraph(_p(f'Achado conferido no original por {conferencia["rotulo"]} em {data_hora(conferencia["em_utc"])}'), est['pequeno']))
    for alt in e.get('alterado_por') or []:
        base.append(Paragraph(_p(f'Alterado por {alt["por"]} em {data_hora(alt["em_utc"])}: {alt["campo"]} de «{alt["de"]}» para «{alt["para"]}»'), est['pequeno']))
    return _caixa([*cabeca, Spacer(1, 3), lado, Spacer(1, 3), *base])


def _afirmacao(a, i, total, est, recortes, publicado):
    sinal = SINAIS[a['estado_do_suporte']]
    pub = a['trecho_publicado']
    partes = [Paragraph(f'{_p(a["identificador"])} <font size="8" color="#555555">({i}/{total})</font>', est['h2'])]
    if pub:
        partes.append(Paragraph(f'“{_p(pub["texto"])}”', est['trecho']))
        partes.append(Paragraph(_p(f'parágrafo {pub["paragrafo"]}' + (' · frase publicada parecida com a da Mesa, a pessoa confere' if pub['estado_da_ligacao'] == 'alterada' else '')), est['pequeno']))
    else:
        partes.append(Paragraph(f'“{_p(a["frase_da_mesa"])}”', est['trecho']))
        partes.append(Paragraph('Antes da publicação: frase do texto da Mesa, não a publicada.', est['pequeno']))
    enunciado = a['tipo_de_enunciado']
    partes.append(Paragraph(_p(f'Tipo de enunciado: {enunciado["rotulo"] if enunciado else "não classificado"}'), est['corpo']))
    partes.append(Paragraph(f'<b>{_p(sinal)} {_p(a["rotulo_do_estado"])}</b>', est['corpo']))
    if a['a_ia_disse']['prevalece_a_pessoa']:
        partes.append(Paragraph(_p(f'A IA disse: {a["a_ia_disse"]["rotulo"]} (a decisão da pessoa prevalece)'), est['pequeno']))
    q = a['quem_decidiu']
    partes.append(Paragraph(_p(f'Conferida por pessoa: {q["por"]}, {data_hora(q["em_utc"])}' if q['quem'] == 'pessoa' else 'Só revisão da IA, sem conferência humana'), est['pequeno']))
    if a['justificativa_do_editor']:
        j = a['justificativa_do_editor']
        partes.append(Paragraph(_p(f'Justificativa do editor: {j["tipo"].replace("_", " ")} — {j["motivo"]}'), est['pequeno']))
    for rotulo in a['faltam_rotulos']:
        partes.append(Paragraph(f'<b>Incompleta:</b> {_p(rotulo)}.', est['corpo']))
    partes.append(Paragraph(_p('Bloqueia a entrega: ' + ('sim, sem suporte documental e sem justificativa' if a['bloqueia_a_entrega'] else 'não')), est['corpo']))
    if enunciado and enunciado.get('atribuicao'):
        at = enunciado['atribuicao']
        partes.append(Paragraph(_p(f'Atribuição: {at["quem"]}' + (f', {at["onde"]}' if at['onde'] else '') + f'; identificada na matéria: {"sim" if at["identificada_na_materia"] else "não"}'), est['corpo']))
    if enunciado and enunciado.get('calculo'):
        c = enunciado['calculo']
        ops = '; '.join(f'{o["rotulo"]} = {o["valor"]}' + (f' ({o["localizador"]})' if o['localizador'] else '') for o in c['operandos'])
        partes.append(Paragraph(_p(f'Cálculo: {c["formula"]} · operandos: {ops} · resultado: {c["resultado"]} {c["unidade"]} · conferido por {enunciado["marca"]["autor"]}'), est['corpo']))
    partes.append(Paragraph('Evidências', est['h3']))
    if not a['evidencias']:
        partes.append(Paragraph('Nenhuma evidência ligada a esta afirmação.', est['pequeno']))
    for e in a['evidencias']:
        partes += [_evidencia(e, est, recortes, publicado == 'entrega'), Spacer(1, 3)]
    contra = a['o_que_os_documentos_trazem_contra'] if 'o_que_os_documentos_trazem_contra' in a else a['o_que_o_corpus_traz_contra']
    partes.append(Paragraph('O que os documentos trazem contra', est['h3']))
    partes.append(Paragraph(_p('Nada encontrado nas buscas. ' + contra['ressalva']) if contra['nada_encontrado'] else
                            _p(f'{len(contra["evidencias"])} evidência(s) de papel "contradição", listadas acima.'), est['corpo']))
    partes.append(Paragraph('Outro lado', est['h3']))
    if not a['outro_lado']['contatos']:
        partes.append(Paragraph(_p(a['outro_lado']['aviso']), est['corpo']))
    for c in a['outro_lado']['contatos']:
        k = c['contato']
        linha = f'{k["quem"]} · {data_hora(c["contatado_em"]["utc"])} · canal: {c["canal_outro"] or c["canal"]} · prazo dado: {so_data(k["prazo"]) if k["prazo"] else "não definido"}'
        if c['resposta']:
            r = c['resposta']
            linha += f' · resposta ({"literal" if r["forma"] == "literal" else "resumo"}, {so_data(r["recebida_em"])}): “{r["texto"]}”'
            if c['uso_na_materia']:
                linha += f' · na matéria: {c["uso_na_materia"]}'
        elif c['sem_resposta_ate']:
            linha += f' · sem resposta até {so_data(c["sem_resposta_ate"])}'
        else:
            linha += ' · aguardando resposta'
        partes.append(Paragraph(_p(linha), est['corpo']))
        for anterior in (c.get('respostas') or [])[:-1] if c.get('resposta') else []:  # a resposta que uma correção substituiu continua à vista
            partes.append(Paragraph(_p(f'Resposta anterior de {k["quem"]} ({"literal" if anterior["forma"] == "literal" else "resumo"}, recebida em '
                                       f'{so_data(anterior["recebida_em"])}, registrada por {anterior["registrada_por"]} em {data_hora(anterior["registrada_em_utc"])}): '
                                       f'“{anterior["texto"]}”'), est['pequeno']))
    h = a['historico']
    partes.append(Paragraph('Histórico', est['h3']))
    for v in h['versoes_da_afirmacao']:
        partes.append(Paragraph(_p(f'Versão {v["versao_do_texto"]} do texto · {v["autor"]} · {data_hora(v["em_utc"])}' + (' · reaberta' if v['reaberta'] else '')), est['pequeno']))
    for c in h['correcoes_publicadas']:
        partes.append(Paragraph(_p(f'Correção publicada em {data_hora(c["em"]["utc"])}: {c["o_que_mudou"]}'), est['pequeno']))
    if a['limitacoes']:
        partes.append(Paragraph('Limitações', est['h3']))
        partes += [Paragraph(_p(f'• {x}'), est['pequeno']) for x in a['limitacoes']]
    if a['pedido_de_ajuste_aberto'] and 'interno' == publicado:
        p = a['pedido_de_ajuste_aberto']
        partes.append(Paragraph(_p(f'! Ajuste pedido por {p["responsavel"]}: «{p["observacao"]}»'), est['corpo']))
    return partes


def _capa(modelo, est):
    c = modelo['cabecalho']
    r = modelo['resumo']
    g = modelo.get('geracao') or {}
    v = modelo.get('vlado') or {}
    pub = c['publicacao']
    itens = [Paragraph('Dossiê de verificação', est['h1']),
             Paragraph(_p(f'{_rotulo_da_versao(modelo).capitalize()} · versão {_numero(modelo)} · {c["titulo"]}'), est['h2'])]
    if c.get('exemplo'):
        itens.append(_caixa([Paragraph(f'<b>{_p(c["aviso_do_exemplo"])}</b>', est['caixa'])]))
        itens.append(Spacer(1, 4))
    if c['antes_da_publicacao']:
        itens.append(_caixa([Paragraph(_p(c['aviso_antes_da_publicacao']), est['caixa'])]))
        itens.append(Spacer(1, 4))
    linhas = [['Apuração', modelo['caso']], ['Versão do texto na Mesa', str(c['versao_do_texto_na_mesa'])], ['Corpus', c['corpus_id']],
              ['SHA-256 do manifesto', hash_em_grupos(c['manifesto_sha256'])], ['Snapshot', hash_em_grupos(c['snapshot_sha256']) or 'não registrado'],
              ['Análises usadas', ', '.join(c['rodadas_usadas']) or 'nenhuma'], ['Vlado', f'prompts {v.get("versao_dos_prompts", "?")}' + (f' · commit {v["commit"]}' if v.get('commit') else '')]]
    ia = c.get('ia_como_informada_no_registro_da_rodada') or {}
    for rodada, info in ia.items():
        linhas.append([f'IA ({rodada})', 'como informado no registro da análise: ' + (', '.join(f'{k} {val}' for k, val in info.items()) if info else 'não registrado')])
    if pub:
        linhas += [['Veículo', pub['veiculo']], ['Autores', ', '.join(pub['autores'])], ['URL', pub['url']], ['Publicada em', data_hora(pub['publicado_em']['utc'])],
                   ['SHA-256 do texto publicado', hash_em_grupos(pub['texto_sha256'])]]
    linhas += [['Gerado por', g.get('gerado_por', 'não registrado')], ['Gerado em', data_hora(modelo['gerado_em_utc'])]]
    if g.get('destinatario'):
        linhas.append(['Para', g['destinatario']])
    itens.append(_tabela([[Paragraph(f'<b>{_p(a)}</b>', est['pequeno']), Paragraph(_p(b), est['mono'] if 'SHA' in a or a == 'Snapshot' else est['pequeno'])] for a, b in linhas],
                         [45 * mm, LARGURA - 45 * mm], [('LINEBELOW', (0, 0), (-1, -1), 0.25, colors.HexColor('#CCCCCC'))]))
    itens += [Spacer(1, 6), Paragraph('Resumo da apuração', est['h2'])]
    pe = r['por_estado']
    itens.append(Paragraph(_p(f'{r["afirmacoes"]} afirmações: {pe["sustentada"]} sustentadas, {pe["parcial"]} com suporte parcial, '
                              f'{pe["sem_suporte_documental"]} sem suporte documental, {pe["apoiada_em_fonte_protegida"]} apoiadas em fonte protegida, {pe["ajuste_pedido"]} com ajuste pedido. '
                              f'Incompletas: {r["incompletas"]}. Bloqueiam a entrega: {r["bloqueiam_a_entrega"]}. Outro lado: {r["outro_lado"]["procurados"]} procurados, {r["outro_lado"]["responderam"]} responderam.'), est['corpo']))
    itens.append(Paragraph(_p(f'Documentos usados: {r["documentos_usados"]} · páginas citadas: {r["paginas_citadas"]} · páginas conferidas no original: '
                              f'{r["paginas_conferidas_no_original"]}' + (f' · afirmações fora da publicação: {r["fora_da_publicacao"]}' if r['fora_da_publicacao'] else '')), est['corpo']))
    faltando = sem_glifo(modelo)
    if faltando:
        itens.append(Paragraph(_p('Caracteres que a fonte deste PDF não tem aparecem como ‹U+XXXX› (' + ', '.join(f'U+{ord(c):04X}' for c in sorted(faltando)[:12]) +
                                  '): o dossie.json do pacote traz o texto literal.'), est['pequeno']))
    itens += [Spacer(1, 6), Paragraph('Declarações fixas', est['h2'])]
    itens.append(_caixa([Paragraph(_p(d['texto']), est['caixa']) for d in modelo['declaracoes_fixas']]))
    return itens


def _do_site(c, antes=' ') -> str:
    """O site da lista de sites em que a captura foi feita e a versão da lista (P63); capturas antigas não trazem a versão."""
    if not c.get('dominio'):
        return ''
    return f'{antes}site {c["dominio"]}' + (f', lista de sites v{c["versao_dos_sites"]}' if c.get('versao_dos_sites') else '')


def _anexo_e(e, est):
    """Anexo E, só da versão de entrega: quantas tarjas há, de que tipo e quem as marcou; as desfeitas, com o motivo. Nunca o que foi tarjado."""
    itens = [Paragraph('Anexo E · Tarjas', est['h2']), Paragraph(_p(e['aviso']), est['corpo'])]
    if not e['tarjas']:
        itens.append(Paragraph('Nenhuma tarja foi aplicada.', est['pequeno']))
    for t in e['tarjas']:
        quem = 'marcada pelo editor' if t['origem'] == 'editor' else 'automática'
        itens.append(Paragraph(_p(f'{t["ordem"]}. {t["rotulo"]} · {quem} · {t["ocorrencias"]} ocorrência(s)'), est['pequeno']))
    itens.append(Paragraph(_p(f'Total: {e["total_de_ocorrencias"]} ocorrência(s) tarjada(s).'), est['corpo']))
    for r in e['revertidas']:
        itens.append(Paragraph(_p(f'Tarja automática desfeita ({r["rotulo"]}) por {r["revertida_por"]} em {data_hora(r["revertida_em_utc"])}: {r["motivo"]}'), est['pequeno']))
    return itens


def _anexos(modelo, est):
    a = modelo['anexos']
    itens = [PageBreak(), Paragraph('Anexo A · Documentos citados', est['h2'])]
    for d in a['documentos']:
        nome = d['rotulo'] or f'{d["documento_id"]} · {d["nome"]}'
        origem = d['origem']
        itens.append(Paragraph(f'<b>{_p(nome)}</b>', est['caixa']))
        itens.append(Paragraph(_p((f'Natureza, órgão e recebimento: {OMITIDO.lower()} · origem: {origem["rotulo"]} · ' if d['rotulo'] and d['natureza'] is None and d['origem'] == {'tipo': 'fonte_protegida', 'rotulo': 'Fonte protegida'} else
                                  f'Natureza: {d["natureza"] or "não informada"} · órgão: {d["orgao"] or "não informado"} · origem: {origem["rotulo"] if origem else "não registrada"} · ') +
                                  f'recebido: {data_hora(d["recebido_no_vlado"]["recebido_em_utc"]) if d["recebido_no_vlado"] else "não registrado"} · páginas: {d["paginas"] if d["paginas"] is not None else "—"} '
                                  f'(OCR: {d["paginas_ocr"]}, conferidas: {d["paginas_conferidas"]})'), est['pequeno']))
        itens.append(Paragraph(_p('SHA-256 do original: ' + hash_em_grupos(d['hash_do_original'])), est['mono']) if d['hash_do_original'] else
                     Paragraph(_p('SHA-256 do original: ' + OMITIDO.lower()), est['pequeno']))
        if d['hash_do_derivado']:
            itens.append(Paragraph(_p('SHA-256 do derivado: ' + hash_em_grupos(d['hash_do_derivado'])), est['mono']))
        itens.append(Spacer(1, 3))
    itens.append(Paragraph('Anexo B · Capturas web', est['h2']))
    if not a['capturas_web']:
        itens.append(Paragraph('Nenhuma captura web citada.', est['pequeno']))
    for c in a['capturas_web']:
        itens.append(Paragraph(_p(f'{c["documento_id"]} · {c["url_final"]} · {data_hora(c["acessado_em_utc"])} · status {c["status_http"]}{_do_site(c, " · ")} · {c["nota"]}'), est['pequeno']))
    itens.append(Paragraph('Anexo C · Pedidos de LAI e contatos do outro lado', est['h2']))
    cc = a['pedidos_de_lai_e_contatos']
    for c in cc['contatos_do_outro_lado']:
        itens.append(Paragraph(_p(f'{c["contato"]["quem"]} · {data_hora(c["contatado_em"]["utc"])} · {c["situacao"].replace("_", " ")} · afirmações: {", ".join(c["afirmacoes"]) or "nenhuma"}'), est['pequeno']))
    for p in cc['pedidos_de_lai']:
        prazo = (p.get('proximo_prazo') or {}).get('data')
        itens.append(Paragraph(_p(f'Pedido de LAI {p["id"]} · {p["orgao"]} · situação: {p["situacao"]}' + (f' · próximo prazo: {so_data(prazo)}' if prazo else '')), est['pequeno']))
    if not cc['contatos_do_outro_lado'] and not cc['pedidos_de_lai']:
        itens.append(Paragraph('Nenhum contato do outro lado nem pedido de LAI registrados.', est['pequeno']))
    if a.get('tarjas'):
        itens += _anexo_e(a['tarjas'], est)
    itens.append(Paragraph('Anexo D · Como conferir', est['h2']))
    itens += [Paragraph('Calcule o SHA-256 de cada arquivo e compare com o hash listado.', est['corpo']),
              Paragraph('Windows: <font name="DejaVuMono">certutil -hashfile &lt;arquivo&gt; SHA256</font>', est['corpo']),
              Paragraph('Linux e macOS: <font name="DejaVuMono">sha256sum &lt;arquivo&gt;</font>', est['corpo']),
              Paragraph('O pacote traz um hashes.txt com o hash de cada arquivo; o hash do próprio pacote (.zip) não pode estar dentro dele e vem no registro da geração, fora do pacote.', est['pequeno'])]
    arquivos = (modelo.get('pacote') or {}).get('arquivos') or []
    for f in arquivos:
        itens.append(Paragraph(_p(f'{f["caminho"]}  {hash_em_grupos(f["sha256"])}'), est['mono']))
    for n in (modelo.get('pacote') or {}).get('nao_incluidos') or []:
        itens.append(Paragraph(_p(f'Não incluído: {n["documento_id"]} — {n["texto"]}'), est['pequeno']))
    return itens


def campos_do_pdf(modelo) -> list[str]:
    """Os textos que o PDF tem de trazer do modelo (para o teste que compara o PDF com o JSON): identificadores, estados, trechos, hashes, contatos."""
    saida = [modelo['cabecalho']['titulo'], modelo['caso']]
    for a in modelo['afirmacoes']:
        saida += [a['identificador'], a['rotulo_do_estado'], (a['trecho_publicado'] or {}).get('texto') or a['frase_da_mesa']]
        saida += a['faltam_rotulos']
        for e in a['evidencias']:
            if e.get('disponivel'):
                saida += [e['trecho'], hash_em_grupos(e['hash_do_original'])]
                saida.append((e['documento']['rotulo'] or e['documento']['nome']))
        saida += [c['contato']['quem'] for c in a['outro_lado']['contatos']]
    return saida


def gerar_pdf(modelo: dict, recortes: dict | None = None) -> bytes:
    """O PDF do dossiê. ``recortes``: ``{chave_do_recorte(documento, página, trecho): bytes do PNG}`` já prontos (feitos no processo isolado)."""
    est = _estilos()
    recortes = recortes or {}
    buffer = io.BytesIO()
    gerado = data_hora(modelo['gerado_em_utc'])

    class Canvas(_Numerado):
        _gerado = gerado

    doc = BaseDocTemplate(buffer, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm, bottomMargin=20 * mm, invariant=1,
                          title=seguro(f'Dossiê de verificação · {modelo["cabecalho"]["titulo"]}'), author='Vlado', creator='Vlado',
                          pageCompression=1)
    doc.addPageTemplates([PageTemplate(id='p', frames=[Frame(20 * mm, 20 * mm, LARGURA, A4[1] - 40 * mm, id='f', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)],
                                       onPage=_cabecalho(modelo))])
    historia = _capa(modelo, est)
    afirmacoes = modelo['afirmacoes']
    historia += [PageBreak(), Paragraph('Afirmações', est['h1'])]
    if not afirmacoes:
        historia.append(Paragraph('O texto ainda não tem afirmações a conferir.', est['corpo']))
    for i, a in enumerate(afirmacoes, 1):
        partes = _afirmacao(a, i, len(afirmacoes), est, recortes, modelo['versao'])
        historia += [KeepTogether(partes[:3])] + partes[3:] + [Spacer(1, 8)]
    historia += _anexos(modelo, est)
    doc.build(historia, canvasmaker=Canvas)
    return buffer.getvalue()
