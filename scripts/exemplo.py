"""Apuração de exemplo do primeiro uso (item 8, PROD-10; docs/design/componentes.md#primeiro-uso).

Uma apuração pronta, por pessoa, montada de um pacote fixo e versionado (``modelos/exemplo/campo_verde``) pelos
caminhos reais de gravação, sem modelo e sem rede: o cadastro com as leituras já feitas (cadastrar_documentos.publicar),
a rodada (nova_rodada.criar_rodada), os achados r1_busca, r2_revisao e r3_sintese (registros_achados.publicar, com os
validadores de sempre) e o índice g1, a sugestão da IA aberta (sugestoes_quadros) e a diligência (diligencias). Cada
cópia é da pessoa: caso, rodada e hashes próprios.

**Pacote.** ``pacote.json`` traz a versão e o SHA-256 de cada arquivo; ``conteudo.json``, a pergunta, os achados,
a revisão, o briefing, a sugestão, a diligência e o texto da matéria; ``documentos/``, os PDFs de
``dados_sinteticos.py``, gerados uma vez (o digitalizado não sai igual byte a byte em outra geração). A leitura por
OCR do digitalizado é congelada em ``ocr_medicao.json``, gerado num ambiente com Tesseract
(``gerar_pacote_exemplo.py --ocr``); sem ela, o digitalizado entra como página sem texto, que é o que ela é sem OCR:
o OCR nunca é inventado.

**Marca.** ``casos/<caso>/exemplo.json`` ({conta, versao_pacote, pacote_sha256}) é a marca conferida no servidor
(``marca``); o catálogo leva ``exemplo: true``. O manifesto do corpus não muda, porque a rodada o congela.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import tempfile
import uuid

from comum import ROOT, VERSAO_MESA, dentro, escrever_json, ler_json, sha256

PACOTE = ROOT / 'modelos' / 'exemplo' / 'campo_verde'
MARCA = 'exemplo.json'
AUTOR = 'Apuração de exemplo'
FERRAMENTA = 'scripts/exemplo.py (pacote fixo, sem modelo)'


MAPA_DO_PACOTE = 'mapa_paginas.json'


def mapeador_do_pacote(pasta: Path = PACOTE, medir=None):
    """The page measurer of the example's round: the map frozen in the package (``mapa_paginas.json``, listed with its
    hash in pacote.json), by the PDF's hash, instead of a new isolated process per PDF (43 to 130 s by HTTP; Maestro).
    A PDF that is not in the map, or a map from another extractor version, is measured as in any round (``medir``)."""
    import extrair_pdf
    descricao = pacote(pasta)
    medir = medir or _medir_de_verdade
    mapas = {}
    if MAPA_DO_PACOTE in descricao['arquivos']:
        dados = ler_json(Path(pasta) / MAPA_DO_PACOTE)
        if dados.get('versao_extrator') == extrair_pdf.VERSAO_EXTRATOR:
            mapas = {d['sha256']: d['mapa'] for d in dados['documentos'].values()}

    def mapear(pdf):
        return mapas.get(sha256(Path(pdf))) or medir(pdf)
    return mapear


def _medir_de_verdade(pdf):
    import nova_rodada
    return nova_rodada.mapear_paginas(pdf)


def pacote(pasta: Path = PACOTE) -> dict:
    """The package, checked file by file against ``pacote.json``. ValueError when a file is missing or differs."""
    pasta = Path(pasta)
    descricao = ler_json(pasta / 'pacote.json')
    for relativo, esperado in sorted(descricao['arquivos'].items()):
        caminho = pasta / relativo
        if not caminho.is_file() or sha256(caminho) != esperado:
            raise ValueError(f'Pacote do exemplo divergente: {relativo}.')
    conteudo = ler_json(pasta / 'conteudo.json')
    # N1 of the Coruja on fd1a1b9: a frozen OCR reading counts only when listed, with its hash checked above.
    for documento in conteudo['documentos']:
        if documento.get('ocr') and (pasta / documento['ocr']).exists() and documento['ocr'] not in descricao['arquivos']:
            raise ValueError(f'Pacote do exemplo divergente: {documento["ocr"]} fora do pacote.json.')
    return {'versao': descricao['versao'], 'sha256': sha256(pasta / 'pacote.json'), 'pasta': pasta,
            'conteudo': conteudo, 'arquivos': frozenset(descricao['arquivos'])}


def novo_id() -> str:
    """A new case id: a deleted case's id is never reused in the accounts mode."""
    return 'exemplo_' + uuid.uuid4().hex


def marca(root: Path, caso: str):
    """The example mark of ``caso`` ({conta, versao_pacote, pacote_sha256}), or None for a real case."""
    try:
        valor = ler_json(dentro(root, f'casos/{caso}/{MARCA}'))
    except (OSError, ValueError):
        return None
    return valor if isinstance(valor, dict) and valor.get('esquema') == 1 else None


def _resultado_ocr(pdf: Path, ident: str, destino: Path, ocr: dict) -> dict:
    """The frozen OCR reading of the scanned page, written as the extraction would (extrair_pdf), and its result."""
    linhas = ocr['linhas']
    origem = {str(n): 'ocr' for n in range(1, len(linhas) + 1)}
    metodo = (f"Leitura por OCR congelada no pacote de exemplo ({ocr['motor']} {ocr['versao']}, gerada em "
              f"{ocr['gerado_em']}); sem correcao editorial.")
    corpo = [f'# {ident} - copia textual de trabalho', '', f'Original: {pdf.name}', f'SHA-256 do PDF: {sha256(pdf)}',
             f'Metodo: {metodo}', 'Origem do texto por pagina (texto_nativo ou ocr): '
             + '; '.join(f'{n}=ocr' for n in origem), 'Pagina = posicao fisica no PDF. Linhas = copia de trabalho, nao o original.',
             'Paginas com origem ocr foram reconhecidas automaticamente e podem conter erros; conferir o original.', '']
    for numero, pagina in enumerate(linhas, 1):
        corpo += [f'## {ident} - pagina PDF {numero}', '']
        corpo += [f'[L{i:04d}] {texto}' for i, texto in enumerate(pagina, 1)] + ['']
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes('\n'.join(corpo).encode('utf-8'))
    paginas = list(range(1, len(linhas) + 1))
    return {'estado': 'extraido', 'paginas_pdf': len(linhas), 'paginas_com_texto': len(linhas),
            'paginas_texto_nativo': [], 'paginas_ocr': paginas, 'paginas_sem_texto': [], 'paginas_com_erro': [],
            'ocr': True, 'ocr_tentado': True,
            'ocr_motor': {'motor': ocr['motor'], 'versoes': {ocr['motor']: ocr['versao']}, 'idiomas': ocr.get('idiomas', 'por'),
                          'avisos': [], 'paginas_giradas_antes': [], 'paginas_tesseract_direto': []},
            'protegido': False, 'paginas_origem': origem, 'conferencia_humana': 'nao_realizada', 'metodo': metodo,
            'versao_extrator': __import__('extrair_pdf').VERSAO_EXTRATOR}


