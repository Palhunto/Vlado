"""O modelo do dossiê de verificação, montado do estado salvo (D2; R-DOS-4, R-DOS-10).

Responde a três perguntas de quem defende a matéria: de onde veio cada afirmação, se a prova é a mesma que o jornal recebeu e se o jornal foi
diligente antes de publicar. ``montar`` junta, para o texto da matéria, o que os módulos já guardam (a conferência por afirmação, a matéria
como foi publicada, o tipo de enunciado e a justificativa, a origem de cada documento, o OCR conferido por trecho, o outro lado) e o que o
cadastro gravou (hash, recebimento, páginas, capturas), num único dicionário: o mesmo de onde saem o JSON, o PDF e o pacote (D3 e D4). É a
**versão interna**: a de entrega sai dela por regras de tarja (D5).

Cada afirmação publicada é um bloco. A que não tem os campos obrigatórios aparece como "incompleta", com o que falta, e nunca é omitida; a
afirmação sem suporte documental e sem justificativa do editor **bloqueia a versão de entrega**. Quando pedido, o hash de cada original citado
é recalculado antes de montar: se não bate, o dossiê não é gerado. Nada aqui chama modelo ou rede, e o dossiê sai do estado salvo, sem trabalho
manual (R-DOS-10).
"""
from __future__ import annotations

from datetime import datetime, timezone
import re

import caderno
import conferencia_redacao as redacao
import dossie_entrega
import dossie_tarjas
import evidencias as ev
import fonte_protegida
from comum import RECIBO_ID, dentro, ler_json
import lai_registro
import ocr_conferido
import origens
import outro_lado
import publicacao

ESTADOS = ('sustentada', 'parcial', 'sem_suporte_documental', 'apoiada_em_fonte_protegida', 'ajuste_pedido')
ESTADO_DA_CONFERENCIA = {'suportada': 'sustentada', 'suporte_parcial': 'parcial', 'sem_suporte': 'sem_suporte_documental'}
ROTULO_DO_ESTADO = {'sustentada': 'Sustentada', 'parcial': 'Suporte parcial', 'sem_suporte_documental': 'Sem suporte documental',
                    'apoiada_em_fonte_protegida': 'Apoiada em fonte protegida', 'ajuste_pedido': 'Ajuste pedido pelo editor'}
TIPOS_DE_ENUNCIADO = {'fato_documentado': 'Fato documentado', 'alegacao_atribuida': 'Alegação atribuída', 'inferencia': 'Inferência da reportagem',
                      'calculo': 'Cálculo', 'opiniao': 'Opinião ou análise'}
FORCA_DA_EVIDENCIA = {'declaracao_documental': 'Declaração documental', 'alegacao_atribuida': 'Alegação atribuída', 'inferencia': 'Inferência',
                      'pendencia': 'Pendência'}
FALTAS = {'tipo_de_enunciado': 'falta o tipo de enunciado', 'outro_lado': 'falta o registro do outro lado',
          'ocr_nao_conferido': 'há trecho de página lida por OCR que ninguém conferiu no original',
          'justificativa': 'sem suporte documental e sem a justificativa do editor'}


def _recebimentos(root, case, manifesto) -> dict:
    """``{documento_id: {recebido_em_utc, lote_id}}`` dos recibos do cadastro; o que não se lê fica de fora (o dossiê diz "não registrado")."""
    saida = {}
    for registro in manifesto.get('registros_cadastro') or []:
        try:
            recibo = ler_json(dentro(root, registro['arquivo']))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for arquivo in recibo.get('arquivos') or []:
            if arquivo.get('estado') == 'cadastrado' and isinstance(arquivo.get('documento_id'), str):
                saida.setdefault(arquivo['documento_id'], {'recebido_em_utc': recibo.get('recebido_em_utc'), 'lote_id': recibo.get('lote_id')})
    return saida


def _origem_da_pagina(doc: dict, pagina) -> tuple[str, dict | None]:
    if not isinstance(pagina, int):
        return 'nao_aplicavel', None
    return ocr_conferido._origem_da_pagina(doc, pagina)


ORIGEM_DO_EXEMPLO = 'pacote_de_exemplo'  # a marca que o servidor grava, só no caso de exemplo (CONTRATO_PRIMEIRO_USO, 5)
AVISO_DO_EXEMPLO = 'Exemplo com documentos fictícios.'
ORIGENS_DO_SUPORTE = {'ia_aceita': 'Da IA, aceito por {por}', 'ia_alterada': 'Da IA, alterado por {por}', 'pessoa': 'Escolhido por {por}',
                      'nao_registrado': 'Origem do vínculo não registrada (vínculo anterior ao registro)'}


