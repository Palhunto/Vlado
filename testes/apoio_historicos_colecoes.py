"""Construtores de histórico (apoio_historicos) das coleções que já têm classe de teste com ambiente pronto:
origens, OCR, outro lado, publicações, gerações do dossiê, conferência da redação e hipóteses."""
import uuid

import caderno  # noqa: F401  (carregado pelos ambientes de teste)
from apoio_historicos import Historico, construtor, trocar_observacao
import conferencia_redacao as redacao
import dossies
import hipoteses
import livro_ativacao
import ocr_conferido
import origens
import outro_lado
import publicacao
import test_dossie_enunciados
import test_dossies
import test_ocr_conferido
import test_origens
import test_outro_lado
import test_publicacao
import test_quadros_evidencia

CONTA = {'id': 'conta-rita', 'nome': 'Rita Reporter'}
QUANDO = {'data': '2026-11-12', 'hora': '10:05', 'fuso': 'America/Sao_Paulo'}


def _preparar(classe):
    caso = classe('run')
    caso.setUp()
    return caso


def _historico(nome, c, colecao, identificador):
    def ler():
        try:
            colecao.detalhe(c.root, 'alpha', identificador)
            return 'ok'
        except ValueError as erro:
            texto = str(erro)
            if 'divergente' in texto:
                return 'divergente'
            if 'não encontrado' in texto:
                return 'ausente'
            raise
    return Historico(nome, c.root, 'alpha', colecao.pasta(c.root, 'alpha') / identificador, ler, trocar_observacao, c.doCleanups)


@construtor('origens')
def _origens(eventos):
    c = _preparar(test_origens.Base)
    # O gancho da criação (cadastrar_documentos.publicar) ativa a apuração do ambiente de teste, como o produto: as gravações vão ao livro (P66).
    if livro_ativacao.estado_do_caso(c.root, 'alpha')['estado'] != 'ativo':
        raise AssertionError('a apuração do ambiente de teste deveria nascer com o livro ativo (gancho da criação, P66)')
    r = c.registrar()
    if eventos == 2:
        origens.registrar(c.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': r['id'], 'anterior_sha256': r['sha256'],
                                   'tipo': 'download', 'url': 'https://tce.example/doc/2', 'baixado_em': QUANDO}, CONTA)
    return _historico('origens', c, origens.COLECAO, r['id'])


@construtor('ocr')
def _ocr(eventos):
    if eventos != 1:
        return None  # a conferência de OCR não admite correção
    c = _preparar(test_ocr_conferido.Base)
    return _historico('ocr', c, ocr_conferido.COLECAO, c.conferir()['id'])


@construtor('outro_lado')
def _outro_lado(eventos):
    c = _preparar(test_outro_lado.Base)
    r = c.registrar()
    if eventos == 2:
        outro_lado.registrar(c.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': r['id'], 'anterior_sha256': r['sha256'],
                                      'canal': 'telefone'}, test_outro_lado.CONTA)
    return _historico('outro_lado', c, outro_lado.COLECAO, r['id'])


@construtor('publicacoes')
def _publicacoes(eventos):
    c = _preparar(test_publicacao.Base)
    r = c.registrar()
    if eventos == 2:
        publicacao.corrigir(c.root, c.base(id=r['id'], anterior_sha256=r['sha256'], em=test_publicacao.QUANDO, o_que_mudou='Corrigido.'),
                            getattr(test_publicacao, 'CONTA', CONTA))
    return _historico('publicacoes', c, publicacao.COLECAO, r['id'])


@construtor('dossies')
def _dossies(eventos):
    if eventos != 1:
        return None  # a geração do dossiê é um evento só
    c = _preparar(test_dossies.Gerar)
    return _historico('dossies', c, dossies.COLECAO, c.gerar()['id'])


@construtor('redacao')
def _redacao(eventos):
    c = _preparar(test_dossie_enunciados.IdentificadorEstavelTest)
    r = c.classificar(c.record, 0, 'opiniao') if eventos == 2 else c.record
    return _historico('redacao', c, redacao.COLECAO, r['id'])


@construtor('hipoteses')
def _hipoteses(eventos):
    c = _preparar(test_quadros_evidencia.QuadrosEvidenciaTest)
    h = hipoteses.salvar(c.root, c.base(enunciado='Hipótese H'))
    if eventos == 2:
        hipoteses.salvar(c.root, c.base(id=h['id'], anterior_sha256=h['sha256'], situacao='descartada'), 'atualizar')
    return _historico('hipoteses', c, hipoteses.COLECAO, h['id'])