def _cadastrar(root: Path, caso: str, dados: dict) -> None:
    """The three documents with their readings already made: the native ones by pypdf (no OCR), the scanned one by
    the frozen OCR of the package, or as a page without text when the package has none."""
    import cadastrar_documentos as cadastro
    import extrair_pdf
    import fontes_web
    conteudo, pasta = dados['conteudo'], dados['pasta']
    fontes = [pasta / d['arquivo'] for d in conteudo['documentos']]
    plano = cadastro.planejar(root, caso, fontes, titulo=conteudo['titulo'], natureza='sinteticos', novo=True,
                              fontes_web=fontes_web.definir_modo())
    with tempfile.TemporaryDirectory(prefix='vlado_exemplo_') as temporaria:
        trabalho = Path(temporaria)
        cadastro.preparar_copias(plano, trabalho)
        resultados = {}
        for item, documento in zip(plano['itens'], conteudo['documentos']):
            if not item['extrair']:
                continue
            tarefa = cadastro.tarefa(root, plano, item, trabalho)
            destino, copia = Path(tarefa['destino']), trabalho / item['copia']
            congelada = pasta / documento['ocr'] if documento.get('ocr') in dados['arquivos'] else None
            if congelada is not None:
                resultado = _resultado_ocr(copia, tarefa['identificador'], destino, ler_json(congelada))
            else:
                destino.parent.mkdir(parents=True, exist_ok=True)
                resultado = extrair_pdf.extrair_pdf(copia, tarefa['identificador'], destino, ocr_ativo=False)
            resultados[item['indice']] = {'resultado': resultado,
                                          'derivado': destino.relative_to(trabalho).as_posix() if destino.exists() else None}
        with cadastro._trava(root, operacao='cadastro'):
            cadastro.publicar(root, plano, trabalho, resultados, ligar=False)


def referencia_da_conversa(caso, nativa) -> str:
    """The conversation-scoped reference of an index passage, as the Mesa gives it (codex_apuracao, acao=buscar)."""
    import hashlib
    return hashlib.sha256(f'{caso}/R001/sqlite/{nativa}'.encode()).hexdigest()


def _evidencia(root, caso, identificador, valor, documento_id):
    """An indexed evidence of the example's round, by the literal search of its passage (as fluxo_codex.evidence)."""
    from indice_sqlite import pesquisar
    resposta = pesquisar(root, caso, 'R001', valor['busca'], documentos=[documento_id])
    for hit in resposta['resultados']:
        linhas = hit['trecho'].splitlines()
        posicao = next((i for i, linha in enumerate(linhas) if valor['trecho'] in linha), None)
        if posicao is None:
            continue
        linha = hit['linha_inicio'] + posicao
        return {'id': identificador, 'documento_id': hit['documento_id'], 'modo': 'indexada',
                'original': hit['original'], 'original_sha256': hit['original_sha256'],
                'fonte_textual': hit['fonte_textual'], 'fonte_sha256': hit['fonte_sha256'],
                'indice': {'geracao': 'v1', 'referencia': hit['referencia'], 'indice_id': resposta['indice_id'],
                           'banco_sha256': resposta['banco_sha256']},
                'localizador': {'tipo': 'linhas', 'pagina_pdf': hit['pagina_pdf'], 'linha_inicio': linha,
                                'linha_fim': linha, 'descricao': ''},
                'trecho': valor['trecho'], 'atribuicao': valor['atribuicao'],
                'contexto': 'Documento fictício da apuração de exemplo.', 'limitacoes': 'Documento fictício.'}
    raise ValueError(f'Pacote do exemplo: trecho não localizado no índice ({valor["busca"]}).')


def _artefato(run, data, nome, tipo, texto, etapa):
    caminho = run / nome
    caminho.write_bytes(texto.encode('utf-8'))
    data['artefatos'].append({'arquivo': nome, 'sha256': sha256(caminho), 'tipo': tipo})
    next(p for p in reversed(data['procedencia']) if p['etapa'] == etapa)['artefatos'].append(nome)


def _procedencia(etapa):
    return {'etapa': etapa, 'artefatos': [], 'ferramentas': [FERRAMENTA], 'modelo_informado_ou_observado': None}