def _ligacoes(historico_do_texto: list[dict]) -> dict:
    """Quem ligou cada evidência a cada afirmação e quando: o primeiro evento do histórico em que o vínculo aparece naquela afirmação (a que reabre uma
    frase alterada herda o de quem a antecedeu). Vem dos eventos salvos: o histórico é a prova."""
    visto = {}
    for evento in historico_do_texto:
        quem = {'por': evento['autor'], 'em_utc': evento['em_utc'], 'origem_autoria': evento['origem_autoria']}
        for claim in evento['estado']['afirmacoes']:
            for link in claim['evidencias']:
                chave = (claim['id'], *ev.identidade(link))
                if chave not in visto:
                    anterior = (claim.get('anterior_id'), *ev.identidade(link))
                    visto[chave] = visto.get(anterior, quem) if claim.get('anterior_id') else quem
    return visto


def _origem_do_suporte(vinculo: dict, ligacao: dict | None) -> dict:
    """De onde vem o suporte de uma evidência, sem misturar o que a IA disse com o que uma pessoa decidiu: ``ia_aceita`` (a revisão da IA, aceita por quem
    ligou), ``ia_alterada`` (a IA disse uma coisa e uma pessoa mudou), ``pessoa`` (nota do caderno, escolhida por quem ligou) ou ``nao_registrado``
    (vínculo anterior ao registro: nada se inventa)."""
    ref = vinculo.get('referencia') or {}
    revisao, alteracoes = vinculo.get('revisao_ia'), vinculo.get('alteracoes') or {}
    ligou = ligacao and {'por': ligacao['por'], 'em_utc': ligacao['em_utc']}
    if ref.get('tipo') == 'ia' and revisao:
        if alteracoes:
            codigo, por = 'ia_alterada', next(iter(alteracoes.values()))['por']
        else:
            codigo, por = 'ia_aceita', ligacao and ligacao['por']
    elif ref.get('tipo') == 'humana' and ligacao:
        codigo, por = 'pessoa', ligacao['por']
    else:
        codigo, por = 'nao_registrado', None
    return {'de_onde_vem_o_suporte': codigo,
            'rotulo_da_origem_do_suporte': ORIGENS_DO_SUPORTE[codigo].format(por=por or 'pessoa não identificada'),
            'ligado_por': ligou or None,
            'a_ia_disse': {k: revisao.get(k) for k in ('suporte', 'natureza', 'papel')} if revisao else None,
            'alterado_por': [{'campo': campo, 'de': a.get('anterior'), 'para': a.get('valor'), 'por': a.get('por'), 'em_utc': a.get('em_utc')}
                             for campo, a in sorted(alteracoes.items())]}


def _conferencia_do_achado(vinculo: dict) -> dict | None:
    """A conferência humana do achado da IA no original (a marca da revisão dos achados), ou ``None``. A do pacote de exemplo é fictícia e o dossiê a
    chama assim, nunca como pessoa real: «Revisora fictícia do exemplo (conferência fictícia)»; a tela separa pela origem, não pelo nome."""
    marca = vinculo.get('conferencia_humana')
    if not isinstance(marca, dict) or not marca.get('em_utc'):
        return None
    ficticia = marca.get('origem') == ORIGEM_DO_EXEMPLO
    por = marca.get('por') or 'pessoa não identificada'
    return {'estado': marca.get('estado'), 'por': por, 'em_utc': marca['em_utc'], 'origem': marca.get('origem'), 'ficticia': ficticia,
            'rotulo': f'{por} (conferência fictícia)' if ficticia else por}


def _caso_de_exemplo(root, case) -> bool:
    """O caso tem a marca do exemplo (``casos/<caso>/exemplo.json``, gravada pelo servidor ao montar o exemplo)."""
    try:
        return dentro(root, f'casos/{case}/exemplo.json').is_file()
    except ValueError:
        return False


# C1 da segunda passada da Tranca: a evidência que não se resolve leva um motivo fechado, nunca o texto da exceção. Esse texto pode trazer o
# caminho interno, com o id da apuração, e o nome do arquivo de um documento de fonte protegida, e o dossiê é feito para sair da redação.
# Só as frases fixas de ``evidencias`` e da lixeira, que não têm caminho nem nome, ganham motivo próprio; qualquer outra vira o genérico.
INDISPONIVEL = {'na_lixeira': 'A rodada de onde ela vem está na lixeira.',
                'original_mudou': 'O original mudou desde o vínculo.',
                'fonte_ausente': 'A fonte não está mais nesta apuração (rodada, revisão, registro ou original).',
                'nao_se_resolve': 'A fonte de origem não se resolve mais.'}  # o PDF põe antes «Evidência indisponível:»
