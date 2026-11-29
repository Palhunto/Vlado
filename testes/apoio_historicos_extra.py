"""Construtores de ``Historico`` (ver ``apoio_historicos``) para os mecanismos de eventos encadeados que usam ``evidencias.Colecao``
(perguntas, linha do tempo, entidades, relações, sugestões, tabelas, tarjas) e para os três que têm formato próprio (LAI, diligências
e revisão humana). Tudo é montado só com as funções do produto; nenhum evento é escrito à mão.

Quantos eventos cada mecanismo admite pelo produto:
- perguntas, linha_do_tempo, entidades, relacoes, tabelas, tarjas, lai, diligencias, revisao_humana: 1 e 2;
- sugestoes: só 1. Uma decisão sobre sugestão nunca se edita (``_normalizar_decisao`` recusa a atualização: a decisão seguinte é
  um registro novo), então 2 eventos no mesmo registro é impossível pelo produto e o construtor devolve ``None``.
"""
from datetime import date
from pathlib import Path
import json
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from apoio_historicos import Historico, QUANDO, construtor, trocar_campo_livre, trocar_observacao, eventos_da, CONSTRUTORES  # noqa: E402,F401
from fixture_achados import Ambiente  # noqa: E402
import caderno  # noqa: E402
import diligencias  # noqa: E402
import dossie_tarjas  # noqa: E402
import entrevistas  # noqa: E402
import evidencias as ev  # noqa: E402
import hipoteses  # noqa: E402
import lai_registro  # noqa: E402
import linha_tempo  # noqa: E402
import mapa_relacoes  # noqa: E402
import revisao_humana  # noqa: E402
import sugestoes_quadros as sq  # noqa: E402
import tabelas_apuracao  # noqa: E402
import test_caderno  # noqa: E402
import test_tabelas_apuracao as tt  # noqa: E402  (COLUNAS sintéticas)
from registros_achados import carregar  # noqa: E402

CASO = 'alpha'
LINHAS = [{'celulas': {'contrato': {'valor': 'Contrato 1', 'fonte': 0}, 'assinatura': {'valor': '2021-03-12', 'fonte': 0},
                       'valor': {'valor': '12', 'fonte': 0}}}]
CONTA = {'id': 'conta-rita', 'nome': 'Rita Reporter'}


def _rid():
    return uuid.uuid4().hex


# ---- as coleções de evidencias.Colecao ---------------------------------------------------------------------------------------------------------------


class _Fontes:
    """O caso sintético completo (achados da IA r2) e as referências/vínculos de evidência que os quadros pedem."""

    def __init__(self):
        self.env, (_, _, _, segundo) = Ambiente.copia_completa()
        self.root = self.env.root
        self.registros = segundo['manifesto']['registros_sha256']

    def ia(self, eid='E001'):
        return {'tipo': 'ia', 'caso_id': CASO, 'rodada': 'R001', 'revisao': 'r2', 'registros_sha256': self.registros, 'evidencia_id': eid}

    def vinculo(self, suporte='sustentado', papel='suporte'):
        natureza = 'declaracao_documental' if suporte == 'sustentado' else 'pendencia'
        return {'referencia': self.ia(), 'papel': papel, 'suporte': suporte, 'natureza': natureza, 'justificativa': 'Vínculo sintético.'}

    @staticmethod
    def base(**campos):
        return {'caso': CASO, 'requisicao_id': _rid(), 'autor': 'Editora B', **campos}


def _atualizar(colecao, root, registro, **campos):
    """O segundo evento de uma coleção: ``atualizar`` só com a observação (campos ausentes mantêm o estado)."""
    return colecao.salvar(root, {'caso': CASO, 'requisicao_id': _rid(), 'autor': 'Editora B', 'id': registro['id'],
                                 'anterior_sha256': registro['sha256'], 'observacao': 'Segunda versão do registro.', **campos},
                          'atualizar')


def _historico_colecao(nome, fontes, colecao, registro, limpar=None):
    def ler():
        try:
            colecao.detalhe(fontes.root, CASO, registro['id'])
        except ValueError as exc:
            if 'divergente' in str(exc):
                return 'divergente'
            if 'não encontrado' in str(exc):
                return 'ausente'
            raise
        return 'ok'
    return Historico(nome, fontes.root, CASO, colecao.pasta(fontes.root, CASO) / registro['id'], ler, trocar_observacao, limpar or fontes.env.cleanup)