def _achados(root: Path, caso: str, conteudo: dict) -> dict:
    """r1_busca, r2_revisao and r3_sintese of the example's round, the open suggestion and the findings index."""
    from copy import deepcopy
    from indice_achados import construir
    from registros_achados import publicar
    import sugestoes_quadros
    run = root / 'execucoes' / caso / 'R001'
    documentos = ler_json(run / f'entradas/casos/{caso}/manifesto.json')['documentos']
    data = {'esquema': 1, 'caso_id': caso, 'rodada': 'R001', 'snapshot_sha256': sha256(run / 'snapshot.json'),
            'revisao': 'r1_busca', 'anterior': None, 'achados': [], 'evidencias': [], 'vinculos': [],
            'revisoes_assistidas': [], 'destinos': [], 'conferencias_humanas': [],
            'verificacao_externa': {'estado': 'nao_realizada', 'relato': None,
                                    'limitacao': 'Apuração de exemplo com documentos fictícios; sem verificação externa.'},
            'procedencia': [_procedencia('busca')], 'artefatos': []}
    for achado in conteudo['achados']:
        data['achados'].append({'id': achado['id'], 'subquestao': achado['subquestao'], 'versoes': [
            {'versao': 1, 'redacao': achado['redacao'], 'natureza': achado['natureza'], 'limitacoes': achado['limitacoes']}]})
        for valor in achado['evidencias']:
            eid = f'E{len(data["evidencias"]) + 1:03d}'
            data['evidencias'].append(_evidencia(root, caso, eid, valor, documentos[valor['documento']]['id']))
            data['vinculos'].append({'achado_id': achado['id'], 'versao': 1, 'evidencia_id': eid, 'papel': valor['papel'],
                                     'justificativa': valor['justificativa']})
    _artefato(run, data, 'saidas/04_evidencias_brutas.md', 'evidencias',
              ' '.join(e['id'] for e in data['evidencias']) + ' · documentos fictícios da apuração de exemplo.', 'busca')
    _artefato(run, data, 'saidas/05_cruzamentos_brutos.md', 'cruzamentos',
              ' '.join(f'{a["id"]}@v1' for a in data['achados']) + ' · achados da apuração de exemplo.', 'busca')
    recibo = publicar(root, caso, 'R001', data)

    revisao = deepcopy(data)
    revisao.update(revisao='r2_revisao', anterior={'revisao': 'r1_busca', 'registros_sha256': recibo['manifesto']['registros_sha256']})
    revisao['procedencia'].append(_procedencia('revisao'))
    for item in conteudo['revisoes']:
        ligadas = [v['evidencia_id'] for v in revisao['vinculos'] if v['achado_id'] == item['achado_id']]
        revisao['revisoes_assistidas'].append({'achado_id': item['achado_id'], 'versao': 1, 'suporte': item['suporte'],
                                               'motivo': item['motivo'], 'fontes_reabertas': ligadas,
                                               'limitacoes': 'Revisão pela mesma IA, semeada no pacote de exemplo.',
                                               'acao': item['acao']})
    _artefato(run, revisao, 'saidas/06_revisao_assistida.md', 'revisao',
              '; '.join(f'{r["achado_id"]}@v1 {r["suporte"]}' for r in revisao['revisoes_assistidas']), 'revisao')
    _artefato(run, revisao, 'saidas/07_achados_revisados.md', 'achados_revisados',
              ' '.join(f'{a["id"]}@v1' for a in revisao['achados']), 'revisao')
    recibo = publicar(root, caso, 'R001', revisao)

    sintese = deepcopy(revisao)
    sintese.update(revisao='r3_sintese', anterior={'revisao': 'r2_revisao', 'registros_sha256': recibo['manifesto']['registros_sha256']})
    sintese['procedencia'].append(_procedencia('sintese'))
    referencias = {e['id']: referencia_da_conversa(caso, e['indice']['referencia']) for e in sintese['evidencias']}
    texto = '\n'.join(conteudo['briefing'])
    for eid, referencia in referencias.items():
        texto = texto.replace('{' + eid + '}', referencia)
    _artefato(run, sintese, 'saidas/08_briefing.md', 'briefing', texto + '\n', 'sintese')
    for posicao, item in enumerate(sintese['revisoes_assistidas'], 1):
        incluido = item['suporte'] == 'sustentado'
        sintese['destinos'].append({'achado_id': item['achado_id'], 'versao': 1,
                                    'destino': 'incluido' if incluido else 'pendencia',
                                    'motivo': 'Sustentado na revisão.' if incluido else 'Sem suporte no texto pesquisável.',
                                    'briefing': 'saidas/08_briefing.md' if incluido else None,
                                    'revisao_suporte': posicao if incluido else None})
    # The package's suggestion passes the same passage check as the model's (B of the Lume's pass on the preview: the
    # name cited a passage that did not name it). A refusal is a broken package: the set-up stops, nothing is hidden.
    _, recusados = sugestoes_quadros.conferir_pedidos([conteudo['sugestao']], sintese)
    if recusados:
        raise ValueError(f'Pacote do exemplo: sugestão recusada ({recusados[0]["codigo"]}).')
    sugestoes_quadros.gravar(run, sintese, [conteudo['sugestao']], VERSAO_MESA)  # before publishing, as the Mesa does
    recibo = publicar(root, caso, 'R001', sintese)
    construir(root, caso, 'R001', 'r3_sintese', 'g1')
    return {'registros_sha256': recibo['manifesto']['registros_sha256'], 'dados': sintese,
            'briefing_sha256': sha256(run / 'saidas/08_briefing.md'), 'briefing': texto + '\n'}


def _diligencia(root, caso, conteudo, publicado, conta=None):
    import diligencias
    item = conteudo['diligencia']
    diligencias.salvar(root, {'caso': caso, 'requisicao_id': uuid.uuid4().hex, 'autor': AUTOR,
                              'origem': {'tipo': 'ia', 'rodada': 'R001', 'revisao': 'r3_sintese',
                                         'registros_sha256': publicado['registros_sha256'],
                                         'achado_id': item['achado_id'], 'achado_versao': 1},
                              'acao': item['acao'], 'responsavel': item['responsavel'], 'prazo': item['prazo']},
                       'criar', conta=conta)


def _quadros(root, caso, conteudo, publicado):
    """The hypothesis, the dated event and the small table of the example (item 12 of the Lume's pass: the boards are
    not empty), by the declared example author, each linked to the published passage that says what it says. The
    package test holds every word, date and value against the passage it cites."""
    import hipoteses
    import linha_tempo
    import tabelas_apuracao

    def criar(modulo, item, *campos):
        vinculos = [{'referencia': {'tipo': 'ia', 'caso_id': caso, 'rodada': 'R001', 'revisao': 'r3_sintese',
                                    'registros_sha256': publicado['registros_sha256'], 'evidencia_id': v['evidencia']},
                     **{k: v[k] for k in ('papel', 'suporte', 'natureza', 'justificativa')}} for v in item['evidencias']]
        modulo.salvar(root, {'caso': caso, 'requisicao_id': uuid.uuid4().hex, 'autor': AUTOR, 'evidencias': vinculos,
                             **{c: item[c] for c in campos}}, 'criar')
    quadros = conteudo['quadros']
    criar(hipoteses, quadros['hipotese'], 'enunciado', 'lacunas')
    criar(linha_tempo, quadros['acontecimento'], 'descricao', 'datas')
    criar(tabelas_apuracao, quadros['tabela'], 'titulo', 'descricao', 'colunas', 'linhas')