_MOTIVO_DA_FRASE = {'Este item está na lixeira. Restaure-o em Gerenciar para continuar.': 'na_lixeira',
                    'O original da evidência mudou desde o vínculo.': 'original_mudou',
                    'Fonte da evidência ausente nesta apuração (rodada, revisão, registro ou original).': 'fonte_ausente'}


def motivo_da_indisponibilidade(erro) -> str:
    """O código fechado (chave de ``INDISPONIVEL``) do erro com que o vínculo não se resolveu."""
    return _MOTIVO_DA_FRASE.get(erro, 'nao_se_resolve') if isinstance(erro, str) else 'nao_se_resolve'


def _evidencia(root, case, vinculo: dict, contexto: dict, claim_id=None) -> dict:
    """Uma evidência ligada à afirmação, com tudo o que o dossiê mostra dela. A que não se resolve mais continua listada, com o motivo
    fechado e a marca de documento protegido (a versão de entrega a trata como protegida)."""
    docs, recebimentos, origens_por_doc = contexto['documentos'], contexto['recebimentos'], contexto['origens']
    base = {'papel': vinculo.get('papel'), 'suporte': vinculo.get('suporte'), 'natureza': vinculo.get('natureza'),
            'forca': FORCA_DA_EVIDENCIA.get(vinculo.get('natureza')), 'justificativa': vinculo.get('justificativa'),
            'documento_id': vinculo.get('documento_id'), 'estado': vinculo.get('estado')}
    if vinculo.get('estado') != 'conferida' or not vinculo.get('evidencia'):
        motivo = motivo_da_indisponibilidade(vinculo.get('erro'))
        if contexto.get('indisponiveis') is not None:  # o texto cru vai ao log de quem gera (dossies._gerar), nunca ao modelo
            contexto['indisponiveis'].append((vinculo.get('documento_id'), vinculo.get('erro')))
        return {**base, 'disponivel': False, 'motivo': motivo, 'erro': INDISPONIVEL[motivo],
                'documento_protegido': vinculo.get('documento_id') in contexto['protegidos']}
    evidencia = vinculo['evidencia']
    doc = docs.get(vinculo['documento_id']) or {}
    origem = origens_por_doc.get(vinculo['documento_id'])
    protegida = vinculo['documento_id'] in contexto['protegidos']  # inclui o de registro de origem divergente: a proteção falha fechada
    pagina = (vinculo.get('localizador') or {}).get('pagina_pdf')
    origem_da_pagina, motor = _origem_da_pagina(doc, pagina)
    conferencia = (ocr_conferido.situacao_do_trecho(root, case, vinculo['documento_id'], pagina, evidencia['trecho'])
                   if origem_da_pagina == 'ocr' and evidencia.get('trecho') else None)
    fonte = evidencia.get('fonte_textual') or {}
    return {**base, 'disponivel': True,
            'documento': {'id': vinculo['documento_id'], 'nome': None if protegida else (evidencia.get('documento') or {}).get('nome'),
                          'rotulo': f'Documento de fonte protegida {vinculo["documento_id"]}' if protegida else None,
                          'natureza_do_documento': doc.get('natureza_informada'), 'orgao_emissor': doc.get('orgao_emissor'),
                          'paginas': doc.get('paginas_pdf')},
            'localizador': evidencia.get('localizador'), 'trecho': evidencia.get('trecho'),
            'atribuicao': evidencia.get('atribuicao'), 'limitacoes_do_achado': evidencia.get('limitacoes'),
            'texto_da_pagina': {'origem': origem_da_pagina, 'ocr_motor': motor,
                                'conferencia': conferencia,
                                'status': ('nao_aplicavel' if origem_da_pagina != 'ocr' else ('conferido' if conferencia else 'nao_conferido'))},
            'hash_do_original': vinculo.get('original_sha256') or (evidencia.get('documento') or {}).get('original_sha256'),
            'hash_do_derivado': fonte.get('sha256') if fonte.get('tipo') == 'derivado' else None,
            'origem_do_documento': origem, 'recebido_no_vlado': recebimentos.get(vinculo['documento_id']),
            'captura_web': contexto['capturas'].get(vinculo['documento_id']),
            **_origem_do_suporte(vinculo, (contexto.get('ligacoes') or {}).get((claim_id, *ev.identidade(vinculo)))),
            'alterado_por_pessoa': bool(vinculo.get('alteracoes')), 'conferencia_do_achado': _conferencia_do_achado(vinculo)}