@construtor('perguntas')
def _perguntas(eventos):
    # entrevistas.COLECAO: a lacuna de uma hipótese vira pergunta (preparar); o segundo evento é a edição do rascunho (editar).
    f = _Fontes()
    hip = hipoteses.salvar(f.root, f.base(enunciado='O valor declarado foi pago.', evidencias=[
        {'referencia': f.ia(), 'papel': 'suporte', 'justificativa': 'Declara o valor.'}], lacunas=[{'descricao': 'Ordem bancária do pagamento.'}]))
    linha = next(r for r in entrevistas.lacunas(f.root, CASO)['lacunas'] if r['motivo'].get('lacuna') == 'Ordem bancária do pagamento.')
    registro = entrevistas.preparar(f.root, f.base(origem=linha['origem'], tipo='entrevista', destinatario='Secretaria de Obras',
                                                   responsavel='Repórter A', prazo='2026-12-01'))
    if eventos == 2:
        registro = entrevistas.editar(f.root, f.base(id=registro['id'], anterior_sha256=registro['sha256'], pergunta='Quando a ordem bancária foi emitida?'))
    assert hip and len(registro['historico']) == eventos
    return _historico_colecao('perguntas', f, entrevistas.COLECAO, registro)


@construtor('linha_do_tempo')
def _linha_do_tempo(eventos):
    f = _Fontes()
    registro = linha_tempo.salvar(f.root, f.base(descricao='Assinatura do contrato', evidencias=[f.vinculo()],
                                                 datas=[{'tipo': 'assinatura', 'valor': '2021-03-12', 'fonte': 0}]))
    if eventos == 2:
        registro = _atualizar(linha_tempo.COLECAO, f.root, registro)
    assert len(registro['historico']) == eventos
    return _historico_colecao('linha_do_tempo', f, linha_tempo.COLECAO, registro)


@construtor('entidades')
def _entidades(eventos):
    f = _Fontes()
    registro = mapa_relacoes.salvar_entidade(f.root, f.base(tipo='pessoa', nome='João da Silva', evidencias=[f.vinculo('nao_revisado')]))
    if eventos == 2:
        registro = _atualizar(mapa_relacoes.ENTIDADES, f.root, registro)
    assert len(registro['historico']) == eventos
    return _historico_colecao('entidades', f, mapa_relacoes.ENTIDADES, registro)


@construtor('relacoes')
def _relacoes(eventos):
    # Uma relação liga duas entidades (cada uma é um registro de 1 evento); o registro testado é a relação.
    f = _Fontes()
    joao = mapa_relacoes.salvar_entidade(f.root, f.base(tipo='pessoa', nome='João da Silva', evidencias=[f.vinculo('nao_revisado')]))
    empresa = mapa_relacoes.salvar_entidade(f.root, f.base(tipo='organizacao', nome='Fornecedora Sintética Ltda.'))
    registro = mapa_relacoes.salvar_relacao(f.root, f.base(origem=joao['id'], destino=empresa['id'], tipo='sócio de', evidencias=[f.vinculo()]))
    if eventos == 2:
        registro = _atualizar(mapa_relacoes.RELACOES, f.root, registro)
    assert len(registro['historico']) == eventos
    return _historico_colecao('relacoes', f, mapa_relacoes.RELACOES, registro)


CANDIDATOS = [{'chave': 'C1', 'tipo': 'pessoa', 'achado_id': 'A001', 'evidencias': ['E001'], 'campos': {'nome': 'Marta Reis'}}]


@construtor('sugestoes')
def _sugestoes(eventos):
    # sugestoes_quadros.DECISOES: descartar uma sugestão grava a decisão (1 evento). Decisão nunca se atualiza: 2 eventos é impossível.
    if eventos != 1:
        return None
    f = _Fontes()
    dados, manifesto = carregar(f.root, CASO, 'R001', 'r2')
    sq.gravar(f.env.run(), dados, CANDIDATOS, '1.3.0')
    rid = _rid()
    sid = sq.identidade(CASO, 'R001', manifesto['registros_sha256'], 'C1')
    sq.decidir(f.root, {'caso': CASO, 'id': sid, 'requisicao_id': rid, 'autor': 'Ana Lima'}, 'descartar')
    registro = {'id': 'K' + rid}
    assert len(sq.DECISOES.detalhe(f.root, CASO, registro['id'])['historico']) == 1
    return _historico_colecao('sugestoes', f, sq.DECISOES, registro)


