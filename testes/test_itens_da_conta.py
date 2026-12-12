"""itens_da_conta: what the account itself created, one function per module, for its own data export (E4b-2b).

Each gives ``[{tipo, caso, criado_em, id}]``, only in the cases passed, only what that account created, never a
title, a text or a name, without what is in the trash. Synthetic data, through the real writers of each module.
"""
import json
from pathlib import Path
import re
import sys
import unittest
from unittest import mock
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import ler_json  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
import apuracao  # noqa: E402
import caderno  # noqa: E402
import codex_apuracao  # noqa: E402
import conferencia_redacao as redacao  # noqa: E402
import diligencias  # noqa: E402
import evidencias  # noqa: E402
import hipoteses  # noqa: E402
import lai_registro  # noqa: E402
import lixeira  # noqa: E402
import origens  # noqa: E402
import rascunhos  # noqa: E402
import revisao_humana as human  # noqa: E402
import rotas_contas  # noqa: E402
import rotas_documentos  # noqa: E402
import test_caderno as notebook_fixture  # module imports: their TestCases are not re-collected here
import test_conferencia_redacao as conferencia_fixture
import test_custo_redacoes as redacoes
import test_diligencias as diligencias_fixture
import test_lai_registro as lai_fixture
import test_origens as origens_fixture

CONTRATO = Path(__file__).resolve().parents[1] / '.maestro' / 'equipe' / 'CONTRATO_CONTAS.md'
CONTA = {'id': '0123456789abcdef', 'nome': 'Marina Sintética'}
OUTRA = {'id': 'fedcba9876543210', 'nome': 'Outra Pessoa Sintética'}
CHAVES = {'tipo', 'caso', 'criado_em', 'id'}


class Comum:
    def conferir_forma(self, itens, tipo):
        for item in itens:
            self.assertEqual(set(item), CHAVES)
            self.assertEqual((item['tipo'], item['caso']), (tipo, 'alpha'))
            self.assertIsInstance(item['criado_em'], str)
        self.assertNotIn(CONTA['nome'], str(itens))
        self.assertNotIn(OUTRA['nome'], str(itens))

    def conferir_entradas(self, funcao):
        for conta, casos in ((None, ['alpha']), ('convite-123', ['alpha']), (CONTA['id'], 'alpha'),
                             (CONTA['id'], ['../alpha'])):
            with self.subTest(conta=conta, casos=casos), self.assertRaises(ValueError):
                funcao(self.root, conta, casos)
        self.assertEqual(funcao(self.root, CONTA['id'], ['inexistente']), [])  # a case that does not exist
        self.assertEqual(funcao(self.root, CONTA['id'], []), [])


class NotasTest(Comum, unittest.TestCase):
    def setUp(self):
        self.fx, _ = Ambiente.copia_completa(); self.addCleanup(self.fx.cleanup)
        self.root = self.fx.root

    def nota(self, conta, **data):
        return apuracao.executar(self.root, 'apuracao-nota-salvar', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex,
                                                                     'titulo': 'Nota sintética', 'texto': 'Texto', **data},
                                 conta)['nota']

    def test_so_as_notas_que_a_conta_criou(self):
        minha = self.nota(CONTA)
        editada = self.nota(OUTRA, nota_id=minha['id'], revisao_nota=minha['revisao'], texto='Editada por outra')
        alheia = self.nota(OUTRA)
        self.nota(None)  # local, without an account
        itens = apuracao.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        # edited by someone else, still created by this account
        self.assertEqual(itens, [{'tipo': 'nota', 'caso': 'alpha', 'criado_em': minha['criado_em_utc'], 'id': minha['id']}])
        self.conferir_forma(itens, 'nota')
        self.assertEqual([i['id'] for i in apuracao.itens_da_conta(self.root, OUTRA['id'], ['alpha'])], [alheia['id']])
        self.assertEqual(apuracao.itens_da_conta(self.root, CONTA['id'], []), [])  # only the cases passed
        apuracao.executar(self.root, 'apuracao-nota-excluir', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex,
                                                               'nota_id': minha['id'], 'revisao_nota': editada['revisao']},
                          CONTA)
        self.assertEqual(apuracao.itens_da_conta(self.root, CONTA['id'], ['alpha']), [])  # deleted: out

    def test_apuracao_na_lixeira_fica_de_fora(self):
        self.nota(CONTA)
        lixeira.adicionar(self.root, 'caso', 'alpha', 'Alpha')
        self.assertEqual(apuracao.itens_da_conta(self.root, CONTA['id'], ['alpha']), [])

    def test_nota_antiga_sem_data_da_valueerror(self):
        self.nota(CONTA)
        ultima = sorted((self.root / 'casos/alpha/apuracao/revisoes').glob('*.json'))[-1]
        estado = ler_json(ultima)
        del estado['notas'][0]['criado_em_utc']  # an old note, without the field
        ultima.write_text(json.dumps(estado), encoding='utf-8')
        with self.assertRaises(ValueError):
            apuracao.itens_da_conta(self.root, CONTA['id'], ['alpha'])

    def test_entradas_invalidas(self):
        self.conferir_entradas(apuracao.itens_da_conta)


class CadernoTest(Comum, unittest.TestCase):
    def setUp(self):
        self.fx = notebook_fixture.CadernoTest(); self.fx.setUp(); self.addCleanup(self.fx.doCleanups)
        self.root = self.fx.root

    def test_so_os_registros_da_conta(self):
        meu = caderno.salvar(self.root, self.fx.request(), CONTA)['registro']
        caderno.salvar(self.root, self.fx.request(titulo='De outra pessoa'), OUTRA)
        caderno.salvar(self.root, self.fx.request(titulo='Declarado no modo local'))
        itens = caderno.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        self.assertEqual(itens, [{'tipo': 'registro_caderno', 'caso': 'alpha', 'criado_em': meu['criado_em_utc'],
                                  'id': meu['id']}])
        self.conferir_forma(itens, 'registro_caderno')
        self.assertNotIn('HIPOTESE_JORNALISTA_X', str(itens))
        lixeira.adicionar(self.root, 'caso', 'alpha', 'Alpha')
        self.assertEqual(caderno.itens_da_conta(self.root, CONTA['id'], ['alpha']), [])

    def test_registro_ilegivel_levanta(self):
        meu = caderno.salvar(self.root, self.fx.request(), CONTA)['registro']
        (self.root / f'casos/alpha/caderno/registros/{meu["id"]}.json').write_bytes(b'{ilegivel')
        with self.assertRaises(ValueError):
            caderno.itens_da_conta(self.root, CONTA['id'], ['alpha'])

    def test_registro_antigo_sem_data_da_valueerror(self):
        meu = caderno.salvar(self.root, self.fx.request(), CONTA)['registro']
        caminho = self.root / f'casos/alpha/caderno/registros/{meu["id"]}.json'
        entrada = ler_json(caminho)
        del entrada['criado_em_utc']
        caminho.write_text(json.dumps(entrada), encoding='utf-8')
        with self.assertRaises(ValueError):
            caderno.itens_da_conta(self.root, CONTA['id'], ['alpha'])

    def test_entradas_invalidas(self):
        self.conferir_entradas(caderno.itens_da_conta)