def _estado_do_suporte(claim: dict, evidencias: list[dict], justificativa) -> tuple[str, dict, dict]:
    """O estado do suporte e quem decidiu (pessoa ou IA, sempre separados). Humano: a revisão registrada; senão, só o cálculo automático."""
    estado = automatico = ESTADO_DA_CONFERENCIA.get(claim['estado_automatico'], 'sem_suporte_documental')
    revisao = claim.get('revisao_humana')
    if revisao and revisao['decisao'] == 'sem_suporte_suficiente':
        estado = 'sem_suporte_documental'
    protegida = any(e.get('disponivel') and e['papel'] == 'suporte' and bool(e['documento']['rotulo']) for e in evidencias) \
        or (justificativa or {}).get('tipo') == 'fonte_protegida'
    if protegida:
        estado = 'apoiada_em_fonte_protegida'
    if revisao and revisao['decisao'] == 'precisa_de_ajuste' and claim.get('pedido_aberto'):
        estado = 'ajuste_pedido'  # a decisão da pessoa prevalece sobre a conta automática, que continua visível como "a IA disse"
    decisao = ({'quem': 'pessoa', 'decisao': revisao['decisao'], 'por': revisao['responsavel'], 'em_utc': revisao['em_utc'],
                'observacao': revisao.get('observacao') or None} if revisao else
               {'quem': 'ia_somente', 'decisao': None, 'por': None, 'em_utc': None, 'observacao': None})
    a_ia = {'estado': automatico, 'rotulo': ROTULO_DO_ESTADO[automatico], 'prevalece_a_pessoa': bool(revisao) and estado != automatico}
    return estado, decisao, a_ia


def _afirmacao(root, case, claim: dict, vinculo_publicado: dict | None, contexto: dict) -> dict:
    evidencias = [_evidencia(root, case, v, contexto, claim['id']) for v in claim['evidencias']]
    enunciado, justificativa = claim.get('enunciado'), claim.get('justificativa')
    estado, quem_decidiu, a_ia = _estado_do_suporte(claim, evidencias, justificativa)
    contatos = contexto['outro_lado'].get(claim['identificador'], [])
    contra = [e for e in evidencias if e['papel'] == 'contradicao']
    faltam = []
    if not enunciado:
        faltam.append('tipo_de_enunciado')
    if not contatos:
        faltam.append('outro_lado')
    if any(e.get('disponivel') and e['texto_da_pagina']['status'] == 'nao_conferido' for e in evidencias if e['papel'] != 'contexto'):
        faltam.append('ocr_nao_conferido')
    bloqueia = (estado == 'sem_suporte_documental' or (estado == 'ajuste_pedido' and a_ia['estado'] == 'sem_suporte_documental')) and not justificativa
    if bloqueia:
        faltam.append('justificativa')
    limitacoes = [e['limitacoes_do_achado'] for e in evidencias if e.get('disponivel') and e.get('limitacoes_do_achado')]
    if 'ocr_nao_conferido' in faltam:
        limitacoes.append('OCR não conferido')
    publicada = vinculo_publicado is not None
    return {
        'identificador': claim['identificador'], 'afirmacao_id': claim['id'],
        'trecho_publicado': ({'texto': vinculo_publicado['trecho'], 'paragrafo': vinculo_publicado['paragrafo'], 'inicio': vinculo_publicado['inicio'],
                              'fim': vinculo_publicado['fim'], 'estado_da_ligacao': vinculo_publicado['estado'],
                              'semelhanca': vinculo_publicado['semelhanca']} if publicada else None),
        'frase_da_mesa': claim['texto'], 'publicada': publicada,
        'tipo_de_enunciado': enunciado and {**enunciado, 'rotulo': TIPOS_DE_ENUNCIADO[enunciado['tipo']]},
        'estado_do_suporte': estado, 'rotulo_do_estado': ROTULO_DO_ESTADO[estado], 'a_ia_disse': a_ia, 'quem_decidiu': quem_decidiu,
        'justificativa_do_editor': justificativa, 'evidencias': evidencias,
        'o_que_o_corpus_traz_contra': {'evidencias': contra, 'nada_encontrado': not contra,
                                       'ressalva': 'A ausência na busca não prova ausência.' if not contra else None},
        'outro_lado': {'contatos': contatos, 'registrado': bool(contatos),
                       'aviso': None if contatos else 'Sem registro de busca do outro lado.'},
        'atribuicao': (enunciado or {}).get('atribuicao'), 'calculo': (enunciado or {}).get('calculo'),
        'historico': {'versoes_da_afirmacao': claim['historico'], 'correcoes_publicadas': claim.get('correcoes_publicadas', [])},
        'limitacoes': limitacoes, 'pedido_de_ajuste_aberto': claim.get('pedido_aberto'),
        'completa': not faltam, 'faltam': faltam, 'faltam_rotulos': [FALTAS[f] for f in faltam], 'bloqueia_a_entrega': bloqueia}