@construtor('tabelas')
def _tabelas(eventos):
    f = _Fontes()
    registro = tabelas_apuracao.salvar(f.root, f.base(titulo='Contratos sintéticos', colunas=tt.COLUNAS[:3], linhas=LINHAS,
                                                      evidencias=[{'referencia': f.ia(), 'papel': 'suporte', 'suporte': 'sustentado',
                                                                   'natureza': 'declaracao_documental', 'justificativa': 'Trecho sintético.'}]))
    if eventos == 2:
        registro = _atualizar(tabelas_apuracao.COLECAO, f.root, registro)
    assert len(registro['historico']) == eventos
    return _historico_colecao('tabelas', f, tabelas_apuracao.COLECAO, registro)


@construtor('tarjas')
def _tarjas(eventos):
    # dossie_tarjas.registrar: ``marcar`` um termo cria a tarja (1 evento); ``reverter`` a desfaz (segundo evento, atualizar).
    f = _Fontes()
    texto_id = 'C' + 'a' * 32
    base = f.base(texto_id=texto_id, acao='marcar', termo='Mariana Souza')
    marcada = dossie_tarjas.registrar(f.root, base, {})
    if eventos == 2:
        dossie_tarjas.registrar(f.root, f.base(texto_id=texto_id, acao='reverter', chave=marcada['chave'], motivo='Nome público do órgão.'), {})
    registro = {'id': marcada['id']}
    assert len(dossie_tarjas.COLECAO.detalhe(f.root, CASO, registro['id'])['historico']) == eventos
    return _historico_colecao('tarjas', f, dossie_tarjas.COLECAO, registro)


# ---- os mecanismos com formato próprio --------------------------------------------------------------------------------------------------------------


def _ler_com(chamar, ausente=('não encontrad',), divergente=('divergente',)):
    def ler():
        try:
            chamar()
        except json.JSONDecodeError:
            return 'divergente'  # LAI, diligências e revisão humana deixam subir o erro cru do JSON quebrado: recusam, mas sem mensagem própria (achado, commit 6)
        except ValueError as exc:
            texto = str(exc)
            if any(t in texto for t in divergente):
                return 'divergente'
            if any(t in texto for t in ausente):
                return 'ausente'
            raise
        return 'ok'
    return ler


def _caderno():
    fx = test_caderno.CadernoTest('run')
    fx.setUp()
    return fx


@construtor('lai')
def _lai(eventos):
    # lai_registro.criar grava o evento 'protocolo'; o segundo evento é uma 'resposta' (concedida). Campo livre trocado: ``observacao`` do evento
    # (texto livre; ``_ler_cadeia`` só confere autor, não o conteúdo dela).
    fx = _caderno()
    root = fx.root
    diligencia = diligencias.salvar(root, {
        'caso': CASO, 'requisicao_id': _rid(), 'autor': 'Ana Lima', 'origem': None, 'acao': 'Pedir o contrato do transporte escolar',
        'responsavel': 'Ana Lima', 'prazo': None, 'tipo': 'pedido_lai', 'destinatario': 'Secretaria Nacional de Transporte Escolar'}, 'criar', CONTA)
    hoje = date(2026, 12, 23)
    pedido = lai_registro.criar(root, {
        'caso': CASO, 'requisicao_id': _rid(), 'autor': 'Ana Lima', 'diligencia_id': diligencia['id'], 'esfera': 'federal', 'poder': 'executivo',
        'orgao': 'Secretaria Nacional de Transporte Escolar', 'data': '2026-12-04', 'hora': '20:10', 'fuso': 'America/Sao_Paulo',
        'canal': 'falabr', 'numero': '00000.000123/2026-01', 'identidade_preservada': False}, CONTA, hoje)
    if eventos == 2:
        pedido = lai_registro.evento(root, {'caso': CASO, 'id': pedido['id'], 'requisicao_id': _rid(), 'anterior_sha256': pedido['sha256'],
                                            'autor': 'Ana Lima', 'tipo': 'resposta', 'dados': {'resposta': 'concedida', 'ciencia_em': '2026-12-20'}}, CONTA, hoje)
    pasta = root / f'casos/{CASO}/lai' / pedido['id']
    assert len(eventos_da(pasta)) == eventos, (eventos, [p.name for p in eventos_da(pasta)])
    ler = _ler_com(lambda: lai_registro.detalhe(root, CASO, pedido['id'], hoje))
    return Historico('lai', root, CASO, pasta, ler, trocar_campo_livre('observacao', 'observação reescrita por mão externa', onde=None), fx.doCleanups)