class RevisaoHumanaTest(Comum, unittest.TestCase):
    def setUp(self):
        self.fx, _ = Ambiente.copia_completa(quantidade=4); self.addCleanup(self.fx.cleanup)
        self.root = self.fx.root

    def marcar(self, conta, estado, identifier='A001'):
        detail = human.detalhe(self.root, 'alpha', 'R001', 'r2', 'g2', identifier)
        item = detail['achado']
        return human.salvar(self.root, 'alpha', 'R001', 'r2', achado_id=identifier, achado_versao=item['versao'],
                            registros_sha256=detail['registros_sha256'], estado=estado,
                            observacao='Observação sintética.', anterior=item['revisao_humana']['evento_id'],
                            conta=conta)['revisao_humana']

    def test_so_as_marcas_da_conta_fora_da_lixeira(self):
        minha = self.marcar(CONTA, 'precisa_de_ajuste')
        self.marcar(OUTRA, 'sem_suporte_suficiente')
        itens = human.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        self.assertEqual([i['id'] for i in itens], [minha['evento_id']])
        self.conferir_forma(itens, 'revisao')
        self.assertNotIn('Observação sintética', str(itens))
        self.assertEqual(len(human.itens_da_conta(self.root, OUTRA['id'], ['alpha'])), 1)
        lixeira.adicionar(self.root, 'rodada', 'alpha', 'R001', rodada='R001')
        self.assertEqual(human.itens_da_conta(self.root, CONTA['id'], ['alpha']), [])

    def test_rodada_de_uma_conversa_na_lixeira_fica_de_fora(self):
        self.marcar(CONTA, 'precisa_de_ajuste')
        lixeira.adicionar(self.root, 'conversa', 'alpha', 'Conversa', conversa=uuid.uuid4().hex, rodadas=['R001'])
        self.assertEqual(human.itens_da_conta(self.root, CONTA['id'], ['alpha']), [])

    def test_evento_antigo_sem_data_da_valueerror(self):
        self.marcar(CONTA, 'precisa_de_ajuste')
        [caminho] = (self.root / 'execucoes/alpha/R001/saidas/revisao_humana').glob('*/eventos/*.json')
        evento = ler_json(caminho)
        del evento['em_utc']
        caminho.write_text(json.dumps(evento), encoding='utf-8')
        with self.assertRaises(ValueError):
            human.itens_da_conta(self.root, CONTA['id'], ['alpha'])

    def test_entradas_invalidas(self):
        self.conferir_entradas(human.itens_da_conta)


class ConferenciaRedacaoTest(conferencia_fixture.Fontes, Comum, unittest.TestCase):
    def setUp(self):
        env, (_, _, _, second) = Ambiente.copia_completa(); self.addCleanup(env.cleanup)
        self.preparar(env, second)

    def test_registro_criado_e_revisoes_da_conta(self):
        meu = redacao.criar(self.root, self.base(titulo='Texto sintético', texto='A fonte declara valor 12. A obra parou.'),
                            CONTA)
        revisto = self.revisar(meu, 0, decisao='sem_suporte_suficiente', conta=OUTRA)
        revisto = self.revisar(revisto, 1, decisao='sem_suporte_suficiente', conta=CONTA)
        alheio = redacao.criar(self.root, self.base(titulo='De outra', texto='A fonte declara valor 14.'), OUTRA)
        self.revisar(alheio, 0, decisao='sem_suporte_suficiente', conta=CONTA)
        self.criar('Sem conta: o valor foi pago.')
        itens = redacao.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        self.conferir_forma([i for i in itens if i['tipo'] == 'conferencia'], 'conferencia')
        self.conferir_forma([i for i in itens if i['tipo'] == 'revisao_afirmacao'], 'revisao_afirmacao')
        self.assertEqual(sorted((i['tipo'], i['id']) for i in itens),
                         sorted([('conferencia', meu['id']), ('revisao_afirmacao', f"{meu['id']}:3"),
                                 ('revisao_afirmacao', f"{alheio['id']}:2")]))
        self.assertNotIn('valor 12', str(itens))
        self.assertEqual(sorted((i['tipo'], i['id']) for i in redacao.itens_da_conta(self.root, OUTRA['id'], ['alpha'])),
                         sorted([('conferencia', alheio['id']), ('revisao_afirmacao', f"{meu['id']}:2")]))

    def test_registro_divergente_levanta(self):
        with mock.patch.object(redacao, 'listar', return_value=[{'id': 'C' + 'a' * 32, 'divergente': True,
                                                                          'historico': [], 'estado': None}]):
            with self.assertRaises(ValueError):
                redacao.itens_da_conta(self.root, CONTA['id'], ['alpha'])

    def test_registro_de_forma_antiga_da_valueerror(self):
        sem_data = {'id': 'C' + 'a' * 32, 'historico': [{'conta_id': CONTA['id'], 'sequencia': 1,
                                                          'origem_autoria': caderno.AUTORIA_CONTA}]}
        sem_sequencia = {'id': 'C' + 'a' * 32, 'historico': [{'conta_id': CONTA['id'],
                                                               'origem_autoria': caderno.AUTORIA_CONTA}]}
        for forma in ([sem_data], [sem_sequencia], [None]):
            with self.subTest(forma=forma), mock.patch.object(redacao, 'listar', return_value=forma):
                with self.assertRaises(ValueError):
                    redacao.itens_da_conta(self.root, CONTA['id'], ['alpha'])

    def test_entradas_invalidas(self):
        self.conferir_entradas(redacao.itens_da_conta)


class DiligenciasTest(Comum, unittest.TestCase):
    def setUp(self):
        self.fx = diligencias_fixture.DiligenciasTest(); self.fx.setUp(); self.addCleanup(self.fx.doCleanups)
        self.root = self.fx.root

    def test_criadas_e_respostas_da_conta_nunca_o_responsavel(self):
        minha = diligencias.salvar(self.root, self.fx.create(responsavel=OUTRA['nome']), 'criar', CONTA)
        alheia = diligencias.salvar(self.root, self.fx.create(acao='De outra pessoa', responsavel=CONTA['nome']),
                                    'criar', OUTRA)
        corpo, _ = self.fx.response(alheia)
        respondida = diligencias.salvar(self.root, corpo, 'responder', CONTA)
        diligencias.salvar(self.root, self.fx.update(minha), 'atualizar', OUTRA)  # an update is not an item
        diligencias.salvar(self.root, self.fx.create(acao='Sem conta'))
        itens = diligencias.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        self.assertEqual(sorted((i['tipo'], i['id']) for i in itens),
                         sorted([('diligencia', minha['id']), ('resposta_diligencia', f"{alheia['id']}:2")]))
        self.conferir_forma([i for i in itens if i['tipo'] == 'diligencia'], 'diligencia')
        self.conferir_forma([i for i in itens if i['tipo'] == 'resposta_diligencia'], 'resposta_diligencia')
        self.assertEqual(respondida['historico'][1]['em_utc'],
                         next(i['criado_em'] for i in itens if i['tipo'] == 'resposta_diligencia'))
        self.assertNotIn('RESPOSTA_DILIGENCIA', str(itens))
        self.assertEqual([(i['tipo'], i['id']) for i in diligencias.itens_da_conta(self.root, OUTRA['id'], ['alpha'])],
                         [('diligencia', alheia['id'])])
        lixeira.adicionar(self.root, 'caso', 'alpha', 'Alpha')
        self.assertEqual(diligencias.itens_da_conta(self.root, CONTA['id'], ['alpha']), [])

    def test_diligencia_de_forma_antiga_da_valueerror(self):
        sem_data = {'resultados': [{'id': 'G' + 'a' * 32, 'historico': [{'conta_id': CONTA['id'], 'sequencia': 1,
                                                                          'origem_autoria': caderno.AUTORIA_CONTA}]}]}
        for forma in (sem_data, {'resultados': [None]}):
            with self.subTest(forma=forma), mock.patch.object(diligencias, 'listar', return_value=forma):
                with self.assertRaises(ValueError):
                    diligencias.itens_da_conta(self.root, CONTA['id'], ['alpha'])

    def test_entradas_invalidas(self):
        self.conferir_entradas(diligencias.itens_da_conta)