def _historico_da_afirmacao(historico_do_texto: list[dict], claim_id: str) -> list[dict]:
    """As versões da afirmação no Vlado (a cadeia ``anterior_id``), com autor, data e a versão do texto."""
    por_id = {}
    for evento in historico_do_texto:
        for c in evento['estado']['afirmacoes']:
            por_id.setdefault(c['id'], []).append((evento, c))
    cadeia, atual = [], claim_id
    while atual and atual in por_id and atual not in {x['afirmacao_id'] for x in cadeia}:
        eventos = por_id[atual]
        primeiro, claim = eventos[0]
        cadeia.append({'afirmacao_id': atual, 'versao_do_texto': claim['desde_versao'], 'texto': claim['texto'], 'autor': primeiro['autor'],
                       'em_utc': primeiro['em_utc'], 'reaberta': claim['reaberta']})
        atual = claim.get('anterior_id')
    return list(reversed(cadeia))


def _contexto(root, case, manifesto, *, com_documentos=True) -> dict:
    docs = {d['id']: d for d in manifesto['documentos']}
    capturas = {c['id']: {'url_solicitada': c.get('url_solicitada'), 'url_final': c.get('url_final'), 'acessado_em_utc': c.get('acessado_em_utc'),
                          'status_http': c.get('status_http'), 'sha256': c.get('sha256'), 'sha256_do_registro': c.get('registro_sha256'),
                          'dominio': c.get('dominio_permitido'), 'versao_dos_sites': c.get('versao_dos_sites'),   # o site da lista em que foi feita e a versão da lista (P63)
                          'nota': 'A captura não substitui ata notarial (CPC, art. 384).'} for c in manifesto.get('capturas_web') or []}
    return {'documentos': docs, 'recebimentos': _recebimentos(root, case, manifesto), 'origens': origens.por_documento(root, case),
            'protegidos': fonte_protegida.protegidos(root, case),
            'outro_lado': outro_lado.por_afirmacao(root, case), 'capturas': capturas}


def verificar_originais(root, case, documentos_citados: set[str]) -> None:
    """R-DOS-4: recalcula o hash de cada original citado. Se algum não bate com o do cadastro, ou sumiu, o dossiê não é gerado."""
    origem, _ = caderno.contexto(root, case)
    cache = {}
    for identificador in sorted(documentos_citados):
        doc = next((d for d in origem['manifesto']['documentos'] if d['id'] == identificador), None)
        if doc is None:
            continue  # captura web: o hash dela é conferido pelo modo de fontes web
        try:
            caderno._original(root, origem, identificador, doc['sha256'], cache)
        except (ValueError, OSError) as exc:  # o que sumiu também: a mesma recusa, não um erro interno
            raise ValueError(f'O dossiê não foi gerado: o original de {identificador} não é mais o arquivo recebido. '
                             'Avise o dono da redação.') from exc