def _conferencia(root, caso, conteudo, publicado):
    """The finding checked in the original, by the declaredly fictitious person of the example (Maestro's decision:
    origin pacote_de_exemplo, only here and only in a case with the example mark)."""
    import revisao_humana
    item = conteudo['conferencia']
    revisao_humana.salvar_do_exemplo(root, caso, 'R001', 'r3_sintese', achado_id=item['achado_id'], achado_versao=1,
                                     registros_sha256=publicado['registros_sha256'], estado='conferida_no_original',
                                     observacao=item['observacao'])


def _texto_da_materia(root, caso, conteudo, publicado):
    """The story text with three seeded signals (com fonte, exagero, sem fonte). The fourth, revisada, appears when
    the person reviews a sentence: only people review, and the authorship core is not touched (Maestro's decision).
    The text is declared by the example, never by a person (``autor``)."""
    import conferencia_redacao
    materia = conteudo['texto_materia']
    registro = conferencia_redacao.criar(root, {'caso': caso, 'requisicao_id': uuid.uuid4().hex, 'autor': AUTOR,
                                                'titulo': materia['titulo'],
                                                'texto': ' '.join(f['texto'] for f in materia['frases'])})
    evidencias = {e['id']: e for e in publicado['dados']['evidencias']}
    vinculos = {v['evidencia_id']: v for v in publicado['dados']['vinculos']}
    afirmacoes = registro['estado']['afirmacoes']
    for frase in materia['frases']:
        if not frase.get('evidencia'):
            continue
        afirmacao = next(a for a in afirmacoes if a['texto'].strip() == frase['texto'])
        evidencia = evidencias[frase['evidencia']]
        natureza = next(a['versoes'][-1]['natureza'] for a in publicado['dados']['achados']
                        if a['id'] == vinculos[evidencia['id']]['achado_id'])
        registro = conferencia_redacao.vincular(root, {
            'caso': caso, 'requisicao_id': uuid.uuid4().hex, 'autor': AUTOR, 'id': registro['id'],
            'anterior_sha256': registro['sha256'], 'afirmacao_id': afirmacao['id'],
            'evidencias': [{'referencia': {'tipo': 'ia', 'caso_id': caso, 'rodada': 'R001', 'revisao': 'r3_sintese',
                                           'registros_sha256': publicado['registros_sha256'],
                                           'evidencia_id': evidencia['id']},
                            'papel': 'suporte', 'suporte': 'sustentado', 'natureza': natureza,
                            'justificativa': 'Trecho do documento fictício da apuração de exemplo.'}]})
    return registro


def _conversa(root, caso, conta, conteudo, publicado) -> str:
    """The finished conversation of the ready analysis (Lume's request): the question, the sources read (one 'fonte' per
    cited passage, taken from the index without spending the reading ceiling) and the published answer, as a Mesa run
    leaves them; and the round's execution record, which the continuity and the cost history read. Nothing billed:
    no usage event and no cost per round."""
    import codex_apuracao
    from indice_sqlite import ler_passagem
    agora = datetime.now(timezone.utc).isoformat()
    run = root / 'execucoes' / caso / 'R001'
    manifesto = ler_json(run / f'entradas/casos/{caso}/manifesto.json')
    nomes = {d['id']: d.get('nome_recebido') for d in manifesto['documentos']}
    identificador = uuid.uuid4().hex
    situacao = codex_apuracao.montar_situacao('concluido')
    meta = {'id': identificador, 'caso': caso, 'titulo': conteudo['pergunta'][:120], 'corpus_id': manifesto['corpus_id'],
            'criada_em_utc': agora, 'estado': 'concluido', 'situacao': situacao, 'thread_id': None, 'rodadas': ['R001'],
            'turn_id': None, 'modelo': None, 'dono': None, 'politica': 'read-only; on-request; sem web/conectores/shell',
            'conta': None, 'pergunta_atual': conteudo['pergunta'], 'rodada_pergunta': 'R001', 'rodada': 'R001',
            'retomadas': 0, 'exemplo': True}
    if isinstance(conta, str) and re.fullmatch(r'[0-9a-f]{16}', conta):
        meta['criada_por'] = conta
    eventos = [('pergunta', {'texto': conteudo['pergunta']}),
               ('escopo', {'caso': caso, 'rodada': 'R001', 'corpus_id': manifesto['corpus_id'], 'modelo': None,
                           'instrucoes': None})]
    lidas, vistas = [], set()
    for evidencia in publicado['dados']['evidencias']:
        indice = evidencia['indice']
        if indice['referencia'] in vistas:  # N1 of the Coruja on 4c32b39: one source per passage
            continue
        vistas.add(indice['referencia'])
        passagem = dict(ler_passagem(root, caso, 'R001', indice['referencia'], registrar=False)['passagem'])
        passagem.update(referencia=referencia_da_conversa(caso, indice['referencia']), referencia_sqlite=indice['referencia'],
                        rodada='R001', caso_id=caso, geracao='v1', indice_id=indice['indice_id'],
                        banco_sha256=indice['banco_sha256'], nome_documento=nomes.get(passagem.get('documento_id')))
        eventos.append(('fonte', passagem))
        lidas.append(passagem)
    publicacao = {'caso': caso, 'rodada': 'R001', 'revisao': 'r3_sintese', 'geracao': 'g1',
                  'achados': len(publicado['dados']['achados']), 'estado': 'verificado',
                  'registros_sha256': publicado['registros_sha256']}
    eventos += [('publicacao', publicacao),
                ('resposta', {'item': 'publicada-R001', 'texto': publicado['briefing'], 'fase': 'final_answer',
                              'rodada': 'R001', 'publicada': True, 'sha256': publicado['briefing_sha256'],
                              'arquivo': f'execucoes/{caso}/R001/saidas/08_briefing.md'}),
                ('estado', {'estado': 'concluido', 'situacao': 'concluido', 'mensagem': situacao['mensagem'],
                            'causa': None, 'retomavel': False})]
    pasta = root / 'conversas' / identificador
    pasta.mkdir(parents=True)
    escrever_json(pasta / 'conversa.json', meta, exclusivo=True)
    linhas = [json.dumps({'seq': n, 'em_utc': agora, 'tipo': tipo, 'dados': dados}, ensure_ascii=False)
              for n, (tipo, dados) in enumerate(eventos, 1)]
    (pasta / 'eventos.jsonl').write_bytes(('\n'.join(linhas) + '\n').encode('utf-8'))
    codex_apuracao.indexar_conversa(root, caso, identificador)
    escrever_json(run / 'saidas' / 'codex_execucao.json',
                  {**meta, 'finalizada_em_utc': agora, 'referencias_lidas': lidas, 'etapas_sem_registro': [],
                   'referencias_pendentes': [], 'publicacao_achados': publicacao, 'etapas_validadas': {},
                   'comparativo': None, 'uso_tokens': {}, 'modelos_informados': [], 'conferencia_humana': 'nao_realizada',
                   'revisao_ia_independente': False,
                   'contaminacao_conhecida': 'apuração de exemplo montada de um pacote fixo, sem modelo'}, exclusivo=True)
    return identificador