class QuadrosTest(Comum, unittest.TestCase):
    def setUp(self):
        self.fx, _ = Ambiente.copia_completa(); self.addCleanup(self.fx.cleanup)
        self.root = self.fx.root

    def base(self, **fields):
        return {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Nome do cliente', **fields}

    def test_registros_que_a_conta_criou_nos_quadros(self):
        minha = hipoteses.salvar(self.root, self.base(enunciado='Hipótese sintética H'), conta=CONTA)
        alheia = hipoteses.salvar(self.root, self.base(enunciado='Hipótese de outra pessoa'), conta=OUTRA)
        hipoteses.salvar(self.root, self.base(id=alheia['id'], anterior_sha256=alheia['sha256'],
                                              enunciado='Editada pela conta'), 'atualizar', CONTA)  # still not hers
        hipoteses.salvar(self.root, self.base(enunciado='Sem conta'))
        itens = evidencias.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        self.assertEqual(itens, [{'tipo': 'hipoteses', 'caso': 'alpha', 'criado_em': minha['historico'][0]['em_utc'],
                                  'id': minha['id']}])
        self.conferir_forma(itens, 'hipoteses')
        self.assertNotIn('Hipótese', str(itens))
        self.assertEqual([i['id'] for i in evidencias.itens_da_conta(self.root, OUTRA['id'], ['alpha'])], [alheia['id']])
        lixeira.adicionar(self.root, 'caso', 'alpha', 'Alpha')
        self.assertEqual(evidencias.itens_da_conta(self.root, CONTA['id'], ['alpha']), [])

    def test_todos_os_quadros_sem_a_conferencia_da_redacao(self):
        import importlib
        nomes = {v.nome for n in evidencias.QUADROS for v in vars(importlib.import_module(n)).values()
                 if isinstance(v, evidencias.Colecao)}
        self.assertEqual(nomes, {'perguntas', 'hipoteses', 'linha_do_tempo', 'entidades', 'relacoes', 'tabelas'})

    def test_registro_divergente_levanta(self):
        with mock.patch.object(hipoteses.COLECAO, 'listar', return_value=[{'id': 'H' + 'a' * 32, 'divergente': True,
                                                                           'historico': [], 'estado': None}]):
            with self.assertRaises(ValueError):
                evidencias.itens_da_conta(self.root, CONTA['id'], ['alpha'])

    def test_registro_de_forma_antiga_da_valueerror(self):
        sem_data = {'id': 'H' + 'a' * 32, 'historico': [{'conta_id': CONTA['id'],
                                                          'origem_autoria': caderno.AUTORIA_CONTA}]}
        for registro in ({'id': 'H' + 'a' * 32, 'historico': []}, sem_data, None):
            with self.subTest(registro=registro), \
                    mock.patch.object(hipoteses.COLECAO, 'listar', return_value=[registro]):
                with self.assertRaises(ValueError):
                    evidencias.itens_da_conta(self.root, CONTA['id'], ['alpha'])

    def test_entradas_invalidas(self):
        self.conferir_entradas(evidencias.itens_da_conta)


class ConversaIlegivelTest(unittest.TestCase):
    """The account's export never falls for a damaged conversation (the Prumo's finding, decided by the Maestro 04/12):
    with ``ilegiveis``, the ones marked in the cases passed are listed by id, the old ones with no mark only counted, the
    rest leaves, and the index is never written. Without it, as always: ValueError. Synthetic files, no provider."""

    def setUp(self):
        import tempfile
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for caso in ('alpha', 'beta'):
            (self.root / 'casos' / caso).mkdir(parents=True)
        self.boa = self.conversa('alpha', marca=True)
        self.ruim = self.conversa('alpha', marca=True, zerada=True)
        self.antiga = self.conversa('alpha', marca=False)
        self.antiga_ruim = self.conversa('alpha', marca=False, zerada=True)
        self.de_outra = self.conversa('beta', marca=True, zerada=True)
        self.indice = self.root / 'conversas' / codex_apuracao.INDICE_POR_CASO

    def conversa(self, caso, *, marca, zerada=False):
        from comum import escrever_json
        identificador = uuid.uuid4().hex
        arquivo = self.root / 'conversas' / identificador / 'conversa.json'
        escrever_json(arquivo, {'id': identificador, 'caso': caso, 'criada_por': CONTA['id'],
                                'criada_em_utc': '2026-12-01T10:00:00+00:00'})
        if zerada:  # what the 03/12 power loss left, with no closing copy
            arquivo.write_bytes(b'\x00' * arquivo.stat().st_size)
        if marca:
            codex_apuracao.indexar_conversa(self.root, caso, identificador)
        return identificador

    def marcas(self):
        return sorted(str(p.relative_to(self.indice)) for p in self.indice.rglob('*'))

    def test_sem_o_indice_completo_a_danificada_fica_a_parte_e_o_resto_sai(self):
        with self.assertRaises(ValueError):  # as always, without asking for the damaged ones apart
            codex_apuracao.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        antes = self.marcas()  # (that call may have marked old ones before reaching the damaged one: as always)
        self.assertNotIn('.completo', antes)
        ilegiveis = {}
        itens = codex_apuracao.itens_da_conta(self.root, CONTA['id'], ['alpha'], ilegiveis=ilegiveis)
        self.assertEqual(sorted(item['id'] for item in itens), sorted([self.boa, self.antiga]))
        self.assertEqual(ilegiveis, {'conversas': [{'caso': 'alpha', 'id': self.ruim}], 'sem_apuracao': 1})
        self.assertEqual(self.marcas(), antes)  # only reads: no mark for the old one, and no .completo
        self.assertNotIn(self.de_outra, str(ilegiveis))  # of another case, by its mark
        ilegiveis = {}
        self.assertIsNone(codex_apuracao.conversas_sem_criador(self.root, ['alpha'], ilegiveis=ilegiveis))
        self.assertEqual(ilegiveis, {'conversas': [{'caso': 'alpha', 'id': self.ruim}], 'sem_apuracao': 1})
        ilegiveis = {}  # only the cases passed: beta's damaged one is listed only when beta is
        codex_apuracao.itens_da_conta(self.root, CONTA['id'], ['alpha', 'beta'], ilegiveis=ilegiveis)
        self.assertEqual(sorted(c['id'] for c in ilegiveis['conversas']), sorted([self.ruim, self.de_outra]))

    def test_com_o_indice_completo_so_as_marcadas_e_nada_se_varre(self):
        (self.indice / '.completo').touch()
        ilegiveis = {}
        itens = codex_apuracao.itens_da_conta(self.root, CONTA['id'], ['alpha'], ilegiveis=ilegiveis)
        self.assertEqual([item['id'] for item in itens], [self.boa])  # the old one has no mark: not read
        self.assertEqual(ilegiveis, {'conversas': [{'caso': 'alpha', 'id': self.ruim}], 'sem_apuracao': 0})
        with self.assertRaisesRegex(ValueError, 'Conversa ilegível ou fora do índice'):
            codex_apuracao.itens_da_conta(self.root, CONTA['id'], ['alpha'])

    def test_a_danificada_na_lixeira_nao_aparece(self):
        lixeira.adicionar(self.root, 'conversa', 'alpha', 'Conversa', conversa=self.ruim)
        lixeira.adicionar(self.root, 'conversa', 'alpha', 'Conversa', conversa=self.antiga_ruim)
        ilegiveis = {}
        itens = codex_apuracao.itens_da_conta(self.root, CONTA['id'], ['alpha'], ilegiveis=ilegiveis)
        self.assertEqual(sorted(item['id'] for item in itens), sorted([self.boa, self.antiga]))
        self.assertEqual(ilegiveis, {'conversas': [], 'sem_apuracao': 0})


class ColecoesDoDossieTest(Comum, unittest.TestCase):
    """The records of the verification dossier (Onda 4) live in one collection of events per module, and those
    modules have no ``itens_da_conta``: the junction of the export asks the collection, each module a part of its own
    (``rotas_contas._leitor_de_itens``). The item's type is the collection's name."""
    TIPOS = {'dossies': 'dossies', 'dossie_tarjas': 'tarjas', 'ocr_conferido': 'conferencias_ocr', 'origens': 'origens',
             'outro_lado': 'contatos_outro_lado', 'publicacao': 'publicacoes'}

    def setUp(self):
        self.fx = origens_fixture.Base(); self.fx.setUp(); self.addCleanup(self.fx.doCleanups)
        self.root = self.fx.root

    def test_cada_modulo_do_dossie_responde_pela_propria_colecao(self):
        import importlib
        for nome, tipo in self.TIPOS.items():
            with self.subTest(modulo=nome):
                colecao = importlib.import_module(nome).COLECAO
                self.assertIn(nome, rotas_contas.MODULOS_DE_ITENS)
                self.assertFalse(hasattr(importlib.import_module(nome), 'itens_da_conta'))  # else that one answers
                self.assertEqual(rotas_contas._leitor_de_itens(nome), colecao.itens_da_conta)
                self.assertEqual(colecao.nome, tipo)
                self.assertEqual(rotas_contas._leitor_de_itens(nome)(self.root, CONTA['id'], ['alpha']), [])
                self.conferir_entradas(rotas_contas._leitor_de_itens(nome))

    def test_a_origem_e_de_quem_a_registrou_e_nao_de_quem_a_corrigiu(self):
        ler = rotas_contas._leitor_de_itens('origens')
        minha = origens.registrar(self.root, self.fx.corpo(), CONTA)
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': minha['id'],
                                      'anterior_sha256': minha['sha256'], 'tipo': 'download',
                                      'url': 'https://tce.example/doc/2', 'baixado_em': origens_fixture.QUANDO}, OUTRA)
        itens = ler(self.root, CONTA['id'], ['alpha'])
        self.assertEqual(itens, [{'tipo': 'origens', 'caso': 'alpha', 'criado_em': minha['historico'][0]['em_utc'],
                                  'id': minha['id']}])
        self.conferir_forma(itens, 'origens')
        self.assertNotIn('tce.example', str(itens))  # never the address the document came from
        self.assertEqual(ler(self.root, OUTRA['id'], ['alpha']), [])  # she corrected it: she did not create it
        lixeira.adicionar(self.root, 'caso', 'alpha', 'Alpha')
        self.assertEqual(ler(self.root, CONTA['id'], ['alpha']), [])

    def test_registro_que_nao_se_le_levanta(self):
        for nome in self.TIPOS:
            colecao = __import__(nome).COLECAO
            ilegivel = [{'id': colecao.prefixo + 'a' * 32, 'divergente': True, 'historico': [], 'estado': None}]
            with self.subTest(modulo=nome), mock.patch.object(colecao, 'listar', return_value=ilegivel):
                with self.assertRaises(ValueError):
                    rotas_contas._leitor_de_itens(nome)(self.root, CONTA['id'], ['alpha'])