def montar(root, case, texto_id, *, conferir_hashes=False, agora: datetime | None = None, indisponiveis: list | None = None) -> dict:
    """O modelo do dossiê (versão interna) do texto ``texto_id`` da apuração. ``conferir_hashes``: recalcula o hash dos originais citados
    antes (a geração do pacote o liga; o resumo, que só conta, não). ``indisponiveis``: lista que recebe ``(documento_id, erro cru)`` de cada
    evidência que não se resolve, para o log de quem gera; o modelo só leva o motivo fechado."""
    agora = agora or datetime.now(timezone.utc)
    registro = redacao.detalhe(root, case, texto_id)
    visao = redacao.conferencia(root, case, texto_id)
    origem, _ = caderno.contexto(root, case)
    manifesto = origem['manifesto']
    contexto = _contexto(root, case, manifesto)
    contexto['ligacoes'] = _ligacoes(registro['historico'])
    contexto['indisponiveis'] = indisponiveis
    publicado = next((p for p in publicacao.COLECAO.listar(root, case) if not p['divergente'] and p['estado']['texto_id'] == texto_id), None)
    estado_pub = publicado['estado'] if publicado else None
    por_afirmacao_publicada = {v['afirmacao_id']: v for v in estado_pub['vinculos']} if estado_pub else {}
    historico = registro['historico']
    for claim in visao['afirmacoes']:
        claim['historico'] = _historico_da_afirmacao(historico, claim['id'])
        if estado_pub:
            claim['correcoes_publicadas'] = [{'em': c['em'], 'o_que_mudou': c['o_que_mudou']} for c in estado_pub['correcoes']
                                             if claim['identificador'] in c['afirmacoes']]
    afirmacoes_do_texto = [c for c in visao['afirmacoes'] if not estado_pub or c['id'] in por_afirmacao_publicada]
    afirmacoes = [_afirmacao(root, case, c, por_afirmacao_publicada.get(c['id']), contexto) for c in afirmacoes_do_texto]
    if estado_pub:
        afirmacoes.sort(key=lambda a: a['trecho_publicado']['inicio'])
    citados = {e['documento_id'] for a in afirmacoes for e in a['evidencias'] if e.get('disponivel')}
    if conferir_hashes:
        verificar_originais(root, case, citados)
    # O recibo do cadastro (comum.RECIBO_ID) é registro do sistema, citável e não documento do caso: a evidência dele fica na
    # afirmação, mas não conta entre os documentos usados. Um documento antigo do manifesto com esse ID segue contando.
    usados = {i for i in citados if i != RECIBO_ID or i in contexto['documentos']}
    por_estado = {e: sum(1 for a in afirmacoes if a['estado_do_suporte'] == e) for e in ESTADOS}
    exemplo = _caso_de_exemplo(root, case) or any((e.get('conferencia_do_achado') or {}).get('ficticia') for a in afirmacoes for e in a['evidencias'])
    contatos = {c['id']: c for a in afirmacoes for c in a['outro_lado']['contatos']}
    paginas = [(a_e['documento_id'], (a_e['localizador'] or {}).get('pagina_pdf')) for a in afirmacoes for a_e in a['evidencias'] if a_e.get('disponivel')]
    ocr_conferidos = {(a_e['documento_id'], (a_e['localizador'] or {}).get('pagina_pdf')) for a in afirmacoes for a_e in a['evidencias']
                      if a_e.get('disponivel') and a_e['texto_da_pagina']['status'] == 'conferido'}
    return {
        'esquema': 1, 'versao': 'interno', 'caso': case, 'texto_id': texto_id,
        'cabecalho': {
            'exemplo': exemplo, 'aviso_do_exemplo': AVISO_DO_EXEMPLO if exemplo else None,
            'titulo': visao['titulo'], 'versao_do_texto_na_mesa': visao['versao'], 'corpus_id': origem['corpus_id'],
            'manifesto_sha256': origem['manifesto_sha256'], 'snapshot_sha256': origem.get('snapshot_sha256'),
            'rodadas_usadas': _rodadas(afirmacoes_do_texto),
            'publicacao': None if not estado_pub else {
                'id': publicado['id'], 'titulo': estado_pub['titulo'], 'veiculo': estado_pub['veiculo'], 'autores': estado_pub['autores'],
                'url': estado_pub['url'], 'publicado_em': estado_pub['publicado_em'], 'texto_sha256': estado_pub['texto_sha256'],
                'versao_do_texto_na_mesa': estado_pub['versao_mesa'], 'correcoes': estado_pub['correcoes']},
            'antes_da_publicacao': estado_pub is None,
            'aviso_antes_da_publicacao': None if estado_pub else
            f'Antes da publicação: texto da versão {visao["versao"]} na Mesa, não o publicado.'},
        'resumo': {
            'afirmacoes': len(afirmacoes), 'por_estado': por_estado, 'incompletas': sum(1 for a in afirmacoes if not a['completa']),
            'bloqueiam_a_entrega': sum(1 for a in afirmacoes if a['bloqueia_a_entrega']),
            'documentos_usados': len(usados), 'paginas_citadas': len({p for p in paginas if p[1] is not None}),
            'paginas_conferidas_no_original': len(ocr_conferidos),
            'outro_lado': {'procurados': len({c['contato']['quem'] for c in contatos.values()}), 'responderam': sum(1 for c in contatos.values() if c['situacao'] == 'respondeu')},
            'fora_da_publicacao': len(estado_pub['fora_da_publicacao']) if estado_pub else 0},
        'afirmacoes': afirmacoes,
        'fora_da_publicacao': estado_pub['fora_da_publicacao'] if estado_pub else [],
        'anexos': {'documentos': _anexo_documentos(afirmacoes, contexto), 'capturas_web': [dict(contexto['capturas'][i], documento_id=i) for i in sorted(citados & set(contexto['capturas']))],
                   'pedidos_de_lai_e_contatos': _anexo_contatos(root, case, contatos, contexto)},
        'declaracoes_fixas': DECLARACOES_FIXAS,
        'gerado_em_utc': agora.isoformat(timespec='seconds')}