class Interrompida(Exception):
    """The set-up was told to stop (the server is closing): it stops between two steps and writes nothing more."""


def montar(root: Path, conta: str, *, caso: str | None = None, mapear=None, pasta: Path = PACOTE, parar=None) -> dict:
    """Seed the example of ``conta`` in ``root``: documents, round, findings, suggestion, boards and follow-up, with its mark.
    No model and no network. Returns {caso, versao_pacote}. ValueError with the reason. ``parar``: a callable checked
    between the steps; when it says True, Interrompida, and nothing more is written (what was made stays for the
    next start to discard, as after a stop of the process)."""
    from nova_rodada import criar_rodada

    def conferir():
        if parar is not None and parar():
            raise Interrompida(caso)
    dados = pacote(pasta)
    conteudo = dados['conteudo']
    caso = caso or novo_id()
    conferir()
    _cadastrar(root, caso, dados)
    conferir()
    escrever_json(root / 'casos' / caso / MARCA, {'esquema': 1, 'conta': conta, 'versao_pacote': dados['versao'],
                                                   'pacote_sha256': dados['sha256'],
                                                   'criado_em_utc': datetime.now(timezone.utc).isoformat()},
                  exclusivo=True)
    conferir()
    criar_rodada(root, 'R001', conteudo['pergunta'], caso=caso, mapear=mapear or mapeador_do_pacote(pasta))
    conferir()
    publicado = _achados(root, caso, conteudo)
    conferir()
    _conferencia(root, caso, conteudo, publicado)
    conferir()
    _diligencia(root, caso, conteudo, publicado)
    conferir()
    _quadros(root, caso, conteudo, publicado)
    conferir()
    registro = _texto_da_materia(root, caso, conteudo, publicado)
    conferir()
    conversa = _conversa(root, caso, conta, conteudo, publicado)
    conferir()
    convite = next(f['texto'] for f in conteudo['texto_materia']['frases'] if f.get('convite_a_revisar'))
    afirmacao = next(a['id'] for a in registro['estado']['afirmacoes'] if a['texto'].strip() == convite)
    marcado = {**marca(root, caso), 'conversa': conversa,
               'convite_a_revisar': {'redacao_id': registro['id'], 'afirmacao_id': afirmacao}}
    escrever_json(root / 'casos' / caso / MARCA, marcado)
    return {'caso': caso, 'versao_pacote': dados['versao'], 'conversa': conversa}


def apagar_arquivos(root: Path, caso: str, *, quem: str, gerenciador=None) -> None:
    """Delete an example investigation for good (item 8: "Remover o exemplo", and the account's deletion), through the
    usual definitive deletion (lixeira and apagamento), without the visible trash. Only a case with an example's id and
    the example mark: a real case never goes this way. ValueError otherwise.

    A refused deletion never leaves the example in the trash (04/12/2026): there its own owner neither opens it nor
    takes it back (both are refused in the example), and it stayed so until the next click. Refused before anything was
    moved (a conversation of it still running, a tool call still in course, a file the system does not let read), it
    goes back as it was, and the refusal is raised all the same."""
    if not id_de_exemplo(caso) or marca(root, caso) is None:
        raise ValueError('Só a apuração de exemplo é apagada por aqui.')
    import apagamento
    import cadastrar_documentos as cadastro
    import lixeira
    titulo = pacote()['conteudo']['titulo']
    with cadastro._trava(root):
        item = lixeira.adicionar(root, 'caso', caso, titulo)
    # One request: the deletion and the restore of what it refused both ask whether a deletion was left halfway, and what
    # cannot be read is told in the log once, not twice (N1 of the Coruja on 8efb1eb4).
    with apagamento.um_pedido():
        try:
            # The consult of the deletion window, not the inner one (decided by the Maestro, 04/12/2026): what the system
            # does not let read is the window's refusal, never a raw error on its way to the screen.
            confirmacao = lixeira.alcance(root, item['id'])['confirmacao']
            apagamento.apagar(root, item['id'], confirmacao, quem=quem, gerenciador=gerenciador)
        except Exception:
            _devolver_da_lixeira(root, item['id'], gerenciador)
            raise