class LaiTest(Comum, unittest.TestCase):
    def setUp(self):
        self.fx = lai_fixture.Base(); self.fx.setUp(); self.addCleanup(self.fx.doCleanups)
        self.root = self.fx.root

    @staticmethod
    def quando(pedido, sequencia):
        return next(e['registrado_em_utc'] for e in pedido['linha_do_tempo'] if e['sequencia'] == sequencia)

    def test_o_pedido_que_a_conta_criou_e_cada_registro_que_ela_fez(self):
        meu = self.fx.criar(conta=CONTA)
        meu = self.fx.evento(meu, 'prorrogacao', {'comunicada_em': '2026-12-20', 'justificativa': True}, conta=OUTRA)
        alheio = self.fx.criar(conta=OUTRA)
        alheio = self.fx.evento(alheio, 'resposta', {'resposta': 'concedida', 'ciencia_em': '2026-12-20'}, conta=CONTA)
        self.fx.criar(conta=None)  # the local mode: a declared name, no account
        itens = lai_registro.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        # her request, though another person registered on it; and her record on another person's request
        esperados = [{'tipo': 'pedido_lai', 'caso': 'alpha', 'criado_em': self.quando(meu, 1), 'id': meu['id']},
                     {'tipo': 'evento_lai', 'caso': 'alpha', 'criado_em': self.quando(alheio, 2), 'id': f"{alheio['id']}:2"}]
        self.assertEqual(sorted(itens, key=lambda i: i['id']), sorted(esperados, key=lambda i: i['id']))
        for tipo in ('pedido_lai', 'evento_lai'):
            self.conferir_forma([i for i in itens if i['tipo'] == tipo], tipo)
        for segredo in ('Secretaria', '00000.000123', 'concedida', 'Ana Lima'):  # never the body, the number or a name
            self.assertNotIn(segredo, str(itens))
        dela = lai_registro.itens_da_conta(self.root, OUTRA['id'], ['alpha'])
        self.assertEqual(sorted((i['tipo'], i['id']) for i in dela),
                         sorted([('pedido_lai', alheio['id']), ('evento_lai', f"{meu['id']}:2")]))
        self.assertEqual(lai_registro.itens_da_conta(self.root, CONTA['id'], []), [])  # only the cases passed
        lixeira.adicionar(self.root, 'caso', 'alpha', 'Alpha')
        self.assertEqual(lai_registro.itens_da_conta(self.root, CONTA['id'], ['alpha']), [])

    def test_pedido_que_nao_se_le_levanta_e_nao_e_pulado(self):
        # The screen's list shows such a request as unreadable and goes on; the export does not know whose records it
        # holds, so it says so instead of leaving it out in silence.
        meu = self.fx.criar(conta=CONTA)
        pasta = self.root / f"casos/alpha/lai/{meu['id']}"
        protocolo, = pasta.glob('*.json')
        original = protocolo.read_bytes()
        for estrago in (b'{ilegivel', json.dumps({**json.loads(original), 'sequencia': 2}).encode('utf-8')):
            with self.subTest(estrago=estrago[:12]):
                protocolo.write_bytes(estrago)
                with self.assertRaises(ValueError):
                    lai_registro.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        protocolo.write_bytes(original)
        self.assertEqual(len(lai_registro.itens_da_conta(self.root, CONTA['id'], ['alpha'])), 1)
        (self.root / 'casos/alpha/lai' / ('L' + 'b' * 32)).mkdir()  # a request's folder with no record in it
        with self.assertRaises(ValueError):
            lai_registro.itens_da_conta(self.root, CONTA['id'], ['alpha'])

    def test_registro_sem_data_da_valueerror(self):
        meu = self.fx.criar(conta=CONTA)
        protocolo, = (self.root / f"casos/alpha/lai/{meu['id']}").glob('*.json')
        evento = ler_json(protocolo)
        del evento['em_utc']
        protocolo.write_text(json.dumps(evento), encoding='utf-8')
        with self.assertRaises(ValueError):
            lai_registro.itens_da_conta(self.root, CONTA['id'], ['alpha'])

    def test_entradas_invalidas(self):
        self.conferir_entradas(lai_registro.itens_da_conta)


