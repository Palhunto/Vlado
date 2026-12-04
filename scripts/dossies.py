"""As gerações do dossiê de verificação (D3; R-DOS-8, R-DOS-11).

``gerar_interno`` monta o modelo do dossiê (``dossie.montar``, com o hash de cada original recalculado: se algum mudou, não gera), tira o JSON, junta os
originais permitidos num pacote determinístico (``dossie_pacote``) e **registra a geração**: quem, quando, a versão, o número, o destinatário (na
versão de entrega) e o SHA-256 do JSON, do PDF e do pacote. Cada geração é um registro novo, com histórico imutável, e os arquivos ficam numa pasta
própria (``casos/<caso>/dossies/<id>/``): uma geração nunca sobrescreve a anterior. Ler um arquivo confere o hash dele contra o do registro, então um
arquivo trocado no disco não é entregue como se fosse o gerado: ``ler`` confere os bytes inteiros na memória; ``conferir`` e ``pedacos``, para o
envio em pedaços, conferem antes e de novo enquanto enviam, e seguram o último pedaço até o hash bater. Gera sem modelo de IA e sem rede, em
segundos, do estado salvo (R-DOS-10).
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
import re
import shutil
import threading

import caderno
import comum
from comum import dentro, ler_json, pasta_preparacao, sha256
import dossie
import dossie_entrega
import dossie_pacote
import dossie_pdf
import dossie_tarjas
import evidencias as ev
import fonte_protegida
import origens

log = logging.getLogger('vlado.dossies')
PADROES = {'texto_id': None, 'versao_do_dossie': None, 'numero': None, 'destinatario': None, 'publicacao_id': None, 'texto_publicado_sha256': None,
           'json_sha256': None, 'pdf_sha256': None, 'pacote_sha256': None, 'pacote_bytes': None, 'arquivos': [], 'afirmacoes': None, 'incompletas': None,
           'bloqueiam_a_entrega': None, 'antes_da_publicacao': None, 'documentos_expostos': None, 'conteudo_sha256': None, 'recortes_nao_prontos': None}
VERSOES = ('interno', 'entrega')
ARQUIVOS = {'pacote': ('pacote.zip', 'application/zip'), 'json': ('dossie.json', 'application/json'), 'pdf': ('dossie.pdf', 'application/pdf')}
HASH = re.compile(r'[a-f0-9]{64}')
LIMITE_POR_TEXTO = 50  # gerações de um texto: cada uma guarda um pacote no disco; passado disso, recusa clara
LIMITE_DE_RECORTES = 150  # cada recorte é uma tarefa no processo isolado: o teto mantém a geração em segundos


def _pasta(root, case):
    caderno._pasta(root, case)
    return dentro(root, f'casos/{case}/dossies')


def _regras(state):
    """Regras puras, reaplicadas pelo Core na leitura de cada evento do histórico."""
    if not isinstance(state['texto_id'], str) or state['versao_do_dossie'] not in VERSOES or type(state['numero']) is not int or state['numero'] < 1:
        raise ValueError('Geração do dossiê inválida.')
    for campo in ('json_sha256', 'pacote_sha256'):
        if not HASH.fullmatch(str(state[campo])):
            raise ValueError('Hash da geração do dossiê inválido.')
    if state['pdf_sha256'] is not None and not HASH.fullmatch(str(state['pdf_sha256'])):
        raise ValueError('Hash do PDF da geração inválido.')
    if (state['versao_do_dossie'] == 'entrega') != bool(state['destinatario']):
        raise ValueError('O destinatário vale só para a versão de entrega, e ela o exige.')
    if type(state['recortes_nao_prontos']) is not int or state['recortes_nao_prontos'] < 0:
        raise ValueError('Contagem de recortes não prontos da geração inválida.')
    if (not isinstance(state['documentos_expostos'], list) or any(not isinstance(d, str) or not d for d in state['documentos_expostos'])
            or not HASH.fullmatch(str(state['conteudo_sha256']))):
        raise ValueError('Documentos expostos ou conteúdo da geração inválidos.')
    if not isinstance(state['arquivos'], list) or any(not isinstance(a, dict) or set(a) != {'caminho', 'sha256', 'bytes'} for a in state['arquivos']):
        raise ValueError('Lista de arquivos da geração inválida.')


def _normalizar(root, case, data, atual, identificador):
    if atual is not None:
        raise ValueError('Uma geração do dossiê não se altera: gere outra.')
    if set(data) != set(PADROES):
        raise ValueError('Campos inválidos no registro da geração do dossiê.')
    state = {k: data[k] for k in PADROES}
    _regras(state)
    return state


COLECAO = ev.Colecao('dossies', 'Z', PADROES, _normalizar, _regras, 'gerações do dossiê')


MOTIVO_DA_RETIRADA = ('Um documento citado nesta geração passou a ser fonte protegida depois dela. O pacote, o JSON e o PDF não são mais entregues: '
                      'gere o dossiê de novo, que sai sem os arquivos e sem o nome desse documento.')
ARQUIVO_MUDOU = 'O arquivo desta geração mudou ou não está acessível: gere o dossiê de novo. Nada foi entregue.'
# Só no log: no envio em pedaços, os cabeçalhos já saíram quando se descobre; o navegador vê o download incompleto.
MUDOU_NO_ENVIO = 'O arquivo desta geração mudou durante o envio: o download foi interrompido antes do último pedaço.'


def _protegidos(root, case) -> frozenset:
    return fonte_protegida.protegidos(root, case)


def _visao(record, protegidos=frozenset()):
    estado, primeiro = record['estado'], record['historico'][0]
    retirada = bool(set(estado['documentos_expostos']) & protegidos)
    base = {k: estado[k] for k in PADROES}
    if retirada:  # nada do que levaria ao documento: sem a lista de arquivos nem o que se baixa
        base['arquivos'] = []
    return {'id': record['id'], 'sha256': record['sha256'], **base, 'gerado_por': primeiro['autor'], 'gerado_em_utc': primeiro['em_utc'],
            'retirada': retirada, 'motivo_da_retirada': MOTIVO_DA_RETIRADA if retirada else None,
            'arquivos_para_baixar': [] if retirada else [nome for nome in ARQUIVOS if nome != 'pdf' or estado['pdf_sha256']]}


def detalhe(root, case, identificador):
    return _visao(COLECAO.detalhe(root, case, identificador), _protegidos(root, case))


def listar(root, case, texto_id=None, versao=None):
    """As gerações da apuração (de um texto e de uma versão, se pedidos), da mais recente para a mais antiga, e as ilegíveis à parte. A que
    cita documento que hoje é fonte protegida vem marcada ``retirada``, com o motivo, e não se baixa."""
    if texto_id is not None and not (isinstance(texto_id, str) and re.fullmatch(r'C[a-f0-9]{32}', texto_id)):
        raise ValueError('Texto da matéria inválido.')
    linhas, broken, protegidos = [], [], _protegidos(root, case)
    for item in COLECAO.listar(root, case):
        if item['divergente']:
            broken.append({'id': item['id'], 'erro': item['erro']})
        elif (texto_id is None or item['estado']['texto_id'] == texto_id) and (versao is None or item['estado']['versao_do_dossie'] == versao):
            linhas.append(_visao(item, protegidos))
    linhas.sort(key=lambda g: (g['gerado_em_utc'], g['id']), reverse=True)
    return {'caso': case, 'geracoes': linhas, 'total': len(linhas), 'divergentes': broken}


def localizar(root, case, identificador, nome, versao=None):
    """Valida o pedido de um arquivo da geração e diz onde ele está: ``(caminho, nome_do_arquivo, mime, sha256_esperado)``. Não lê o arquivo: o
    servidor o lê e o envia fora da trava, inteiro por ``ler`` ou em pedaços por ``conferir`` e ``pedacos``, que conferem o hash no que sai.
    Nenhum caminho vem do cliente."""
    if nome not in ARQUIVOS:
        raise ValueError('Escolha o arquivo: pacote, json ou pdf.')
    registro = COLECAO.detalhe(root, case, identificador)
    estado = registro['estado']
    if versao is not None and estado['versao_do_dossie'] != versao:
        raise ValueError('Esta geração não é desta lista.')
    if set(estado['documentos_expostos']) & _protegidos(root, case):
        raise ValueError(MOTIVO_DA_RETIRADA)
    esperado = {'pacote': estado['pacote_sha256'], 'json': estado['json_sha256'], 'pdf': estado['pdf_sha256']}[nome]
    if esperado is None:
        raise ValueError('Esta geração não tem esse arquivo.')
    arquivo_, mime = ARQUIVOS[nome]
    caminho = dentro(_pasta(root, case), f'{identificador}/{arquivo_}')
    if not caminho.is_file():
        raise ValueError(ARQUIVO_MUDOU)
    return caminho, f'dossie_{case}_{identificador}_{estado["versao_do_dossie"]}{caminho.suffix}', mime, esperado


def ler(localizado) -> tuple[bytes, str, str]:
    """``(bytes, nome_do_arquivo, mime)``, com o hash conferido nos próprios bytes que saem. Lê o arquivo inteiro na memória (um pacote chega a
    512 MB): o envio em pedaços usa ``conferir`` e ``pedacos``."""
    caminho, nome, mime, esperado = localizado
    try:
        conteudo = caminho.read_bytes()
    except OSError:
        conteudo = None
    if conteudo is None or hashlib.sha256(conteudo).hexdigest() != esperado:
        raise ValueError(ARQUIVO_MUDOU)
    return conteudo, nome, mime


def conferir(localizado) -> dict:
    """Para o envio em pedaços: ``{caminho, bytes, sha256, nome, mime}`` do arquivo da geração, com o hash conferido numa leitura em pedaços, sem
    o arquivo inteiro na memória. Recusa com a frase de ``ler`` (código ``dossie_arquivo_mudou``), antes de qualquer cabeçalho: é este passo que
    dá a resposta de erro normal. Depois, ``pedacos`` lê de novo e confere outra vez enquanto envia."""
    caminho, nome, mime, esperado = localizado
    try:
        sha, tamanho = dossie_pacote.sha256_e_tamanho(caminho)
    except OSError:
        sha, tamanho = None, 0
    if sha != esperado:
        raise ValueError(ARQUIVO_MUDOU)
    return {'caminho': caminho, 'bytes': tamanho, 'sha256': sha, 'nome': nome, 'mime': mime}


def pedacos(conferido: dict):
    """Os bytes do arquivo conferido, em pedaços de até ``dossie_pacote.PEDACO`` (1 MB), lidos de novo e conferidos outra vez enquanto saem.

    - O último pedaço só sai depois de o tamanho e o hash baterem com os de ``conferir``. Se o arquivo mudou ou sumiu no meio, o gerador lança
      (``ValueError`` com ``MUDOU_NO_ENVIO``, ou o ``OSError`` da leitura) antes dele: o navegador vê o download incompleto, nunca um arquivo
      inteiro e diferente do registrado.
    - Nunca passa do tamanho conferido: o que cresceu para ali.
    - O arquivo fica aberto só durante cada leitura. No Windows, apagar a apuração no meio do envio não esbarra num arquivo aberto (o envio
      para com o ``OSError`` da leitura seguinte)."""
    soma, lidos, guardado = hashlib.sha256(), 0, None
    while True:
        with open(conferido['caminho'], 'rb') as entrada:
            entrada.seek(lidos)
            pedaco = entrada.read(min(dossie_pacote.PEDACO, conferido['bytes'] - lidos + 1))
        if not pedaco:
            break
        lidos += len(pedaco)
        if lidos > conferido['bytes']:
            raise ValueError(MUDOU_NO_ENVIO)
        soma.update(pedaco)
        if guardado is not None:
            yield guardado
        guardado = pedaco
    if lidos != conferido['bytes'] or soma.hexdigest() != conferido['sha256']:
        raise ValueError(MUDOU_NO_ENVIO)
    if guardado is not None:
        yield guardado


def arquivo(root, case, identificador, nome, versao=None):
    """``(bytes, nome_do_arquivo, mime)`` de um arquivo da geração, com o hash conferido contra o do registro."""
    return ler(localizar(root, case, identificador, nome, versao))


def _commit_do_vlado() -> str | None:
    """O commit do Vlado lido de ``.git`` (sem chamar o git); ``None`` numa instalação sem repositório."""
    try:
        cabeca = (comum.ROOT / '.git' / 'HEAD').read_text(encoding='utf-8').strip()
        if cabeca.startswith('ref: '):
            cabeca = (comum.ROOT / '.git' / cabeca[5:]).read_text(encoding='utf-8').strip()
        return cabeca if re.fullmatch(r'[a-f0-9]{40}', cabeca) else None
    except (OSError, ValueError, AttributeError):
        return None


def _ia_da_rodada(root, case, rodada) -> dict | None:
    """O modelo e as ferramentas "como informados no registro da rodada"; ``None`` (e nunca um palpite) se a rodada não os registrou."""
    try:
        registro = ler_json(dentro(root, f'execucoes/{case}/{rodada}/saidas/codex_execucao.json'))
    except (OSError, ValueError, TypeError):
        return None
    achados = {k: registro[k] for k in ('modelo', 'ferramentas', 'versao_codex', 'esforco') if isinstance(registro, dict) and registro.get(k) is not None}
    return achados or None


def _recortador_padrao():
    """O recortador do processo isolado (``fila_extracao.recortar_pagina``, SEG-01): é ele que abre o PDF, nunca a Mesa. ``None`` onde ele não existe."""
    try:
        import fila_extracao
    except ImportError:
        return None
    return getattr(fila_extracao, 'recortar_pagina', None)


_CACHE_DE_RECORTES: 'OrderedDict[tuple, object]' = OrderedDict()
_BYTES_DO_CACHE = [0]
LIMITE_DO_CACHE = 64 * 1024 * 1024  # bytes de PNG guardados entre o pedido fora da trava e a geração dentro dela
_TRAVA_DO_CACHE = threading.Lock()
INDISPONIVEL_NO_AMBIENTE = 'não está disponível'


def _simultaneos() -> int:
    """Quantos recortes correm ao mesmo tempo, em toda a Mesa (``VLADO_RECORTES_SIMULTANEOS``, de 1 a 8; padrão 2): cada um sobe um processo isolado novo,
    e doze gerações ao mesmo tempo, sem teto, davam doze processos de uma vez."""
    try:
        return min(8, max(1, int(os.environ.get('VLADO_RECORTES_SIMULTANEOS') or 2)))
    except ValueError:
        return 2


_VAGAS_DE_RECORTE = threading.BoundedSemaphore(_simultaneos())


def _recortar(recortador, caminho, pagina, trecho):
    """Uma chamada ao recortador, esperando vaga: o teto vale para todas as gerações juntas, não por geração."""
    with _VAGAS_DE_RECORTE:
        return recortador(caminho, pagina, trecho)


def _tamanho_da_resposta(resposta) -> int:
    return len(resposta.get('png') or b'') if isinstance(resposta, dict) else 0


def _guardar(chave, resposta):
    """Guarda a resposta do recortador (ou a recusa dele, que também vale: não se pede de novo dentro da trava), do mais novo para o mais velho."""
    with _TRAVA_DO_CACHE:
        antigo = _CACHE_DE_RECORTES.pop(chave, None)
        _BYTES_DO_CACHE[0] -= _tamanho_da_resposta(antigo)
        _CACHE_DE_RECORTES[chave] = resposta
        _BYTES_DO_CACHE[0] += _tamanho_da_resposta(resposta)
        while _BYTES_DO_CACHE[0] > LIMITE_DO_CACHE and len(_CACHE_DE_RECORTES) > 1:
            _, velho = _CACHE_DE_RECORTES.popitem(last=False)
            _BYTES_DO_CACHE[0] -= _tamanho_da_resposta(velho)


def _do_cache(chave, retirar=False):
    with _TRAVA_DO_CACHE:
        if chave in _CACHE_DE_RECORTES:
            if retirar:  # a geração consome o que o pedido fora da trava deixou: não fica resposta velha guardada
                resposta = _CACHE_DE_RECORTES.pop(chave)
                _BYTES_DO_CACHE[0] -= _tamanho_da_resposta(resposta)
                return True, resposta
            _CACHE_DE_RECORTES.move_to_end(chave)
            return True, _CACHE_DE_RECORTES[chave]
    return False, None


def _chave_do_cache(recortador, pedido):
    """A chave leva o próprio recortador: a resposta de um não serve a outro (o do servidor é sempre o mesmo objeto; os dos testes, não)."""
    return (recortador, *pedido['cache'])


def planejar_recortes(root, case, modelo) -> list[dict]:
    """Os recortes que o dossiê pede: ``[{chave, cache, documento_id, pagina, trecho, caminho}]`` (um por trecho citado com página de PDF, até
    ``LIMITE_DE_RECORTES``). O original é conferido contra o hash (``caderno._original``); o de fonte protegida não tem recorte. Só lê: serve à
    geração e ao pedido feito antes dela, fora da trava. A chave do cache leva o hash do original, a página e o trecho."""
    origem, _ = caderno.contexto(root, case)
    protegidos = set(fonte_protegida.protegidos(root, case))
    pedidos, vistos, lidos = [], set(), {}
    for a in modelo['afirmacoes']:
        for e in a['evidencias']:
            pagina = (e.get('localizador') or {}).get('pagina_pdf') if e.get('disponivel') else None
            if not isinstance(pagina, int) or not isinstance((e['documento'] or {}).get('paginas'), int) or e['documento_id'] in protegidos:
                continue
            chave = dossie_pdf.chave_do_recorte(e['documento_id'], pagina, e['trecho'])
            if chave in vistos:
                continue
            vistos.add(chave)
            if len(vistos) > LIMITE_DE_RECORTES:
                return pedidos
            doc = next((d for d in origem['manifesto']['documentos'] if d['id'] == e['documento_id']), None)
            if doc is None:
                continue
            caminho = caderno._original(root, origem, e['documento_id'], doc['sha256'], lidos)[0]
            pedidos.append({'chave': chave, 'cache': (doc['sha256'], pagina, chave[2]), 'documento_id': e['documento_id'], 'pagina': pagina,
                            'trecho': e['trecho'], 'caminho': caminho})
    return pedidos


def aquecer_recortes(pedidos, recortador) -> int:
    """Pede ao recortador (que roda no processo isolado, cerca de meio segundo por recorte) o que ainda não está no cache, e guarda. **Não toma
    trava nenhuma**: o servidor o chama entre a leitura que planeja e a escrita que gera, para que o tempo do recorte não segure a Mesa de ninguém.
    Para no primeiro "não está disponível". Devolve quantos recortes novos pediu."""
    if recortador is None:
        return 0
    pedidos_feitos = 0
    for pedido in pedidos:
        chave = _chave_do_cache(recortador, pedido)
        if _do_cache(chave)[0]:
            continue
        try:
            resposta = _recortar(recortador, pedido['caminho'], pedido['pagina'], pedido['trecho'])
        except ValueError as exc:
            _guardar(chave, exc)
            pedidos_feitos += 1
            if INDISPONIVEL_NO_AMBIENTE in str(exc):
                break
            continue
        _guardar(chave, resposta)
        pedidos_feitos += 1
    return pedidos_feitos


def _imagem_valida(resposta) -> bool:
    """A resposta do recortador que vira imagem no dossiê: PNG em bytes **e o trecho inteiro achado** (``achou`` verdadeiro, ``achado == "trecho"``).
    Com ``achado`` ``"so_inicio"`` (só as primeiras palavras casaram) ou ``"nenhum"`` o PNG é a página inteira: não mostra o que se cita, e a
    evidência sai sem imagem."""
    if not isinstance(resposta, dict) or not isinstance(resposta.get('png'), bytes) or not resposta['png']:
        return False
    return resposta.get('achou') is True and resposta.get('achado', 'trecho') == 'trecho'


def _sha_do_trecho(trecho_normalizado) -> str:
    return dossie_pacote.sha256_de(trecho_normalizado.encode('utf-8'))


def obter_recortes(root, case, modelo, recortador, somente_cache=False) -> tuple[dict, list[dict]]:
    """O recorte do original de cada evidência citada com página de PDF, pelo ``recortador(pdf, pagina, trecho)`` (processo isolado: SEG-01). Usa o
    que o servidor já pediu fora da trava (``aquecer_recortes``) e só chama o recortador para o que faltar (fora do servidor, nos testes e na linha
    de comando). Onde o recortador falta ou o processo isolado não sobe, a evidência sai sem a imagem e o PDF o diz. Devolve ``(png por chave,
    metadados)``; o recorte que não achou o trecho inteiro entra nos metadados com ``motivo`` (``so_inicio`` ou ``nenhum``) e sem imagem.

    ``somente_cache``: só usa o que já estava pronto e **nunca chama o recortador** (nem espera vaga no teto de simultaneidade): é como o servidor
    gera, segurando a trava exclusiva, depois de pedir os recortes sem trava nenhuma. O que não estava pronto sai sem imagem, com o motivo
    ``nao_pronto`` (a geração com recorte assim não é reaproveitada como "nada mudou")."""
    if recortador is None:
        return {}, []
    recortes, metadados = {}, []
    for pedido in planejar_recortes(root, case, modelo):
        achado, resposta = _do_cache(_chave_do_cache(recortador, pedido))  # a geração não retira do cache: a resposta é a mesma para quem pedir de novo
        if not achado and somente_cache:
            metadados.append({'documento_id': pedido['documento_id'], 'pagina_pdf': pedido['pagina'], 'trecho_sha256': _sha_do_trecho(pedido['chave'][2]),
                              'achou': False, 'retangulo': None, 'png_sha256': None, 'motivo': 'nao_pronto'})
            continue
        if not achado:
            try:
                resposta = _recortar(recortador, pedido['caminho'], pedido['pagina'], pedido['trecho'])
            except ValueError as exc:
                resposta = exc
        if isinstance(resposta, ValueError):
            if INDISPONIVEL_NO_AMBIENTE in str(resposta):  # o processo isolado não sobe aqui: não adianta tentar as outras
                break
            continue
        base = {'documento_id': pedido['documento_id'], 'pagina_pdf': pedido['pagina'], 'trecho_sha256': _sha_do_trecho(pedido['chave'][2])}
        if _imagem_valida(resposta) and not dossie_pdf.recorte_utilizavel(resposta['png']):
            metadados.append({**base, 'achou': True, 'retangulo': resposta.get('retangulo'), 'png_sha256': None, 'motivo': 'grande_demais'})
        elif _imagem_valida(resposta):
            recortes[pedido['chave']] = resposta['png']
            metadados.append({**base, 'achou': bool(resposta.get('achou')), 'retangulo': resposta.get('retangulo'),
                              'png_sha256': dossie_pacote.sha256_de(resposta['png'])})
        elif isinstance(resposta, dict) and resposta.get('png'):
            motivo = resposta.get('achado') if resposta.get('achado') in ('so_inicio', 'nenhum') else 'nenhum'
            metadados.append({**base, 'achou': False, 'retangulo': None, 'png_sha256': None, 'motivo': motivo})
    return recortes, metadados


def contar_imagens(modelo, recortes, metadados=()) -> dict:
    """Dos trechos citados no dossiê, quantos têm a imagem do original e por que os outros não têm: ``{total, com_imagem, sem_pdf, fonte_protegida,
    sem_o_recorte}``. Calculado do próprio pacote (do que o recortador devolveu), nunca da intenção."""
    c = {'total': 0, 'com_imagem': 0, 'sem_pdf': 0, 'fonte_protegida': 0, 'so_o_inicio': 0, 'nao_achado': 0, 'grande_demais': 0, 'nao_pronto': 0, 'sem_o_recorte': 0}
    motivos = {(m['documento_id'], m['pagina_pdf'], m['trecho_sha256']): m.get('motivo') for m in metadados if m.get('motivo')}
    for a in modelo['afirmacoes']:
        for e in a['evidencias']:
            if not e.get('disponivel') or not e.get('trecho'):
                continue
            c['total'] += 1
            pagina = (e.get('localizador') or {}).get('pagina_pdf')
            if e['documento']['rotulo']:
                c['fonte_protegida'] += 1
            elif not isinstance(pagina, int) or not isinstance(e['documento'].get('paginas'), int):
                c['sem_pdf'] += 1
            elif dossie_pdf.chave_do_recorte(e['documento_id'], pagina, e['trecho']) in recortes:
                c['com_imagem'] += 1
            elif motivos.get((e['documento_id'], pagina, _sha_do_trecho(' '.join(str(e['trecho']).split())))) == 'so_inicio':
                c['so_o_inicio'] += 1
            elif motivos.get((e['documento_id'], pagina, _sha_do_trecho(' '.join(str(e['trecho']).split())))) == 'nenhum':
                c['nao_achado'] += 1
            elif motivos.get((e['documento_id'], pagina, _sha_do_trecho(' '.join(str(e['trecho']).split())))) == 'grande_demais':
                c['grande_demais'] += 1
            elif motivos.get((e['documento_id'], pagina, _sha_do_trecho(' '.join(str(e['trecho']).split())))) == 'nao_pronto':
                c['nao_pronto'] += 1
            else:
                c['sem_o_recorte'] += 1
    return c


def declaracao_do_ocr(c: dict) -> str:
    """A declaração fixa do OCR, com a conta das imagens do original que este dossiê traz (e o porquê das que faltam)."""
    texto = 'Páginas marcadas como OCR foram lidas por reconhecimento automático, sujeito a erro. '
    if not c['total']:
        return texto + 'Nenhum trecho de documento é citado neste dossiê.'
    texto += f'Imagem do original: {c["com_imagem"]} de {c["total"]} trechos citados.'
    motivos = [m for m in (f'{c["sem_pdf"]} de documento que não é PDF', f'{c["fonte_protegida"]} de fonte protegida (nunca têm imagem)',
                           f'{c.get("so_o_inicio", 0)} em que só o início do trecho foi achado na página',
                           f'{c.get("nao_achado", 0)} em que o trecho não foi achado na página',
                           f'{c.get("grande_demais", 0)} com a imagem grande demais para o PDF',
                           f'{c.get("nao_pronto", 0)} cujo recorte ainda não estava pronto (gere o dossiê de novo)',
                           f'{c["sem_o_recorte"]} porque o recorte do original não estava disponível neste ambiente') if not m.startswith('0 ')]
    return texto + (' Sem imagem: ' + '; '.join(motivos) + '.' if motivos else ' Todos trazem a imagem do original.')


def gerar_interno(root, data, conta=None, agora: datetime | None = None, pdf=None, recortador='padrao') -> dict:
    """``dossie-gerar-interno``: ``{caso, requisicao_id, autor?, texto_id}``. Repetir a mesma tentativa devolve a geração que ela fez; o mesmo
    ``requisicao_id`` com outro texto, ou o de uma versão de entrega, é recusado (C11)."""
    if not isinstance(data, dict) or set(data) - {'caso', 'requisicao_id', 'autor', 'texto_id'}:
        raise ValueError('Campos inválidos na geração do dossiê.')
    return _gerar(root, data, conta, 'interno', None, agora, pdf, recortador)


def gerar_entrega(root, data, conta=None, agora: datetime | None = None, pdf=None) -> dict:
    """``dossie-gerar-entrega``: ``{caso, requisicao_id, autor?, texto_id, destinatario, incluir_originais?, hash_de_fonte_protegida?}``. A versão de
    entrega vai a quem não é da redação: exige o destinatário, a publicação registrada e nenhuma afirmação publicada sem suporte e sem
    justificativa; sai tarjada, sem imagem do original e (salvo ``incluir_originais``) sem os arquivos originais. ``hash_de_fonte_protegida``: os
    identificadores das afirmações em que o editor marcou o hash do documento de fonte protegida (sem a marca, ele sai sem hash)."""
    campos = {'caso', 'requisicao_id', 'autor', 'texto_id', 'destinatario', 'incluir_originais', 'hash_de_fonte_protegida'}
    if not isinstance(data, dict) or set(data) - campos:
        raise ValueError('Campos inválidos na geração da versão de entrega.')
    destinatario = caderno._texto(data.get('destinatario'), 'Para quem vai', 200)
    incluir = data.get('incluir_originais', False)
    marcadas = data.get('hash_de_fonte_protegida', [])
    if not isinstance(incluir, bool):
        raise ValueError('Incluir os originais: escolha sim ou não.')
    if not isinstance(marcadas, list) or len(marcadas) > 500 or any(not isinstance(m, str) or not re.fullmatch(r'AF-[A-Za-z0-9_.-]+-\d+(?:-T\d+)?', m) for m in marcadas):
        raise ValueError('Hash de fonte protegida: informe os identificadores das afirmações.')
    return _gerar(root, data, conta, 'entrega', destinatario, agora, pdf, None, {'incluir_originais': incluir, 'hash': sorted(set(marcadas))})


def _gerar(root, data, conta, versao, destinatario, agora, pdf_da_geracao, recortador='padrao', entrega=None):
    agora = agora or datetime.now(timezone.utc)
    case, rid, texto_id = data.get('caso'), data.get('requisicao_id'), data.get('texto_id')
    pasta = _pasta(root, case)
    if not isinstance(rid, str) or not re.fullmatch(r'[a-f0-9]{32}', rid):
        raise ValueError('Identidade de salvamento inválida.')
    identificador = 'Z' + rid
    if dentro(pasta, identificador).exists():
        feita = detalhe(root, case, identificador)
        # C11 da segunda passada da Tranca: só é a mesma tentativa se a geração achada é da mesma versão e do mesmo texto. Com o id de outra (o de
        # uma entrega pedido como versão interna, por quem não pode ver entregas), recusa sem devolver nada dela.
        if (feita['versao_do_dossie'], feita['texto_id']) != (versao, texto_id):
            raise ValueError('Identidade de salvamento inválida.')
        return feita  # a mesma tentativa: devolve a geração que ela fez
    quem = caderno.autoria(conta, data.get('autor'), 'Autor da geração')
    indisponiveis = []
    modelo = dossie.montar(root, case, texto_id, conferir_hashes=True, agora=agora, indisponiveis=indisponiveis)
    if indisponiveis:  # C1: o motivo cru fica no log de quem opera, sem o nome de arquivo de fonte protegida; o dossiê só leva o motivo fechado
        log.warning('dossiê da apuração %s, texto %s: %d evidência(s) indisponível(is): %s', case, texto_id, len(indisponiveis),
                    fonte_protegida.ocultar(root, case, '; '.join(f'{documento}: {erro}' for documento, erro in dict.fromkeys(indisponiveis))))
    protegidos = set(fonte_protegida.protegidos(root, case))
    citados = {e['documento_id'] for a in modelo['afirmacoes'] for e in a['evidencias'] if e.get('disponivel')}
    # Os documentos que a geração cita, com ou sem evidência disponível: se um deles vira fonte protegida depois, a geração é retirada (C1).
    mencionados = citados | {e['documento_id'] for a in modelo['afirmacoes'] for e in a['evidencias'] if isinstance(e.get('documento_id'), str)}
    if versao == 'entrega':
        motivos = dossie_entrega.bloqueios(modelo)
        if motivos:
            raise ValueError('A versão de entrega não foi gerada. ' + ' '.join(motivos))
        fora = set(entrega['hash']) - dossie_entrega.afirmacoes_com_fonte_protegida(modelo)
        if fora:
            raise ValueError('Hash de fonte protegida: estas afirmações não citam documento de fonte protegida: ' + ', '.join(sorted(fora)) + '.')
        modelo = dossie_entrega.preparar(modelo, dossie_tarjas.decisoes(root, case, texto_id), entrega['hash'], entrega['incluir_originais'])
        # Sem os originais, só a nota do que nunca vai (a fonte protegida) entra na lista, sem ler arquivo nenhum.
        incluidos, nao_incluidos = dossie_pacote.arquivos_dos_documentos(root, case, citados if entrega['incluir_originais'] else citados & protegidos, protegidos)
    else:
        incluidos, nao_incluidos = dossie_pacote.arquivos_dos_documentos(root, case, citados, protegidos)
    with caderno._trava(pasta):
        do_texto = [i for i in COLECAO.listar(root, case) if not i['divergente'] and i['estado']['texto_id'] == texto_id]
        if len(do_texto) >= LIMITE_POR_TEXTO:
            raise ValueError(f'Este texto já tem {LIMITE_POR_TEXTO} gerações do dossiê, o limite. Use a mais recente, ou peça ao dono da redação '
                             'para arquivar a apuração.')
        existentes = [i for i in do_texto if i['estado']['versao_do_dossie'] == versao]
        numero = len(existentes) + 1
        publicacao = modelo['cabecalho']['publicacao']
        modelo['pacote'] = {**modelo.get('pacote', {}), 'arquivos': [{k: a[k] for k in ('caminho', 'sha256', 'bytes', 'documento_id', 'tipo')} for a in incluidos],
                            'nao_incluidos': nao_incluidos}
        modelo['geracao'] = {'id': identificador, 'numero': numero, 'versao': versao, 'destinatario': destinatario, 'gerado_por': quem['autor'],
                             'gerado_em_utc': agora.isoformat(timespec='seconds')}
        modelo['vlado'] = {'versao_dos_prompts': comum.VERSAO_PROMPTS, 'commit': _commit_do_vlado()}
        modelo['cabecalho']['ia_como_informada_no_registro_da_rodada'] = {
            r: _ia_da_rodada(root, case, r.split('/')[0]) for r in modelo['cabecalho']['rodadas_usadas']}
        # C1, em reforço: os arquivos do dossiê passam pelo mesmo filtro das respostas do servidor; nenhum texto (justificativa, observação,
        # motivo) leva o nome recebido nem o nome do arquivo de documento de fonte protegida.
        modelo = fonte_protegida.ocultar(root, case, modelo)
        # Nada mudou desde a última geração do mesmo texto: devolve a que existe, sem gravar outra. O conteúdo é o do modelo sem o que é só desta
        # geração (o identificador, o número, quem e quando).
        somente_cache = recortador == 'so_o_pronto'
        efetivo = _recortador_padrao() if recortador in ('padrao', 'so_o_pronto') else recortador
        conteudo_sha256 = dossie_pacote.sha256_de(dossie_pacote.json_do_dossie(
            {**{k: v for k, v in modelo.items() if k not in ('geracao', 'gerado_em_utc')}, 'com_recortador': efetivo is not None}))
        protegidos_hoje = _protegidos(root, case)
        igual = next((i for i in sorted(existentes, key=lambda x: x['historico'][0]['em_utc'], reverse=True)
                      if i['estado']['conteudo_sha256'] == conteudo_sha256 and i['estado']['destinatario'] == destinatario
                      and i['estado']['recortes_nao_prontos'] == 0  # a geração que saiu sem recortes por não estarem prontos não vale como "igual"
                      and not set(i['estado']['documentos_expostos']) & protegidos_hoje), None)
        if igual is not None:
            return detalhe(root, case, igual['id'])
        recortes, metadados_dos_recortes = ({}, []) if pdf_da_geracao is not None or versao == 'entrega' else obter_recortes(
            root, case, modelo, efetivo, somente_cache=somente_cache)
        modelo['pacote']['recortes'] = metadados_dos_recortes
        if versao != 'entrega':  # a entrega não traz imagem nenhuma e diz isso na própria declaração (dossie_entrega)
            modelo['declaracoes_fixas'] = [{**d, 'texto': declaracao_do_ocr(contar_imagens(modelo, recortes, metadados_dos_recortes))} if d['codigo'] == 'ocr' else d
                                           for d in modelo['declaracoes_fixas']]
        json_bytes = dossie_pacote.json_do_dossie(modelo)
        pdf_bytes = (pdf_da_geracao(modelo) if callable(pdf_da_geracao) else pdf_da_geracao) if pdf_da_geracao is not None else dossie_pdf.gerar_pdf(modelo, recortes)
        with pasta_preparacao(pasta, '.preparacao_') as staging:
            destino = staging / identificador
            destino.mkdir()
            # O ZIP vai direto para o arquivo, um anexo por vez e em pedaços: nem os originais nem o pacote ficam inteiros na memória (antes,
            # cerca de 2,8 vezes o pacote). O original que mudou depois de conferido interrompe aqui, e a pasta de preparo sai com o que tinha.
            pacote_sha256, pacote_bytes, arquivos = dossie_pacote.gravar_pacote(destino / 'pacote.zip', json_bytes, pdf_bytes, incluidos)
            estado = {'texto_id': texto_id, 'versao_do_dossie': versao, 'numero': numero, 'destinatario': destinatario,
                      'publicacao_id': publicacao and publicacao['id'], 'texto_publicado_sha256': publicacao and publicacao['texto_sha256'],
                      'json_sha256': dossie_pacote.sha256_de(json_bytes), 'pdf_sha256': pdf_bytes is not None and dossie_pacote.sha256_de(pdf_bytes) or None,
                      'pacote_sha256': pacote_sha256, 'pacote_bytes': pacote_bytes, 'arquivos': arquivos,
                      'afirmacoes': modelo['resumo']['afirmacoes'], 'incompletas': modelo['resumo']['incompletas'],
                      'bloqueiam_a_entrega': modelo['resumo']['bloqueiam_a_entrega'], 'antes_da_publicacao': modelo['cabecalho']['antes_da_publicacao'],
                      'documentos_expostos': sorted(mencionados - protegidos), 'conteudo_sha256': conteudo_sha256,
                      'recortes_nao_prontos': sum(1 for m in metadados_dos_recortes if m.get('motivo') == 'nao_pronto')}
            (destino / 'dossie.json').write_bytes(json_bytes)
            if pdf_bytes is not None:
                (destino / 'dossie.pdf').write_bytes(pdf_bytes)
            destino.rename(dentro(pasta, identificador))
        try:
            COLECAO.salvar(root, {'caso': case, 'requisicao_id': rid, 'autor': data.get('autor'), **estado}, 'criar', conta)
        except Exception:
            shutil.rmtree(dentro(pasta, identificador), ignore_errors=True)  # sem registro não fica arquivo órfão
            raise
    return detalhe(root, case, identificador)