def _devolver_da_lixeira(root: Path, item_id: str, gerenciador=None, espera=None, falhas=None) -> bool:
    """Take the example of a refused deletion back out of the trash, under the locks of a restore (the manager's, when
    there is one, then the cadastro's). ``lixeira.restaurar`` itself refuses while a deletion of the item is left halfway
    (the next start settles it) and finds nothing once the deletion went through: then all stays as the deletion left it.
    ``espera``: how long to wait for the cadastro lock (the default of ``trava_cadastro`` when None). ``falhas``: a list
    that gets the error when it answers False, for who tells why (the start's line)."""
    from contextlib import ExitStack
    import cadastrar_documentos as cadastro
    import lixeira
    try:
        with ExitStack() as pilha:
            if gerenciador is not None:
                pilha.enter_context(gerenciador.lock)
            pilha.enter_context(cadastro._trava(root, **({} if espera is None else {'espera': espera})))
            lixeira.restaurar(root, item_id)
    except (ValueError, OSError) as exc:
        if falhas is not None:
            falhas.append(exc)
        return False
    return True


# --- the example whose removal did not end (04/12/2026, decided by the Maestro) -------------------------------------
# No route puts an example in the trash (excluding is refused in it, and "Remover o exemplo" deletes it for good at
# once). One that is there is what a removal that did not end left: the deletion refused after part of the example was
# set aside, or the server stopped between the two steps. There its owner neither opens it nor takes it back, so the
# first-use state says so (``remocao_pendente``) and the next start of the Mesa settles it one way or the other
# (``rotas_primeiro_uso.acertar_exemplos``): back out of the trash, whole, or deleted for good.

def itens_na_lixeira(root: Path, conta: str, com_contas: bool) -> list[dict]:
    """The trash items that hold the example of ``conta`` (whole-case items of its case); none when it is not there, and
    none when the trash cannot be read.

    Whose example it is: with accounts, the register (``acesso.exemplos_da_conta``: an account being deleted has none
    left there before its files go, and neither has a removal already recorded). In local mode, the catalog's
    ``exemplo: true`` and the mark naming the account; a case with nothing in its place (set aside by the deletion) has
    no mark to read, and counts while its deletion may still go back. Once confirmed it is gone for good, and there is
    no register here to say that the removal was recorded: it no longer counts (it would hide the example set up after
    it until the next start concluded the deletion)."""
    import lixeira
    try:
        itens = [i for i in lixeira.ativos(root) if i.get('tipo') == 'caso' and id_de_exemplo(i.get('caso'))]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []
    if not itens:
        return []
    if com_contas:
        import acesso
        proprios = set(acesso.exemplos_da_conta(root, conta))
    else:
        try:
            catalogo = ler_json(Path(root) / 'casos' / 'catalogo.json')
            marcados = {e.get('id') for e in catalogo.get('casos', []) if isinstance(e, dict) and e.get('exemplo') is True}
        except (OSError, ValueError, AttributeError, TypeError):
            marcados = set()
        proprios = set()
        for caso in {i['caso'] for i in itens} & marcados:
            valor = marca(root, caso)
            if valor:
                sua = valor.get('conta') == conta
            else:
                sua = not (Path(root) / 'casos' / caso).exists() and not remocao_confirmada(root, caso)
            if sua:
                proprios.add(caso)
    return [i for i in itens if i['caso'] in proprios]


def remocao_pendente(root: Path, conta: str, com_contas: bool) -> dict | None:
    """What the first-use state says of an example that is in the trash (``itens_na_lixeira``); None when it is not there.
    ``apagamento_seguram``, when a deletion of it is still to settle: what holds it, ``[{item, fase}]`` as in the trash list
    (``apagamento.marcar_pendentes``): ids and phases, for the person to hand to whoever operates the Mesa. Without the
    field, nothing holds it (the next start takes it back out of the trash), or what holds it cannot be read."""
    itens = itens_na_lixeira(root, conta, com_contas)
    if not itens:
        return None
    import apagamento
    seguram = []
    for item in apagamento.marcar_pendentes(root, itens):
        seguram += [quem for quem in item.get('apagamento_seguram') or [] if quem not in seguram]
    return {'apagamento_seguram': seguram[:apagamento.NOMEADOS]} if seguram else {}


def remocao_confirmada(root: Path, caso) -> bool:
    """Whether the definitive deletion of the example ``caso`` passed its point of no return, by what is on the disk
    (``apagamento.caso_confirmado``): it will not come back, whatever the deletion answered. False for what is not an
    example's id, and when that cannot be read: nothing is recorded on a doubt (the next start settles it)."""
    if not id_de_exemplo(caso):
        return False
    import apagamento
    try:
        return apagamento.caso_confirmado(root, caso)
    except (OSError, ValueError):
        return False


# Why an example that is in the trash stays there (R1 of the Coruja on d0b1a026, 12/12/2026): one reason by kind, in
# words for the server's log, each explained in deploy/MONITORAMENTO.md. Never a path, and never the text of an error.
FICA_POR_APAGAMENTO = 'há apagamento dele por acertar, ou não deu para ver se há'
FICA_SEM_MARCA = 'a marca do exemplo não está na pasta dele'
FICA_MARCA_NAO_LIDA = 'a marca do exemplo não foi lida: {}'
FICA_MARCA_ILEGIVEL = 'a marca do exemplo está ilegível'
FICA_MARCA_DE_OUTRA = 'a marca do exemplo é de outra conta'
FICA_SEM_CONFIRMAR = 'o registro não o confirma como exemplo da conta'
FICA_POR_FALHA = 'a devolução falhou: {}'


def _por_que_nao_e_da_conta(root: Path, caso: str, conta: str) -> str:
    """Why ``do_exemplo_da_conta`` answered no for an example that is in the trash, for the line of the start. A reading
    of its own, made after that answer: it tells, and decides nothing. The mark first, which is what a damaged disk or a
    hand takes away; with the mark good and of the account, what is left is the register (with accounts) or the catalog
    (local mode), and that is also what it says when what was wrong is no longer there."""
    try:
        valor = ler_json(dentro(root, f'casos/{caso}/{MARCA}'))
    except FileNotFoundError:
        return FICA_SEM_MARCA
    except OSError as exc:
        return FICA_MARCA_NAO_LIDA.format(_tipo_e_lugar(exc))
    except ValueError:
        return FICA_MARCA_ILEGIVEL
    if not isinstance(valor, dict) or valor.get('esquema') != 1:
        return FICA_MARCA_ILEGIVEL
    return FICA_MARCA_DE_OUTRA if valor.get('conta') != conta else FICA_SEM_CONFIRMAR