class AvisoDeSigiloTest(Comum, unittest.TestCase):
    def setUp(self):
        self.fx, _ = Ambiente.copia_completa(); self.addCleanup(self.fx.cleanup)
        self.root = self.fx.root
        self.arquivo = self.root / 'casos/.aviso_sigilo/alpha.json'

    def test_a_confirmacao_da_conta_e_o_que_a_exclusao_dela_apaga(self):
        for conta in (CONTA, OUTRA, None):  # None: the operator of the local mode
            rotas_documentos._gravar_confirmacao(self.root, 'alpha', conta)
        quando = rotas_documentos.estado_do_aviso(self.root, 'alpha', CONTA)['confirmado_em_utc']
        itens = rotas_documentos.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        self.assertEqual(itens, [{'tipo': 'aviso_sigilo', 'caso': 'alpha', 'criado_em': quando,
                                  'id': f'versao-{rotas_documentos.VERSAO_AVISO}'}])
        self.conferir_forma(itens, 'aviso_sigilo')
        self.assertNotIn(OUTRA['id'], str(itens))
        self.assertEqual(rotas_documentos.itens_da_conta(self.root, CONTA['id'], []), [])  # only the cases passed
        # What the store keeps about the person here, the person takes: it is what leaving erases.
        self.assertEqual(rotas_documentos.apagar_confirmacoes_da_conta(self.root, CONTA['id']), 1)
        self.assertEqual(rotas_documentos.itens_da_conta(self.root, CONTA['id'], ['alpha']), [])
        self.assertEqual(len(rotas_documentos.itens_da_conta(self.root, OUTRA['id'], ['alpha'])), 1)
        lixeira.adicionar(self.root, 'caso', 'alpha', 'Alpha')
        self.assertEqual(rotas_documentos.itens_da_conta(self.root, OUTRA['id'], ['alpha']), [])

    def test_registro_que_nao_se_le_levanta_e_nao_vale_por_nao_confirmou(self):
        rotas_documentos._gravar_confirmacao(self.root, 'alpha', CONTA)
        bom = ler_json(self.arquivo)
        estragos = (b'{ilegivel', json.dumps([1]).encode(), json.dumps({**bom, 'contas': []}).encode(),
                    json.dumps({**bom, 'contas': {CONTA['id']: 'sim'}}).encode(),
                    json.dumps({**bom, 'contas': {CONTA['id']: {'versao': '1', 'confirmado_em_utc': 'x'}}}).encode(),
                    json.dumps({**bom, 'contas': {CONTA['id']: {'versao': 1}}}).encode())  # an entry with no date
        for estrago in estragos:
            with self.subTest(estrago=estrago[:40]):
                self.arquivo.write_bytes(estrago)
                with self.assertRaises(ValueError):
                    rotas_documentos.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        # The screen of the upload reads the same broken file as "not confirmed yet" and asks again; the export
        # cannot: it would say the person confirmed nothing.
        self.arquivo.write_bytes(estragos[0])
        self.assertFalse(rotas_documentos.estado_do_aviso(self.root, 'alpha', CONTA)['confirmado'])

    def test_entradas_invalidas(self):
        self.conferir_entradas(rotas_documentos.itens_da_conta)


class RascunhosTest(Comum, unittest.TestCase):
    def setUp(self):
        self.fx, _ = Ambiente.copia_completa(); self.addCleanup(self.fx.cleanup)
        self.root = self.fx.root

    def test_os_rascunhos_abertos_da_conta_sem_o_conteudo(self):
        aberto = rascunhos.salvar(self.root, 'alpha', CONTA, 'caderno/N0001', 0, {'texto': 'TEXTO-DO-RASCUNHO'})
        aberto = rascunhos.salvar(self.root, 'alpha', CONTA, 'caderno/N0001', aberto['versao'], {'texto': 'TEXTO-DO-RASCUNHO 2'})
        descartado = rascunhos.salvar(self.root, 'alpha', CONTA, 'pergunta', 0, {'texto': 'Pergunta que ela desistiu de fazer'})
        rascunhos.descartar(self.root, 'alpha', CONTA, 'pergunta', descartado['versao'])
        rascunhos.salvar(self.root, 'alpha', OUTRA, 'pergunta', 0, {'texto': 'De outra pessoa'})
        rascunhos.salvar(self.root, 'alpha', None, 'pergunta', 0, {'texto': 'Do modo local, sem conta'})
        itens = rascunhos.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        # one item a screen, with the date of the stored version; the discarded one left only its mark: not an item
        self.assertEqual(itens, [{'tipo': 'rascunho', 'caso': 'alpha', 'criado_em': aberto['atualizado_em_utc'],
                                  'id': 'caderno/N0001'}])
        self.conferir_forma(itens, 'rascunho')
        self.assertNotIn('TEXTO-DO-RASCUNHO', str(itens))
        self.assertEqual([i['id'] for i in rascunhos.itens_da_conta(self.root, OUTRA['id'], ['alpha'])], ['pergunta'])
        self.assertEqual(rascunhos.itens_da_conta(self.root, CONTA['id'], []), [])  # only the cases passed
        lixeira.adicionar(self.root, 'caso', 'alpha', 'Alpha')
        self.assertEqual(rascunhos.itens_da_conta(self.root, CONTA['id'], ['alpha']), [])

    def test_rascunho_que_nao_se_le_levanta_e_nao_e_pulado(self):
        rascunhos.salvar(self.root, 'alpha', CONTA, 'pergunta', 0, {'texto': 'Texto sintético'})
        arquivo, = (self.root / 'casos/alpha/rascunhos' / CONTA['id']).glob('*.json')
        bom = ler_json(arquivo)
        estragos = (b'{ilegivel', json.dumps({**bom, 'formato': 99}).encode(), json.dumps({**bom, 'tela': 'revisao/A1'}).encode(),
                    json.dumps({**bom, 'conta': OUTRA['id']}).encode(), json.dumps({**bom, 'caso': 'gama'}).encode(),
                    json.dumps({k: v for k, v in bom.items() if k != 'atualizado_em_utc'}).encode())
        for estrago in estragos:
            with self.subTest(estrago=estrago[:40]):
                arquivo.write_bytes(estrago)
                with self.assertRaises(ValueError):
                    rascunhos.itens_da_conta(self.root, CONTA['id'], ['alpha'])
        # The screen's list skips such a file and goes on: the person can still discard it there.
        arquivo.write_bytes(estragos[0])
        self.assertEqual(rascunhos.listar(self.root, 'alpha', CONTA)['rascunhos'], [])

    def test_entradas_invalidas(self):
        self.conferir_entradas(rascunhos.itens_da_conta)