def _rodadas(afirmacoes_do_texto) -> list[str]:
    """As rodadas a que as evidências dos achados se referem (``rodada/revisão``), para o cabeçalho."""
    saida = set()
    for claim in afirmacoes_do_texto:
        for vinculo in claim['evidencias']:
            ref = vinculo.get('referencia') or {}
            if ref.get('tipo') == 'ia':
                saida.add(f'{ref["rodada"]}/{ref["revisao"]}')
    return sorted(saida)


def _anexo_documentos(afirmacoes: list[dict], contexto: dict) -> list[dict]:
    achados = {}
    for a in afirmacoes:
        for e in a['evidencias']:
            if not e.get('disponivel'):
                continue
            d = achados.setdefault(e['documento_id'], {
                'documento_id': e['documento_id'], 'nome': e['documento']['nome'], 'rotulo': e['documento']['rotulo'],
                'natureza': e['documento']['natureza_do_documento'], 'orgao': e['documento']['orgao_emissor'],
                'origem': e['origem_do_documento'], 'recebido_no_vlado': e['recebido_no_vlado'], 'hash_do_original': e['hash_do_original'],
                'hash_do_derivado': e['hash_do_derivado'], 'paginas': e['documento']['paginas'], 'paginas_ocr': 0, 'paginas_conferidas': 0})
    for identificador, d in achados.items():
        doc = contexto['documentos'].get(identificador) or {}
        ocr = [n for n, o in ((doc.get('extracao_pdf') or {}).get('paginas_origem') or {}).items() if o == 'ocr']
        d['paginas_ocr'] = len(ocr)
        d['paginas_conferidas'] = len({(e['documento_id'], (e['localizador'] or {}).get('pagina_pdf')) for a in afirmacoes for e in a['evidencias']
                                       if e.get('disponivel') and e['documento_id'] == identificador and e['texto_da_pagina']['status'] == 'conferido'})
    return [achados[k] for k in sorted(achados)]


def _anexo_contatos(root, case, contatos: dict, contexto: dict) -> dict:
    """Anexo C: os contatos do outro lado e os pedidos de LAI da apuração (protocolo, órgão, datas, prazos, respostas)."""
    try:
        lai = lai_registro.listar(root, case)['pedidos']
    except (ValueError, KeyError, TypeError):
        lai = []
    pedidos = [{k: p.get(k) for k in ('id', 'orgao', 'situacao', 'protocolo', 'proximo_prazo', 'perfil')} for p in lai if not p.get('ilegivel')]
    return {'contatos_do_outro_lado': sorted(contatos.values(), key=lambda c: c['contatado_em']['utc']), 'pedidos_de_lai': pedidos}


DECLARACOES_FIXAS = [
    {'codigo': 'hash', 'texto': 'O hash SHA-256 prova que o arquivo não mudou desde o recebimento no Vlado, na data indicada. Não prova que o documento é '
                                'autêntico, quem o produziu nem que ele existia antes dessa data.'},
    {'codigo': 'relogio', 'texto': 'As datas e horas são registradas pelo servidor do Vlado. Não há, nesta versão, carimbo do tempo de terceiro.'},
    {'codigo': 'ocr', 'texto': 'Páginas marcadas como OCR foram lidas por reconhecimento automático, sujeito a erro.'},
    {'codigo': 'ia', 'texto': 'A revisão feita por inteligência artificial não é humana nem independente. A conferência por pessoa está marcada em cada afirmação.'},
    {'codigo': 'ausencia', 'texto': 'A ausência de um dado nas buscas não prova que ele não exista no acervo ou fora dele.'},
    {'codigo': 'nao_e_parecer', 'texto': 'Este dossiê não é parecer jurídico.'}]


def textos_da_apuracao(root, case) -> list[dict]:
    """Os textos da matéria da apuração, os legíveis, para escolher de qual se monta o dossiê."""
    return [{'id': i['id'], 'titulo': i['estado']['titulo'], 'versao': i['estado']['versao'], 'ordem': redacao._ordem_do_texto(root, case, i['id'])}
            for i in sorted(redacao.listar(root, case), key=lambda x: x['id']) if not i['divergente']]