def devolver_da_lixeira(root: Path, conta: str, com_contas: bool, gerenciador=None, espera=None, ficam=None) -> list[str]:
    """Take the example of ``conta`` back out of the trash when it is whole there and nothing of a deletion is left to
    settle: as before the click (the state says ``pronto`` again, and "Remover o exemplo" works). Returns the cases taken
    back; one that was not waits (a deletion still to settle, a lock that is busy). Only the example itself, by the rule
    of ``do_exemplo_da_conta`` (the id, the mark in its place naming the account, and the register): never a real case,
    never an example the register no longer gives to the account. ``espera``: how long each item waits for the cadastro
    lock (the default of ``trava_cadastro`` when None). ``ficam``: a dict that gets ``{caso: reason}`` of each example
    that was not taken back (the ``FICA_`` sentences above), for the start to say it in the log: a person who reads that
    the removal settles at the next start must not restart forever with nothing written anywhere."""
    import apagamento
    por_caso: dict = {}
    for item in itens_na_lixeira(root, conta, com_contas):
        por_caso.setdefault(item['caso'], []).append(item)
    devolvidos = []
    for caso, itens in por_caso.items():
        falhas: list = []
        if any(apagamento.pendente(root, item) for item in itens):
            motivo = FICA_POR_APAGAMENTO
        elif not do_exemplo_da_conta(root, caso, conta, com_contas):
            motivo = _por_que_nao_e_da_conta(root, caso, conta)
        # Every item of the case: each removal that did not end left its own, and one that stays keeps it in the trash.
        elif all([_devolver_da_lixeira(root, item['id'], gerenciador, espera, falhas) for item in itens]):
            devolvidos.append(caso)
            continue
        else:
            motivo = FICA_POR_FALHA.format(descrever_falha(falhas[0]))
        if ficam is not None:
            ficam[caso] = motivo
    return devolvidos


def _tipo_e_lugar(exc) -> str:
    """One exception without its text: the type, the errno's name when the system raised it, and the place in the
    project's scripts that raised it or called what did, as in "PermissionError (EACCES) em apagamento.py:1203"."""
    import errno
    import traceback
    texto = type(exc).__name__
    if isinstance(exc, OSError) and isinstance(exc.errno, int) and exc.errno in errno.errorcode:
        texto += f' ({errno.errorcode[exc.errno]})'
    try:
        scripts = Path(__file__).resolve().parent
        for quadro, linha in reversed(list(traceback.walk_tb(exc.__traceback__))):
            arquivo = Path(quadro.f_code.co_filename)
            if arquivo.suffix == '.py' and arquivo.resolve().parent == scripts:
                return f'{texto} em {arquivo.name}:{linha}'
    except Exception:  # noqa: BLE001 - never raises inside an error handler: the place is left out
        pass
    return texto


def descrever_falha(exc) -> str:
    """An exception for the server's log, in the lines that tell of an example (deploy/MONITORAMENTO.md: the one whose
    removal did not end, in ``rotas_primeiro_uso``, and the one that stayed on the disk when its account was deleted, in
    ``acesso``): its type and place (``_tipo_e_lugar``), then the same of what it was raised from, the first of the chain.
    The deletion answers a sentence raised from the system's error, and the system's error is what tells why. Never the
    error's text (the system's names the file) and no traceback (it carries that text): a file name and a line, never a
    path."""
    texto, causa = _tipo_e_lugar(exc), exc.__cause__
    for _ in range(8):  # a chain is never that long; never a loop without end
        if causa is None or causa.__cause__ is None:
            break
        causa = causa.__cause__
    return texto if causa is None else f'{texto}, causada por {_tipo_e_lugar(causa)}'


# --- first-use state per account (the tour and the example's fate), item 8 ------------------------------------------

ESTADO = 'ajustes/primeiro_uso.json'
TOUR = ('visto', 'pulado')


def _caminho_estado(root: Path) -> Path:
    return Path(root) / ESTADO


def estado_da_conta(root: Path, conta: str) -> dict:
    """{tour: None|visto|pulado, removido: bool, erro: str|None, requisicao: str|None, montando: caso|None} of ``conta``;
    empty when unknown. ``montando``: the id of the example being set up in the background (Maestro's decision (b))."""
    try:
        dados = ler_json(_caminho_estado(root))
    except (OSError, ValueError):
        dados = {}
    entrada = (dados.get('contas') or {}).get(conta) if isinstance(dados, dict) else None
    entrada = entrada if isinstance(entrada, dict) else {}
    return {'tour': entrada.get('tour') if entrada.get('tour') in TOUR else None,
            'removido': entrada.get('removido') is True, 'erro': entrada.get('erro') if isinstance(entrada.get('erro'), str) else None,
            'requisicao': entrada.get('requisicao') if isinstance(entrada.get('requisicao'), str) else None,
            'montando': entrada.get('montando') if id_de_exemplo(entrada.get('montando')) else None,
            'dispensado': entrada.get('dispensado') is True,
            'montando_desde': entrada.get('montando_desde') if isinstance(entrada.get('montando_desde'), str) else None}


def anotar(root: Path, conta: str, **campos) -> dict:
    """Change some fields of ``conta``'s first-use state, under the file's lock, written atomically."""
    from comum import trava_arquivo
    caminho = _caminho_estado(root)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with trava_arquivo(caminho):
        try:
            dados = ler_json(caminho)
        except (OSError, ValueError):
            dados = {}
        if not isinstance(dados, dict) or not isinstance(dados.get('contas'), dict):
            dados = {'esquema': 1, 'contas': {}}
        entrada = {**estado_da_conta(root, conta), **campos}
        dados['contas'][conta] = {k: v for k, v in entrada.items() if v not in (None, False)}
        escrever_json(caminho, dados)
    return estado_da_conta(root, conta)


def tem_apuracao_real(root: Path) -> bool:
    """Whether the installation has an investigation that is not an example (the case catalog)."""
    try:
        casos = ler_json(Path(root) / 'casos' / 'catalogo.json').get('casos') or []
    except (OSError, ValueError, AttributeError):
        return False
    return any(isinstance(c, dict) and isinstance(c.get('id'), str) and not id_de_exemplo(c['id'])
               and c.get('exemplo') is not True for c in casos)