class ConversasTest(redacoes.Redacoes, unittest.TestCase):
    """Through Conversas with the simulated provider: criada_por written once, at creation."""
    setUp = redacoes.PerguntaNaRedacaoTest.setUp
    pergunta = redacoes.PerguntaNaRedacaoTest.pergunta

    def test_criada_por_so_na_criacao_e_so_as_da_conta(self):
        identificador = self.manager.perguntar(self.pergunta(), conta=self.bia)['conversa']
        redacoes.esperar(lambda: self.manager.contexts[identificador]['meta'].get('turn_id')
                         or self.manager.contexts[identificador]['meta']['estado'] not in redacoes.ACTIVE, redacoes.PRAZO_DA_PREPARACAO_S)
        self.manager.cancelar(identificador)
        redacoes.aguardar_fim(self.manager, identificador)
        meta = ler_json(self.root / f'conversas/{identificador}/conversa.json')
        self.assertEqual((meta['criada_por'], meta['conta']), (self.bia, self.bia))
        itens = codex_apuracao.itens_da_conta(self.root, self.bia, ['alpha'])
        self.assertEqual(itens, [{'tipo': 'conversa', 'caso': 'alpha', 'criado_em': meta['criada_em_utc'],
                                  'id': identificador}])
        self.assertNotIn('Pergunta técnica', str(itens))
        self.assertEqual(codex_apuracao.itens_da_conta(self.root, self.dona, ['alpha']), [])
        self.assertEqual(codex_apuracao.itens_da_conta(self.root, self.bia, ['outra']), [])  # only the cases passed
        lixeira.adicionar(self.root, 'conversa', 'alpha', 'Conversa', conversa=identificador)
        self.assertEqual(codex_apuracao.itens_da_conta(self.root, self.bia, ['alpha']), [])

    def test_sem_criada_por_a_antiga_fica_de_fora(self):
        identificador = self.manager.perguntar(self.pergunta(), conta=self.bia)['conversa']
        redacoes.esperar(lambda: self.manager.contexts[identificador]['meta'].get('turn_id')
                         or self.manager.contexts[identificador]['meta']['estado'] not in redacoes.ACTIVE, redacoes.PRAZO_DA_PREPARACAO_S)
        self.manager.cancelar(identificador)
        redacoes.aguardar_fim(self.manager, identificador)
        caminho = self.root / f'conversas/{identificador}/conversa.json'
        meta = ler_json(caminho)
        self.assertIsNone(codex_apuracao.conversas_sem_criador(self.root, ['alpha']))  # all of them have it
        del meta['criada_por']  # as written before this change: meta['conta'] alone is never taken as the creator
        caminho.write_text(__import__('json').dumps(meta), encoding='utf-8')
        self.assertEqual(codex_apuracao.itens_da_conta(self.root, self.bia, ['alpha']), [])
        # The export says from when its conversations are complete: after the most recent one without a creator.
        self.assertEqual(codex_apuracao.conversas_sem_criador(self.root, ['alpha']), meta['criada_em_utc'])
        self.assertIsNone(codex_apuracao.conversas_sem_criador(self.root, ['outra']))  # only the cases passed
        with self.assertRaises(ValueError):
            codex_apuracao.conversas_sem_criador(self.root, 'alpha')
        lixeira.adicionar(self.root, 'conversa', 'alpha', 'Conversa', conversa=identificador)
        self.assertIsNone(codex_apuracao.conversas_sem_criador(self.root, ['alpha']))  # in the trash: not counted

    def conversa_feita(self, conta):
        identificador = self.manager.perguntar(self.pergunta(), conta=conta)['conversa']
        redacoes.esperar(lambda: self.manager.contexts[identificador]['meta'].get('turn_id')
                         or self.manager.contexts[identificador]['meta']['estado'] not in redacoes.ACTIVE, redacoes.PRAZO_DA_PREPARACAO_S)
        self.manager.cancelar(identificador)
        redacoes.aguardar_fim(self.manager, identificador)
        return identificador

    def test_conversa_antiga_sem_data_da_valueerror(self):
        identificador = self.conversa_feita(self.bia)
        caminho = self.root / f'conversas/{identificador}/conversa.json'
        meta = ler_json(caminho)
        del meta['criada_em_utc']
        caminho.write_text(json.dumps(meta), encoding='utf-8')
        with self.assertRaises(ValueError):
            codex_apuracao.itens_da_conta(self.root, self.bia, ['alpha'])
        del meta['criada_por']
        caminho.write_text(json.dumps(meta), encoding='utf-8')
        with self.assertRaises(ValueError):
            codex_apuracao.conversas_sem_criador(self.root, ['alpha'])

    def test_le_so_as_conversas_dos_casos_pelo_indice(self):
        identificador = self.conversa_feita(self.bia)
        self.assertTrue((self.root / f'conversas/.por_caso/alpha/{identificador}').is_file())  # written at creation
        self.assertEqual(len(codex_apuracao.itens_da_conta(self.root, self.bia, ['alpha'])), 1)
        (self.root / 'casos/outra').mkdir(parents=True, exist_ok=True)
        estranha = uuid.uuid4().hex  # a conversation of another case that cannot be read
        (self.root / f'conversas/{estranha}').mkdir()
        (self.root / f'conversas/{estranha}/conversa.json').write_bytes(b'{ilegivel')
        codex_apuracao.indexar_conversa(self.root, 'outra', estranha)
        self.assertEqual(len(codex_apuracao.itens_da_conta(self.root, self.bia, ['alpha'])), 1)  # never read
        self.assertIsNone(codex_apuracao.conversas_sem_criador(self.root, ['alpha']))
        with self.assertRaises(ValueError):
            codex_apuracao.itens_da_conta(self.root, self.bia, ['outra'])

    def test_as_de_antes_do_indice_sao_indexadas_na_primeira_exportacao(self):
        identificador = self.conversa_feita(self.bia)
        indice = self.root / 'conversas/.por_caso'
        for marca in sorted(indice.rglob('*'), reverse=True):  # as an installation from before the index
            marca.rmdir() if marca.is_dir() else marca.unlink()
        indice.rmdir()
        self.assertEqual([i['id'] for i in codex_apuracao.itens_da_conta(self.root, self.bia, ['alpha'])],
                         [identificador])
        self.assertTrue((indice / '.completo').is_file())
        self.assertTrue((indice / f'alpha/{identificador}').is_file())

    def test_marca_de_conversa_apagada_e_pulada(self):
        codex_apuracao.indexar_conversa(self.root, 'alpha', uuid.uuid4().hex)  # its files are gone for good
        self.assertEqual(codex_apuracao.itens_da_conta(self.root, self.bia, ['alpha']), [])

    def test_conversa_ilegivel_levanta(self):
        pasta = self.root / f'conversas/{uuid.uuid4().hex}'
        pasta.mkdir(parents=True)
        (pasta / 'conversa.json').write_bytes(b'{ilegivel')
        with self.assertRaises(ValueError):
            codex_apuracao.itens_da_conta(self.root, self.bia, ['alpha'])