def resumo(root, case, texto_id=None) -> dict:
    """``dossie-resumo``: por texto, as contagens do dossiê (afirmações por estado, incompletas com o que falta, o que bloqueia a entrega, a
    publicação) para a pílula "5 incompletas para o dossiê" e o diálogo. Sem conferir hash de arquivo: só conta o que está salvo."""
    if texto_id is not None and not (isinstance(texto_id, str) and re.fullmatch(redacao.ID_TEXTO, texto_id)):
        raise ValueError('Texto da matéria inválido.')
    linhas = []
    for texto in textos_da_apuracao(root, case):
        if texto_id is not None and texto['id'] != texto_id:
            continue
        modelo = montar(root, case, texto['id'])
        # O que a entrega mostra de cada afirmação: o trecho com as tarjas já aplicadas, pela mesma função que faz o JSON e o PDF da entrega. A tela da entrega usa
        # este campo e nunca o trecho cru (o CPF e o nome que o editor marcou não aparecem numa lista de entrega).
        entrega = dossie_entrega.preparar(modelo, dossie_tarjas.decisoes(root, case, texto['id']))
        na_entrega = {a['identificador']: (a['trecho_publicado'] or {}).get('texto') or a['frase_da_mesa'] for a in entrega['afirmacoes']}
        incompletas = [{'identificador': a['identificador'], 'trecho': (a['trecho_publicado'] or {}).get('texto') or a['frase_da_mesa'],
                        'trecho_na_entrega': na_entrega[a['identificador']],
                        'faltam': a['faltam'], 'faltam_rotulos': a['faltam_rotulos'], 'bloqueia_a_entrega': a['bloqueia_a_entrega']}
                       for a in modelo['afirmacoes'] if not a['completa']]
        pub = modelo['cabecalho']['publicacao']
        # Para a tela: onde cabe «Conferi este trecho no original» (a página veio de OCR e ninguém conferiu) e quais afirmações a entrega diz apoiadas em documento
        # de fonte protegida (o editor marca, por afirmação, se o hash entra).
        ocr_pendentes = [{'identificador': a['identificador'], 'documento_id': e['documento_id'], 'documento_sha256': e['hash_do_original'],
                          'pagina_pdf': (e.get('localizador') or {}).get('pagina_pdf'), 'trecho': e.get('trecho')}
                         for a in modelo['afirmacoes'] for e in a['evidencias']
                         if e.get('disponivel') and e['papel'] != 'contexto' and e['texto_da_pagina']['status'] == 'nao_conferido']
        apoiadas = [{'identificador': a['identificador'], 'trecho_na_entrega': na_entrega[a['identificador']],
                     'documentos': sorted({e['documento_id'] for e in a['evidencias'] if e.get('disponivel') and e['papel'] == 'suporte' and e['documento']['rotulo']})}
                    for a in modelo['afirmacoes'] if a['estado_do_suporte'] == 'apoiada_em_fonte_protegida']
        linhas.append({'texto_id': texto['id'], 'titulo': texto['titulo'], 'ocr_pendentes': ocr_pendentes, 'apoiadas_em_fonte_protegida': apoiadas,
                        'versao_do_texto': texto['versao'], 'publicacao_registrada': pub is not None,
                       'publicado_em': pub and pub['publicado_em'], 'resumo': modelo['resumo'], 'incompletas': incompletas,
                       'bloqueios_da_entrega': [{k: v for k, v in i.items() if k != 'trecho'} for i in incompletas if i['bloqueia_a_entrega']],   # lista de entrega: só o trecho tarjado
                       'entrega_liberada': pub is not None and not any(i['bloqueia_a_entrega'] for i in incompletas) and modelo['resumo']['afirmacoes'] > 0,
                       'motivo_da_entrega_bloqueada': (None if pub is not None and modelo['resumo']['afirmacoes'] > 0 and not any(i['bloqueia_a_entrega'] for i in incompletas)
                                                       else 'Registre a publicação para gerar a versão de entrega.' if pub is None
                                                       else 'O texto ainda não tem afirmações a conferir.' if modelo['resumo']['afirmacoes'] == 0
                                                       else 'Há afirmação sem suporte documental e sem justificativa.')})
    if texto_id is not None and not linhas:
        raise ValueError('Texto da matéria não encontrado nesta apuração.')
    return {'caso': case, 'textos': linhas, 'total': len(linhas), 'faltas': FALTAS}