def primeira_subida(root: Path, contas, *, com_apuracao=None) -> dict:
    """The first start of this version in ``root`` (the Maestro's decision of 03/12 on W10 rule 7, which is about the first
    access of a new account): when the installation already has a real investigation, the accounts that already exist
    (``contas``, with ``local``) are marked ``dispensado``. The example is not set up by itself for them and the tour does
    not open (recorded as ``pulado``); Ajuda offers both. A new installation, and every account created afterwards, follow
    rule 7. The mark is recorded once (``primeira_subida`` in the state): later starts change nothing. An account that
    already has a first-use state is left as it is. ``com_apuracao`` overrides the reading of the catalog (tests)."""
    from comum import trava_arquivo
    caminho = _caminho_estado(root)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with trava_arquivo(caminho):
        try:
            dados = ler_json(caminho)
        except (OSError, ValueError):
            dados = {}
        if not isinstance(dados, dict) or not isinstance(dados.get('contas'), dict):
            dados = {'esquema': 1, 'contas': {}}
        if isinstance(dados.get('primeira_subida'), dict):
            return dados['primeira_subida']
        com_apuracao = tem_apuracao_real(root) if com_apuracao is None else bool(com_apuracao)
        marcadas = []
        if com_apuracao:
            for conta in dict.fromkeys(contas):
                if not isinstance(conta, str) or dados['contas'].get(conta):
                    continue
                dados['contas'][conta] = {'dispensado': True, 'tour': 'pulado'}
                marcadas.append(conta)
        dados['primeira_subida'] = {'em_utc': datetime.now(timezone.utc).isoformat(), 'versao': VERSAO_MESA,
                                    'com_apuracao': com_apuracao, 'dispensadas': marcadas}
        escrever_json(caminho, dados)
        return dados['primeira_subida']


def esquecer_conta(root: Path, conta: str) -> None:
    """The account's first-use state goes with the account."""
    from comum import trava_arquivo
    caminho = _caminho_estado(root)
    if not caminho.exists():
        return
    with trava_arquivo(caminho):
        try:
            dados = ler_json(caminho)
        except (OSError, ValueError):
            return
        if isinstance(dados, dict) and isinstance(dados.get('contas'), dict) and dados['contas'].pop(conta, None) is not None:
            escrever_json(caminho, dados)


def marcar_no_catalogo(root: Path, caso: str) -> None:
    """``exemplo: true`` in the case catalog, for the page's "Exemplo" pill (the server's mark stays exemplo.json)."""
    import cadastrar_documentos as cadastro
    caminho = Path(root) / 'casos' / 'catalogo.json'
    with cadastro._trava(root):
        catalogo = ler_json(caminho)
        for entrada in catalogo.get('casos', []):
            if entrada.get('id') == caso:
                entrada['exemplo'] = True
        cadastro._atomico(caminho, cadastro._bytes(catalogo))


def id_de_exemplo(caso) -> bool:
    """The id ``novo_id`` makes: ``exemplo_`` and 32 hex digits."""
    return isinstance(caso, str) and re.fullmatch(r'exemplo_[0-9a-f]{32}', caso) is not None


def descartar_montagem(root: Path, caso: str, conta: str, *, quem: str, gerenciador=None) -> None:
    """Delete what an interrupted set-up left (the server stopped in the middle), by the usual definitive deletion. Only
    the id the account's own state recorded as being set up, and only an example's id. Before the mark existed, it is
    written now, naming the account, so the deletion goes the same safe way."""
    if not id_de_exemplo(caso) or estado_da_conta(root, conta)['montando'] != caso:
        raise ValueError('Só a montagem interrompida do próprio exemplo é descartada por aqui.')
    pasta = Path(root) / 'casos' / caso
    if not pasta.is_dir():
        return
    if marca(root, caso) is None:
        escrever_json(pasta / MARCA, {'esquema': 1, 'conta': conta, 'versao_pacote': None, 'pacote_sha256': None,
                                      'interrompida': True, 'criado_em_utc': datetime.now(timezone.utc).isoformat()})
    apagar_arquivos(root, caso, quem=quem, gerenciador=gerenciador)


def do_exemplo_da_conta(root: Path, caso, conta: str, com_contas: bool) -> bool:
    """``caso`` is the example of ``conta``, by three things that must agree (R1 of the Coruja on 3b8abdc): the id format,
    the mark on disk naming the account, and the register — with accounts, ``acesso.posse`` with origin ``exemplo`` and
    ``criado_por`` = the account; in local mode (no accounts store), the catalog entry ``exemplo: true``, written only by
    ``marcar_no_catalogo``. A copied or restored mark on a real case answers False."""
    if not id_de_exemplo(caso):
        return False
    valor = marca(root, caso)
    if not valor or valor.get('conta') != conta:
        return False
    if com_contas:
        import acesso
        posse = acesso.posse(root, caso)
        return bool(posse) and posse.get('origem') == acesso.ORIGEM_EXEMPLO and posse.get('criado_por') == conta
    try:
        catalogo = ler_json(Path(root) / 'casos' / 'catalogo.json')
    except (OSError, ValueError):
        return False
    return any(e.get('id') == caso and e.get('exemplo') is True for e in catalogo.get('casos', []))


def caso_da_conta(root: Path, conta: str, com_contas: bool):
    """The current example of ``conta``: from the accounts store, or (local mode) the example case whose mark names it;
    each one confirmed by ``do_exemplo_da_conta``."""
    if com_contas:
        import acesso
        casos = [c for c in acesso.exemplos_da_conta(root, conta) if do_exemplo_da_conta(root, c, conta, True)]
        return casos[0] if casos else None
    pasta = Path(root) / 'casos'
    for caminho in sorted(pasta.glob(f'exemplo_*/{MARCA}')) if pasta.is_dir() else []:
        if do_exemplo_da_conta(root, caminho.parent.name, conta, False):
            return caminho.parent.name
    return None