class ListaDaExportacaoTest(unittest.TestCase):
    """Every module of ``scripts/`` that records which account did something, in one of the ways this test sees
    (``JEITOS``), answers the export (it is in ``rotas_contas.MODULOS_DE_ITENS``, or in ``evidencias.QUADROS``, which
    ``evidencias`` answers for), or is named in ``FORA`` with the reason it does not. The dossier's collections and the
    LAI requests came after the list was first made, nobody added them, and the file went on saying it was whole: a
    module in neither list fails here. What the test does not see is said too (``NAO_VE``), here and in the contract."""

    SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
    # How a module records the account, as this test sees it: the way, by the name the contract of accounts gives it
    # (4b-2b, "Guarda"; a test below holds the two lists equal), and the mark that finds it. `'conta':` came on
    # 03/12/2026 (the lock events of the conversation write the account that way, and so do the spend and the audit
    # log); `autor_id`, the assignment to the field, the column of the database and the name of a folder came on
    # 04/12/2026 (R2 of the Coruja on af8be03: of ten synthetic modules, one per way, five were not seen).
    JEITOS = {
        'Colecao(': r"""Colecao\(""",  # a collection of events
        'autoria(': r"""\bautoria\(""",  # the author of a record resolved with the account
        'conta_id': r"""conta_id""",  # the account's id under the name of a field
        'criado_por': r"""criado_por""",
        'criada_por': r"""criada_por""",
        'autor_id': r"""\bautor_id\b""",
        "conta['id']": r"""conta\[['"]id['"]\]""",  # the id taken from the account: to name a file, a key, a field
        "conta.get('id')": r"""conta\.get\(['"]id['"]\)""",
        "'conta':": r"""['"]conta['"]\s*:""",  # the field `conta` of a record
        "['conta'] =": r"""\[['"]conta['"]\]\s*=(?!=)""",
        'conta TEXT': r"""\bconta\s+TEXT\b""",  # the column of the database: the line that declares it, or writes it
        'INSERT INTO': r"""(?i:\binsert\s+(?:or\s+\w+\s+)?into\s+\w+\s*\([^)\n]*\bconta\b)""",
        'UPDATE ... SET': r"""(?i:\bupdate\s+\w+\s+set\b[^'"\n]*\bconta\s*=)""",
        '/ conta': r"""/\s+conta\b(?!\s*\()""",  # the account as text in the name of a folder or of a file
        '/{conta}': r"""/\{conta\}""",
    }
    MARCAS = re.compile('|'.join(JEITOS.values()))
    # One line of code per way, with that way alone in it.
    EXEMPLOS = {
        'Colecao(': "COLECAO = ev.Colecao('novos', 'N', set(), None)",
        'autoria(': "quem = caderno.autoria(pessoa, data.get('autor'), 'Autor')",
        'conta_id': "registro = {'conta_id': quem, 'em_utc': agora}",
        'criado_por': "registro = {'criado_por': quem, 'em_utc': agora}",
        'criada_por': "meta['criada_por'] = quem",
        'autor_id': "registro = {'autor_id': quem, 'texto': texto}",
        "conta['id']": "dono = conta['id']",
        "conta.get('id')": "dono = conta.get('id')",
        "'conta':": "registro = {'evento': evento, 'conta': quem}",
        "['conta'] =": "registro['conta'] = quem",
        'conta TEXT': '    caso TEXT NOT NULL, conta TEXT NOT NULL REFERENCES contas(id),',
        'INSERT INTO': "tx.executar('INSERT INTO favoritos (caso, conta) VALUES (?, ?)', caso, quem)",
        'UPDATE ... SET': "tx.executar('UPDATE favoritos SET conta = ? WHERE caso = ?', quem, caso)",
        '/ conta': "alvo = root / 'casos' / caso / 'novo' / conta / 'nota.json'",
        '/{conta}': "alvo = f'{pasta}/{conta}/nota.json'",
    }
    # Not seen: what records the account in one of these ways is named by hand, in a list or in FORA. The account as the
    # key of a dictionary has the shape of the locks and of the work in course that a module keeps in memory by account
    # (`rotas_primeiro_uso` keeps its locks so): the mark would fail for modules that store nothing. The account under
    # another name, and who did it kept by the name, are not told apart from any other field. And the list is by module:
    # one already in it that starts keeping something else by account is not seen, so a reason in FORA says all of it.
    NAO_VE = {
        'livro[conta]': 'livro[conta] += valor',
        '.setdefault(conta': 'trava = _TRAVAS.setdefault(conta, threading.RLock())',
        'dono': "registro = {'dono': dono, 'em_utc': agora}",
        'quem': "registro = {'quem': quem, 'em_utc': agora}",
        'por': "entrada = {'versao': versao, 'por': por}",
    }
    FORA = {
        'autorizacao': 'decides who may call what; it stores nothing',
        'exemplo': "seeds the person's example: the case is the item `apuracao` (acesso) and its conversation the item "
                   '`conversa` (codex_apuracao); the records inside are signed by the example, not by the account. It '
                   'also keeps the state of the first use by account id (ajustes/primeiro_uso.json: the tour seen or '
                   'skipped, the example removed), as the key of a dictionary, which no mark sees: not a record the '
                   'account created, and it leaves with the account when it is deleted',
        'exportar_apuracao': "reads the author of a note to print it in the case's own export; it stores nothing",
        'fontes_web': "who added or removed a site of the case's list is kept in the history of the case manifest, by "
                      'the name (by the id only when the account has no name): changing a record of the newsroom is '
                      'not creating one (the Maestro, 03/12/2026; R1 of the Coruja on af8be03)',
        'rotas_contas': 'the junction of the export itself',
        'rotas_equipe': "the team's routes: `conta` is a field of what they answer; what they record goes through "
                        '`acesso`, which answers the export',
        'vinculo_ia': 'who changed a link is kept inside a record of the newsroom check: changing a record is not '
                      'creating one (the Maestro, 03/12/2026: only what the account created)',
        # Kept by account and left out of the file: named so the reason is on record.
        'custo': 'the monthly AI spend by account: left out of the file (the Maestro, 03/12/2026); it would be a new '
                 'field, and the contract of accounts says it is not in',
        'registro_acesso': 'the audit log: it is the part `acessos` of the file, not an item',
        'travas_conversa': 'the lock events of the conversation (registro/travas/AAAA-MM.jsonl and, for the refusals '
                           'of the door, one file per account and month next to it, '
                           'registro/travas/AAAA-MM.porta.<resumo>.jsonl): a security record of '
                           'the installation, without the text of the question, that the owner of the newsroom sees '
                           'only as counts (T5); left out of the file (the Maestro, 03/12/2026). Deleting the old '
                           'months and the events of a deleted account is pending with the owner of the project',
        # Who did it is kept by the name, which no mark sees: named by hand, so the reason is on record.
        'apagamento': 'who confirmed each deletion for good is kept by the name (lixeira/apagamentos.jsonl, and the '
                      'manifest of a deletion in course): a record of an operation of the installation, not '
                      'something the account created (the Maestro, 04/12/2026; R2 of the Coruja on af8be03)',
    }
    # Named here before they are in this tree: the module reaches it with another branch of the same work
    # (lancamento/travas-conversa). Absent, the name is allowed; present, the marks must find it.
    CHEGAM_COM_OUTRA_BRANCH = frozenset({'travas_conversa'})

    def test_todo_modulo_que_grava_a_conta_responde_ou_tem_o_motivo_de_ficar_de_fora(self):
        marcados = {p.stem for p in self.SCRIPTS.glob('*.py')
                    if self.MARCAS.search(p.read_text(encoding='utf-8', errors='replace'))}
        respondem = set(rotas_contas.MODULOS_DE_ITENS) | set(evidencias.QUADROS)
        self.assertEqual(marcados - respondem - set(self.FORA), set(),
                         'módulo que grava a conta e não está na exportação: ponha-o em rotas_contas.MODULOS_DE_ITENS '
                         '(com itens_da_conta, ou com a COLECAO dele) ou em FORA, com o motivo')
        # Neither list rots: every name is a module that exists (or one that comes with another branch, by name), none
        # is in both, and a reason is a sentence.
        ausentes = {nome for nome in respondem | set(self.FORA) if not (self.SCRIPTS / f'{nome}.py').is_file()}
        self.assertEqual(ausentes - self.CHEGAM_COM_OUTRA_BRANCH, set())
        self.assertTrue(self.CHEGAM_COM_OUTRA_BRANCH <= set(self.FORA))
        self.assertEqual(self.CHEGAM_COM_OUTRA_BRANCH - ausentes - marcados, set(),
                         'o módulo chegou à árvore e as marcas não o acham: a guarda não veria o próximo como ele')
        self.assertEqual(respondem & set(self.FORA), set())
        self.assertTrue(all(isinstance(motivo, str) and len(motivo) > 20 for motivo in self.FORA.values()))
        # The marks still find the modules they were written for (one of each way of recording the account; the
        # spend, the audit log and the team's routes only through the key `conta`).
        self.assertTrue({'dossies', 'lai_registro', 'apuracao', 'acesso', 'rascunhos', 'rotas_documentos',
                         'custo', 'registro_acesso', 'rotas_equipe'} <= marcados)

    def test_cada_jeito_que_a_guarda_ve_tem_a_marca_e_e_o_que_o_contrato_diz(self):
        """R2 of the Coruja on af8be03: the contract said the guard fails for "a module that records the account", which
        is more than it does. The ways it sees are a list, each with its mark and a line of code that has that way alone;
        the ways it does not see are another; and the contract of accounts names the same two lists, no more, no less."""
        self.assertEqual(set(self.EXEMPLOS), set(self.JEITOS))
        for jeito, linha in self.EXEMPLOS.items():
            with self.subTest(ve=jeito):
                self.assertIsNotNone(re.search(self.JEITOS[jeito], linha), linha)
                self.assertEqual(len(self.MARCAS.findall(linha)), 1, linha)  # that way alone, once
        for jeito, linha in self.NAO_VE.items():
            with self.subTest(nao_ve=jeito):
                self.assertIsNone(self.MARCAS.search(linha), linha)
        # Never an alarm: the name of who did it, a statement whose column is in the next line, an address, a
        # comparison, a division, a function of the same name, a route in a docstring.
        for outro in ("por = str(pessoa.get('nome') or 'conta')",
                      "tx.executar('INSERT INTO favoritos (caso,'\n            ' conta) VALUES (?, ?)', caso, quem)",
                      "PAGINA = {'termos': '/conta/termos'}", "'/conta.js': ('conta.js', 'text/javascript'),",
                      "if evento['conta'] == quem:", 'media = total / contagem', 'parte = soma / conta(itens)',
                      '``POST /api/conta-*``: the person on the own account'):
            self.assertIsNone(self.MARCAS.search(outro), outro)

        def entre_crases(texto):
            return set(re.findall(r'`([^`]+)`', texto))
        guardas = [linha for linha in CONTRATO.read_text(encoding='utf-8').splitlines() if linha.startswith('  - Guarda: ')]
        self.assertEqual(len(guardas), 1, 'o parágrafo da guarda, no contrato de contas')
        _, primeira, resto = guardas[0].partition('Os jeitos que o teste vê')
        ve, segunda, resto = resto.partition('O que o teste não vê')
        nao_ve, terceira, _ = resto.partition('O que grava a conta de um desses jeitos')
        self.assertTrue(primeira and segunda and terceira, 'as três partes do parágrafo da guarda')
        self.assertEqual(entre_crases(ve), set(self.JEITOS), 'o contrato diz os jeitos que o teste vê, e só eles')
        self.assertEqual(entre_crases(nao_ve), set(self.NAO_VE), 'e os que o teste não vê')

    def test_as_marcas_acham_a_conta_gravada_no_campo_conta(self):
        """The record of a lock event, as ``travas_conversa.registrar`` writes it (lancamento/travas-conversa): the
        account goes under the key ``conta``, with none of the older marks in the line."""
        evento = ("evento = {'tipo': 'trava_acionada', 'em': momento.isoformat(), 'camada': camada,\n"
                  "          'conta': conta if isinstance(conta, str) else None,\n"
                  "          'organizacao': organizacao if isinstance(organizacao, str) else None}\n")
        self.assertIsNotNone(self.MARCAS.search(evento))
        self.assertIsNotNone(self.MARCAS.search('linha = {"conta" : quem, "mes": mes}'))
        # Not the account: a count of accounts, a word that ends the same way, the argument of a call.
        for outro in ("total = {'contas': 3}", "dados = {'desconta': valor}", 'registrar(root, conta=conta)',
                      "if chave == 'conta' and valor:"):
            self.assertIsNone(self.MARCAS.search(outro), outro)

    def test_cada_nome_da_lista_tem_quem_responda_e_nenhum_se_repete(self):
        self.assertEqual(len(set(rotas_contas.MODULOS_DE_ITENS)), len(rotas_contas.MODULOS_DE_ITENS))
        for nome in rotas_contas.MODULOS_DE_ITENS:
            self.assertTrue(callable(rotas_contas._leitor_de_itens(nome)), nome)
        # A board of `evidencias.QUADROS` is answered by `evidencias`: never a second time on its own.
        self.assertEqual(set(evidencias.QUADROS) & set(rotas_contas.MODULOS_DE_ITENS), set())


if __name__ == '__main__':
    unittest.main()