@construtor('diligencias')
def _diligencias(eventos):
    # diligencias.salvar cria (1) e atualiza (2). Campo livre trocado: ``observacao`` do evento (``detalhe`` não lê esse campo).
    fx = _caderno()
    root = fx.root
    nota = caderno.salvar(root, fx.request())
    item = diligencias.salvar(root, {'caso': CASO, 'requisicao_id': _rid(), 'autor': 'Editora A', 'origem': {'tipo': 'humana', **fx.choice(nota)},
                                     'acao': 'Solicitar ordem bancária', 'responsavel': 'Repórter B', 'prazo': '2026-12-10',
                                     'observacao': 'Pendência atribuída ao jornalista.'})
    if eventos == 2:
        item = diligencias.salvar(root, {'caso': CASO, 'diligencia_id': item['id'], 'anterior_sha256': item['sha256'], 'requisicao_id': _rid(),
                                         'autor': 'Repórter B', 'acao': item['diligencia']['acao'], 'responsavel': 'Repórter B', 'prazo': None,
                                         'estado': 'aguardando_resposta', 'observacao': 'Solicitação enviada fora do sistema.'}, 'atualizar')
    pasta = root / f'casos/{CASO}/diligencias' / item['id']
    assert len(eventos_da(pasta)) == eventos
    ler = _ler_com(lambda: diligencias.detalhe(root, CASO, item['id']))
    return Historico('diligencias', root, CASO, pasta, ler, trocar_campo_livre('observacao', 'observação reescrita por mão externa', onde=None), fx.doCleanups)


@construtor('revisao_humana')
def _revisao_humana(eventos):
    # revisao_humana.salvar: uma marcação por evento (1, e a segunda muda o estado). Os eventos ficam em
    # execucoes/<caso>/<rodada>/saidas/revisao_humana/<revisao>/eventos. Campo livre trocado: ``observacao`` (até 500, texto livre).
    # ``ler`` pela leitura pública ``detalhe``: sem nenhum evento na pasta a marcação é «pendente», que aqui se devolve como 'ausente'.
    env, _ = Ambiente.copia_completa(quantidade=4)
    root, run = env.root, env.run()
    pasta = run / 'saidas/revisao_humana/r2/eventos'

    def marcar(estado, nota):
        detalhe = revisao_humana.detalhe(root, CASO, 'R001', 'r2', 'g2', 'A001')
        item = detalhe['achado']
        return revisao_humana.salvar(root, CASO, 'R001', 'r2', achado_id='A001', achado_versao=item['versao'],
                                     registros_sha256=detalhe['registros_sha256'], estado=estado, observacao=nota,
                                     anterior=item['revisao_humana']['evento_id'])
    marcar('precisa_de_ajuste', 'Valor correto, mas refere-se ao total do contrato.')
    if eventos == 2:
        marcar('conferida_no_original', 'Conferido no original.')
    assert len(eventos_da(pasta)) == eventos

    def chamar():
        if not pasta.is_dir() or not eventos_da(pasta):
            raise ValueError('não encontrado')
        revisao_humana.detalhe(root, CASO, 'R001', 'r2', 'g2', 'A001')
    ler = _ler_com(chamar, divergente=('divergente', 'inválido'))
    return Historico('revisao_humana', root, CASO, pasta, ler, trocar_campo_livre('observacao', 'observação reescrita por mão externa', onde=None), env.cleanup)


# ---- verificação -------------------------------------------------------------------------------------------------------------------------------------

if __name__ == '__main__':
    for nome in ('perguntas', 'linha_do_tempo', 'entidades', 'relacoes', 'sugestoes', 'tabelas', 'tarjas', 'lai', 'diligencias', 'revisao_humana'):
        for quantos in (1, 2):
            h = CONSTRUTORES[nome](quantos)
            if h is None:
                print(f'{nome:15} eventos={quantos}: não admitido (None)')
                continue
            try:
                assert h.ler() == 'ok', f'ler() inicial = {h.ler()}'
                arquivo = eventos_da(h.pasta)[-1]
                assert len(eventos_da(h.pasta)) == quantos
                original = arquivo.read_bytes()
                novo = h.trocar(original)
                assert novo != original
                arquivo.write_bytes(novo)
                try:
                    depois = h.ler()
                finally:
                    arquivo.write_bytes(original)
                print(f'{nome:15} eventos={quantos}: inicial ok; após a troca: {depois}; restaurado: {h.ler()}')
            finally:
                h.limpar()
