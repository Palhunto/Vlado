"""Apagamento definitivo com quarentena: a Mesa segue respondendo e uma queda não deixa lixo à vista.

- Sob as travas (cadastro e conversas) só a conferência e a renomeação das raízes do item para
  ``<volume>/.apagando/<item>/<n>``; os arquivos saem depois, fora delas, em segundo plano na Mesa.
  Durante um apagamento grande e lento, a Mesa responde outras operações que pegam as mesmas travas.
- Queda na renomeação: na partida, as raízes voltam e o item fica inteiro na lixeira.
- Queda na remoção (simulada e com o processo morto de verdade): na partida, o apagamento é
  concluído, sem repetir o registro; nada do item fica em lugar nenhum.
- Falha persistente ao remover (arquivo em uso): o item já não aparece; a próxima partida conclui.
Casos sintéticos; sem modelo, rede ou navegador.
"""
import contextlib
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
from agente_fluxo_fixture import esperar  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
from test_apagamento_conversa_ilegivel import ligacao  # noqa: E402
import apagamento  # noqa: E402
import lixeira  # noqa: E402

AUXILIAR = TESTES / 'apoio_apagamento_queda.py'
CHAT = 'c' * 32


class Queda(BaseException):
    """The process dies here: nothing after it runs (no except, no cleanup of the module)."""


def na_quarentena(caminho):
    partes = Path(caminho).parts
    return apagamento.QUARENTENA in partes and 'lixeira' not in partes


class Base(unittest.TestCase):
    def setUp(self):
        self.fx = Ambiente()
        self.addCleanup(self.fx.cleanup)
        self.root = self.fx.root
        # The test case is born with the book of records active (creation hook, P66): its card is one more root, the first to
        # be renamed. These tests count and name the roots of a case without it, so the case here is one from before the book
        # (no card, no book folder). The card has its own tests: two here, that write it by hand, and test_apagamento.
        shutil.rmtree(self.root / 'casos/.livro')
        shutil.rmtree(self.root / 'casos/alpha/livro')
        meta = {'id': CHAT, 'caso': 'alpha', 'titulo': 'Pergunta sintética', 'estado': 'concluido',
                'rodadas': ['R001'], 'criada_em_utc': '2026-01-01T00:00:00Z'}
        escrever_json(self.root / f'conversas/{CHAT}/conversa.json', meta)
        (self.root / f'conversas/{CHAT}/eventos.jsonl').write_text('{}\n', encoding='utf-8')
        extras = self.root / 'casos/alpha/derivados_extra'
        extras.mkdir(parents=True)
        for numero in range(40):
            (extras / f'pagina_{numero:03}.md').write_text(f'Página sintética {numero}.\n', encoding='utf-8')
        self.item = lixeira.adicionar(self.root, 'caso', 'alpha', 'Título alpha')
        self.antes = self.retrato()

    def retrato(self):
        """{rel path: sha256} of everything the item has (cases, runs, conversations)."""
        tudo = {}
        for base in ('casos/alpha', 'execucoes/alpha', f'conversas/{CHAT}'):
            for caminho in (self.root / base).rglob('*') if (self.root / base).exists() else []:
                if caminho.is_file():
                    tudo[caminho.relative_to(self.root).as_posix()] = hashlib.sha256(caminho.read_bytes()).hexdigest()
        return tudo

    def token(self):
        return lixeira.alcance(self.root, self.item['id'])['confirmacao']

    def quarentena(self):
        return [p for volume in apagamento.VOLUMES for p in (self.root / volume / apagamento.QUARENTENA).rglob('*')
                if (self.root / volume / apagamento.QUARENTENA).exists()]

    def manifestos(self):
        pasta = self.root / apagamento.MANIFESTOS
        return [ler_json(p) for p in pasta.glob('*.json')] if pasta.is_dir() else []

    def registros(self):
        caminho = self.root / apagamento.REGISTRO_APAGAMENTOS
        return [json.loads(l) for l in caminho.read_text(encoding='utf-8').splitlines()] if caminho.exists() else []

    def no_catalogo(self):
        return 'alpha' in [c['id'] for c in ler_json(self.root / 'casos/catalogo.json')['casos']]

    def assert_inteiro_na_lixeira(self):
        self.assertEqual(self.retrato(), self.antes)
        self.assertEqual([i['id'] for i in lixeira.ativos(self.root)], [self.item['id']])
        self.assertTrue(self.no_catalogo())
        self.assertEqual((self.quarentena(), self.manifestos(), self.registros()), ([], [], []))

    def assert_apagado_sem_sobra(self):
        self.assertEqual(self.retrato(), {})
        self.assertEqual(lixeira.ativos(self.root), [])
        self.assertFalse(self.no_catalogo())
        self.assertEqual((self.quarentena(), self.manifestos()), ([], []))
        self.assertEqual([r['item_id'] for r in self.registros()], [self.item['id']])  # recorded once


class QuedaTest(Base):
    def test_queda_na_renomeacao_volta_o_item_inteiro_para_a_lixeira(self):
        real, vezes = os.rename, [0]

        def cai_na_segunda(origem, destino):
            vezes[0] += 1
            if vezes[0] == 2:
                raise Queda()
            return real(origem, destino)
        with mock.patch('apagamento.os.rename', side_effect=cai_na_segunda), self.assertRaises(Queda):
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertEqual([m['fase'] for m in self.manifestos()], ['renomeando'])
        self.assertNotIn('Título alpha', json.dumps(self.manifestos(), ensure_ascii=False))  # identities only
        self.assertFalse((self.root / 'casos/alpha').exists())  # the first root was in the quarantine
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assert_inteiro_na_lixeira()

    def test_queda_na_remocao_conclui_na_partida_sem_repetir_o_registro(self):
        real, removidos = os.unlink, [0]

        def cai_no_quarto(caminho, *args, **kwargs):
            if na_quarentena(caminho):
                removidos[0] += 1
                if removidos[0] == 4:
                    raise Queda()
            return real(caminho, *args, **kwargs)
        with mock.patch('apagamento.os.unlink', side_effect=cai_no_quarto), self.assertRaises(Queda):
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        # Past the point of no return: nothing of the item is visible, its files wait in the quarantine.
        self.assertEqual(self.retrato(), {})
        self.assertEqual((lixeira.ativos(self.root), self.no_catalogo()), ([], False))
        self.assertTrue(self.quarentena())
        self.assertEqual([m['fase'] for m in self.manifestos()], ['removendo'])
        self.assertEqual(apagamento.retomar(self.root)['concluidos'], 1)
        self.assert_apagado_sem_sobra()

    def test_queda_real_do_processo_no_meio_da_remocao(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        marca = Path(pasta.name) / 'marca'
        processo = subprocess.Popen([sys.executable, str(AUXILIAR), str(self.root), self.item['id'], self.token(),
                                     str(marca)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: processo.poll() is None and (processo.kill(), processo.communicate(timeout=15)))
        esperar(lambda: marca.exists() or processo.poll() is not None, 60, 'a remoção não começou')
        self.assertIsNone(processo.poll(), processo.communicate()[1] if processo.poll() is not None else '')
        processo.kill()  # TerminateProcess / SIGKILL in the middle of the removal
        processo.communicate(timeout=15)
        self.assertEqual(self.retrato(), {})  # already out of sight
        self.assertEqual(lixeira.ativos(self.root), [])
        self.assertTrue(self.quarentena())
        apagamento.retomar(self.root)
        self.assert_apagado_sem_sobra()

    def test_falha_persistente_ao_remover_fica_para_a_proxima_partida(self):
        real = os.unlink

        def em_uso(caminho, *args, **kwargs):
            if na_quarentena(caminho):
                raise PermissionError(13, 'arquivo em uso')
            return real(caminho, *args, **kwargs)
        with mock.patch('apagamento.ESPERA_S', 0), mock.patch('apagamento.os.unlink', side_effect=em_uso), \
                self.assertLogs('vlado.apagamento', 'WARNING'):
            resultado = apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertEqual(resultado['estado'], 'apagado')
        self.assertEqual((self.retrato(), lixeira.ativos(self.root)), ({}, []))  # out of sight already
        self.assertTrue(self.quarentena())
        apagamento.retomar(self.root)  # the next start: the file is free now
        self.assert_apagado_sem_sobra()

    def test_renomeacao_e_desfazer_que_falham_dizem_a_verdade_e_a_partida_devolve(self):
        real, feitas = os.rename, [0]

        def em_uso(origem, destino):
            if apagamento.QUARENTENA in Path(origem).parts:  # putting a root back: in use too
                raise PermissionError(13, 'arquivo em uso')
            feitas[0] += 1
            if feitas[0] > 1:  # the second root is in use
                raise PermissionError(13, 'arquivo em uso')
            return real(origem, destino)
        with mock.patch('apagamento.ESPERA_S', 0), mock.patch('apagamento.os.rename', side_effect=em_uso), \
                self.assertLogs('vlado.apagamento', 'WARNING'):
            with self.assertRaisesRegex(ValueError, 'volta à lixeira na próxima partida') as recusa:
                apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertNotIn('continua na lixeira', str(recusa.exception))  # not the whole truth any more
        self.assertEqual([m['fase'] for m in self.manifestos()], ['renomeando'])
        apagamento.retomar(self.root)  # the next start
        self.assert_inteiro_na_lixeira()

    def move_e_responde_erro(self, na_raiz, ao_voltar=None, recriar=False):
        """os.rename that really moves the ``na_raiz``-th root to the quarantine and then answers an error, as a network mount
        that loses the reply does (R2 of the Coruja in 6d0a0a9). ``ao_voltar``: 'falha' answers an error and moves nothing
        when a root is put back, 'move_e_falha' puts it back and answers an error. ``recriar``: something takes the place
        of that root before the answer comes."""
        real, idas = os.rename, [0]

        def renomear(origem, destino):
            if na_quarentena(origem):  # a root being put back
                if ao_voltar != 'falha':
                    real(origem, destino)
                if ao_voltar:
                    raise OSError(errno.EIO, 'resposta perdida')
                return
            idas[0] += 1
            real(origem, destino)
            if idas[0] == na_raiz:
                if recriar:
                    os.mkdir(origem)
                    (Path(origem) / 'recriado.txt').write_text('recriado', encoding='utf-8')
                raise OSError(errno.EIO, 'resposta perdida')
        return mock.patch('apagamento.os.rename', side_effect=renomear)

    def raizes_do_item(self):
        return [r for r in apagamento.alcance(self.root, self.item['id'])['raizes'] if (self.root / r).exists()]

    def test_r2_a_renomeacao_que_move_e_responde_erro_devolve_a_raiz_antes_de_tirar_o_manifesto(self):
        """Antes: a raiz ficava na quarentena, o manifesto saía (o único mapa dela) e a pessoa lia "O item continua na
        lixeira". O item ficava pendente e só o roteiro manual resolvia."""
        total = len(self.raizes_do_item())
        self.assertGreater(total, 1)
        for na_raiz in range(1, total + 1):
            with self.subTest(na_raiz=na_raiz):
                with self.move_e_responde_erro(na_raiz) as renomeios:
                    with self.assertRaisesRegex(ValueError, 'O item continua na lixeira'):
                        apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
                self.assertEqual(renomeios.call_count, 2 * na_raiz)  # each root that went came back, the last one included
                self.assert_inteiro_na_lixeira()
                self.assertEqual(apagamento.marcar_pendentes(self.root, lixeira.ativos(self.root))[0]['apagamento_pendente'], False)
                self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {})  # nothing left for the start
        apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')  # asked again, it goes through
        self.assert_apagado_sem_sobra()

    def test_r2_se_a_volta_tambem_responde_erro_o_manifesto_fica_e_a_partida_devolve(self):
        total = len(self.raizes_do_item())
        for ao_voltar in ('falha', 'move_e_falha'):
            for na_raiz in (1, total):
                with self.subTest(ao_voltar=ao_voltar, na_raiz=na_raiz):
                    with self.move_e_responde_erro(na_raiz, ao_voltar=ao_voltar), self.assertLogs('vlado.apagamento', 'WARNING'):
                        with self.assertRaises(ValueError) as recusa:
                            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
                    self.assertEqual(str(recusa.exception), apagamento.VOLTA_NA_PARTIDA)
                    self.assertEqual([m['fase'] for m in self.manifestos()], ['renomeando'])  # the map of what moved stays
                    partes = [p for p in self.quarentena() if p.parent.name == self.item['id']]
                    # The undoing stops at the first answer that is an error: the roots it did not reach stay set aside.
                    self.assertEqual(len(partes), na_raiz if ao_voltar == 'falha' else na_raiz - 1)
                    self.assertTrue(apagamento.marcar_pendentes(self.root, lixeira.ativos(self.root))[0]['apagamento_pendente'])
                    self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)  # the next start
                    self.assert_inteiro_na_lixeira()

    def test_r2_se_o_lugar_da_raiz_que_foi_e_ocupado_fica_em_conflito_com_o_manifesto(self):
        total = len(self.raizes_do_item())
        for na_raiz in range(1, total + 1):
            with self.subTest(na_raiz=na_raiz):
                origem = self.raizes_do_item()[na_raiz - 1]
                if not (self.root / origem).is_dir():
                    continue  # a file: the scene recreates a folder
                with self.move_e_responde_erro(na_raiz, recriar=True), self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                    with self.assertRaises(ValueError) as recusa:
                        apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
                self.assertEqual(str(recusa.exception), apagamento.CONFLITO_NO_APAGAR)
                self.assertIn(apagamento.NAO_TIRE_O_MANIFESTO, ' '.join(aviso.output))
                manifesto, = self.manifestos()
                self.assertEqual(manifesto['fase'], apagamento.CONFLITO)
                guardada = self.root / dict(map(tuple, manifesto['raizes']))[origem]
                self.assertTrue(guardada.is_dir())  # the original, kept; every other root went back
                self.assertEqual([p for p in self.quarentena() if p.parent.name == self.item['id']], [guardada])
                self.assertEqual(sorted(p.name for p in (self.root / origem).iterdir()), ['recriado.txt'])
                (self.root / origem / 'recriado.txt').unlink()
                (self.root / origem).rmdir()
                self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)  # out of the way: the start puts the original back
                self.assert_inteiro_na_lixeira()

    def registrado_com_a_quarentena_cheia(self):
        """The process dies right after the deletion record: the phase is ``removendo`` and no file was removed yet."""
        registrar = apagamento._registrar

        def cai_depois(*args):
            registrar(*args)
            raise Queda
        with mock.patch.object(apagamento, '_registrar', cai_depois), self.assertRaises(Queda):
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertTrue(self.quarentena())
        return self.root / apagamento.MANIFESTOS / f'{self.item["id"]}.json'

    def registros_legiveis(self):
        return [r['item_id'] for r in apagamento._linhas_do_registro(self.root)[0] if 'confirmacao' in r]

    QUEBRADAS = (b'{"item_id": "cortada \xc3', b'[]', b'null', b'"texto"', b'3', b'\xff\xfe', b'{', b'\x00' * 40)

    def test_r4_a_falha_depois_do_ponto_sem_volta_diz_que_foi_confirmado_e_a_partida_conclui(self):
        import erros
        falhas = {'catálogo e lixeira': ('_atualizar_registros', PermissionError(13, 'x')), 'registro': ('_registrar', OSError(28, 'disco cheio')),
                  'leitura do registro': ('_registrado', OSError(5, 'x')), 'lista que não se lê': ('_atualizar_registros', ValueError('x')),
                  'lista de outra forma': ('_atualizar_registros', KeyError('casos'))}
        for nome, (onde, erro) in falhas.items():
            with self.subTest(nome=nome):
                fx = Ambiente()
                self.addCleanup(fx.cleanup)
                item = lixeira.adicionar(fx.root, 'caso', 'alpha', 'Alpha')
                confirmacao = apagamento.alcance(fx.root, item['id'])['confirmacao']
                with mock.patch.object(apagamento, onde, side_effect=erro), self.assertLogs('vlado.apagamento', 'WARNING'), \
                        self.assertRaises(ValueError) as recusa:
                    apagamento.apagar(fx.root, item['id'], confirmacao, quem='admin')
                self.assertEqual(str(recusa.exception), apagamento.CONFIRMADO_SEM_CONCLUIR)
                self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'apagamento_confirmado')
                self.assertTrue(apagamento.pendente(fx.root, item))
                self.assertEqual(apagamento.retomar(fx.root)['concluidos'], 1)
                self.assertFalse((fx.root / 'casos/alpha').exists())
                self.assertEqual(lixeira.ativos(fx.root), [])
                self.assertFalse(apagamento.pendente(fx.root, item))

    def test_r4_a_gravacao_do_ponto_sem_volta_que_falha_diz_de_que_lado_o_item_ficou(self):
        import erros
        gravar = apagamento._gravar_manifesto

        def antes_de_gravar(root, manifesto):
            if manifesto['fase'] == 'removendo':
                raise OSError(28, 'disco cheio')
            gravar(root, manifesto)

        def depois_de_gravar(root, manifesto):
            gravar(root, manifesto)
            if manifesto['fase'] == 'removendo':
                raise OSError(5, 'a pasta não confirmou')

        def estragando(root, manifesto):
            gravar(root, manifesto)
            if manifesto['fase'] == 'removendo':
                apagamento._manifesto(root, manifesto['item']['id']).write_bytes(b'')
                raise OSError(5, 'x')
        for falha, texto, chave in ((antes_de_gravar, apagamento.VOLTA_NA_PARTIDA, 'desfeitos'),
                                    (depois_de_gravar, apagamento.CONFIRMADO_SEM_CONCLUIR, 'concluidos'),
                                    (estragando, apagamento.FALHA_SEM_SABER, 'por_ler')):
            with self.subTest(falha=falha.__name__):
                fx = Ambiente()
                self.addCleanup(fx.cleanup)
                item = lixeira.adicionar(fx.root, 'caso', 'alpha', 'Alpha')
                confirmacao = apagamento.alcance(fx.root, item['id'])['confirmacao']
                with mock.patch.object(apagamento, '_gravar_manifesto', falha), self.assertRaises(ValueError) as recusa:
                    apagamento.apagar(fx.root, item['id'], confirmacao, quem='admin')
                self.assertEqual(str(recusa.exception), texto)
                self.assertTrue(apagamento.pendente(fx.root, item))
                with mock.patch.object(apagamento.log, 'warning'):
                    self.assertEqual(apagamento.retomar(fx.root)[chave], 1)
        self.assertEqual(erros.codigo_de(apagamento.FALHA_SEM_SABER)[0], 'apagamento_incerto')
        ingles = (TESTES.parent / 'interface/i18n_en.js').read_text(encoding='utf-8')
        for codigo in ('apagamento_confirmado', 'apagamento_incerto'):
            self.assertIn(f'    {codigo}: "', ingles)

    def test_r1_linha_quebrada_no_registro_nao_mata_o_apagamento_depois_do_ponto_sem_volta(self):
        registro = self.root / apagamento.REGISTRO_APAGAMENTOS
        registro.write_bytes(b'\n'.join(self.QUEBRADAS) + b'\n')
        apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertEqual(self.registros_legiveis(), [self.item['id']])
        self.assertEqual((self.retrato(), lixeira.ativos(self.root), self.manifestos(), self.quarentena()), ({}, [], [], []))
        self.assertTrue(registro.read_bytes().startswith(b'\n'.join(self.QUEBRADAS)), 'o que estava lá fica')

    def test_r1_a_linha_cortada_sem_quebra_nao_engole_o_registro_seguinte(self):
        registro = self.root / apagamento.REGISTRO_APAGAMENTOS
        for numero, cortada in enumerate((b'{"item_id": "cortada', b'{"item_id": "cortada \xc3', b'{"a": 1}')):
            with self.subTest(cortada=cortada):
                registro.write_bytes(b'{"item_id": "antes"}\n' + cortada)
                apagamento._registrar(self.root, {'id': f'{numero:032x}', 'tipo': 'caso', 'caso': 'alpha'}, 'x', {
                    'conversas': [], 'rodadas': [], 'categorias': {}, 'totais': {}, 'confirmacao': 'y'})
                self.assertEqual(self.registros_legiveis(), [f'{numero:032x}'])
                self.assertTrue(registro.read_bytes().endswith(b'}\n'))
                self.assertNotIn(b'\n\n', registro.read_bytes())

    def test_r1_o_proprio_registro_cortado_pela_queda_e_gravado_de_novo_uma_vez(self):
        registro, fsync = self.root / apagamento.REGISTRO_APAGAMENTOS, os.fsync

        def cortado(descritor):
            fsync(descritor)
            if registro.exists():
                registro.write_bytes(registro.read_bytes()[:60])
                raise Queda
        with mock.patch.object(apagamento.os, 'fsync', cortado), self.assertRaises(Queda):
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertEqual(self.registros_legiveis(), [])
        for _ in range(2):
            apagamento.retomar(self.root)
            self.assertEqual(self.registros_legiveis(), [self.item['id']])
        self.assertEqual((self.manifestos(), self.quarentena()), ([], []))

    def test_r1_a_linha_quebrada_nao_prende_a_retomada_de_todos(self):
        manifesto = self.registrado_com_a_quarentena_cheia()
        registro = self.root / apagamento.REGISTRO_APAGAMENTOS
        registro.write_bytes(b'\n'.join(self.QUEBRADAS) + b'\n' + registro.read_bytes())
        self.assertEqual(apagamento.retomar(self.root)['concluidos'], 1)
        self.assertFalse(manifesto.exists())
        self.assertEqual(self.registros_legiveis(), [self.item['id']], 'o registro não se repete')

    def test_p4_so_a_fase_removendo_exata_com_a_confirmacao_de_64_hex_conclui(self):
        manifesto = self.registrado_com_a_quarentena_cheia()
        bom = ler_json(manifesto)
        repetida = json.dumps(bom)[:-1] + ', "fase": "removendo"}'
        manifesto.write_text(repetida, encoding='utf-8')
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual(apagamento.retomar(self.root)['por_ler'], 1, 'chave repetida é dúvida')
        com = lambda **m: {**bom, **m}  # noqa: E731
        confirmada = lambda valor: com(resumo={**bom['resumo'], 'confirmacao': valor})  # noqa: E731
        formas = {'fase com espaco': com(fase='removendo '), 'fase em maiusculas': com(fase='REMOVENDO'),
                  'fase desconhecida': com(fase='fase_nova'), 'fase nula': com(fase=None), 'fase lista': com(fase=['removendo']),
                  'outro id': com(item={**bom['item'], 'id': 'b' * 32}), 'manifesto_ilegivel': confirmada('manifesto_ilegivel'),
                  'sem_manifesto': confirmada('sem_manifesto'), 'vazia': confirmada(''), 'nula': confirmada(None),
                  '63 hex': confirmada('a' * 63), '65 hex': confirmada('a' * 65), 'nao hex': confirmada('g' * 64),
                  'maiuscula': confirmada('A' * 64), 'quebra no fim': confirmada('a' * 64 + '\n'),
                  'sem resumo': {k: v for k, v in bom.items() if k != 'resumo'}, 'sem quem': {k: v for k, v in bom.items() if k != 'quem'},
                  'resumo sem totais': com(resumo={'confirmacao': 'a' * 64}), 'tipo estranho': com(item={**bom['item'], 'tipo': 'x'}),
                  'raiz sem origem': com(raizes=[[None, bom['raizes'][0][1]]]), 'a quarentena inteira de outro': com(
                      raizes=[['casos/alpha', f'casos/{apagamento.QUARENTENA}/{"b" * 32}/0']])}
        for nome, forma in formas.items():
            with self.subTest(nome=nome):
                escrever_json(manifesto, forma)
                antes, registros = sorted(self.quarentena()), self.registros()
                for _ in range(2):
                    with self.assertLogs('vlado.apagamento', 'WARNING'):
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'esperam': 1})
                self.assertEqual((sorted(self.quarentena()), self.registros()), (antes, registros))
        escrever_json(manifesto, bom)  # control: the same scene, with the manifest the program wrote
        self.assertEqual(apagamento.retomar(self.root)['concluidos'], 1)
        self.assert_apagado_sem_sobra()

    def test_p3_a_orfa_da_versao_publicada_com_o_original_dentro_espera(self):
        # 8c686a6: with the root recreated during the undo, `apagar` dropped the manifest and left the original here.
        original = self.root / 'casos' / apagamento.QUARENTENA / self.item['id'] / '0'
        original.parent.mkdir(parents=True)
        os.rename(self.root / 'casos/alpha', original)
        (self.root / 'casos/alpha').mkdir()
        (self.root / 'casos/alpha/recriado.txt').write_text('recriado', encoding='utf-8')
        antes = {p: p.read_bytes() for p in original.rglob('*') if p.is_file()}
        self.assertTrue(antes)
        for _ in range(2):
            with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'orfas': 1, 'esperam': 1})
            self.assertIn('pode ser o original', '\n'.join(aviso.output))
            self.assertEqual({p: p.read_bytes() for p in original.rglob('*') if p.is_file()}, antes)
        self.assertTrue((self.root / 'casos/alpha/recriado.txt').exists())
        self.assertTrue(apagamento.marcar_pendentes(self.root, lixeira.ativos(self.root))[0]['apagamento_pendente'])
        self.assertTrue(apagamento.pendente(self.root, {'id': 'f' * 32, 'caso': 'alpha'}))
        self.assertFalse(apagamento.pendente(self.root, {'id': 'f' * 32, 'caso': 'beta'}), 'a lixeira diz de que caso ela é')
        self.assertEqual([apagamento.pendente_do_caso(self.root, c) for c in ('alpha', 'beta')], ['sim', 'nao'])
        with self.assertRaises(ValueError):
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        texto = '\n'.join(apagamento.avisos_da_subida(self.root))
        for pedaco in (self.item['id'], 'quarentena sem manifesto', 'apuração conhecida', 'No registro de apagamentos: não consta',
                       'Na lixeira: consta'):
            self.assertIn(pedaco, texto)
        self.assertNotIn('alpha', texto)

    def test_r3_a_lixeira_e_o_registro_sao_lidos_o_mesmo_numero_de_vezes_com_um_ou_com_sessenta_esperando(self):
        """Counted, not timed: with 5,000 lines, each extra reading is tens of milliseconds, some of them under the lock."""
        registro = self.root / apagamento.REGISTRO_APAGAMENTOS
        registro.write_bytes(b''.join(json.dumps({'item_id': f'{n:032x}', 'caso': 'gama'}).encode() + b'\n' for n in range(1000, 1200)))
        confirmacao, abrir, feitas = self.token(), Path.open, 0

        def semear(ate):
            nonlocal feitas
            for n in range(feitas, ate):
                if n % 2:
                    (self.root / 'casos' / apagamento.QUARENTENA / f'{n:032x}' / '0').mkdir(parents=True)
                else:
                    (self.root / apagamento.MANIFESTOS).mkdir(parents=True, exist_ok=True)
                    (self.root / apagamento.MANIFESTOS / f'{n:032x}.json').write_bytes(b'{')
            feitas = ate

        def contar(operacao):
            lidos = []

            def contando(caminho, *a, **k):
                if caminho.parent.name == 'lixeira' and caminho.name in ('registro.json', 'apagamentos.jsonl'):
                    lidos.append(caminho.name)
                return abrir(caminho, *a, **k)
            with mock.patch.object(Path, 'open', contando):
                operacao()
            return lidos.count('registro.json'), lidos.count('apagamentos.jsonl')

        def ate_apagar():
            with mock.patch.object(apagamento, '_gravar_manifesto', side_effect=Queda), self.assertRaises(Queda):
                apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')  # all the checks, and nothing done
        medidas = {}
        for quantos in (2, 60):
            semear(quantos)
            medidas[quantos] = {nome: contar(operacao) for nome, operacao in (
                ('interrompidos', lambda: apagamento._interrompidos(self.root)),
                ('conferir', lambda: apagamento.conferir_sem_pendencia(self.root, self.item)),
                ('marcar', lambda: apagamento.marcar_pendentes(self.root, [self.item])),
                ('alcance', lambda: apagamento.alcance(self.root, self.item['id'])),
                ('subida', lambda: apagamento.avisos_da_subida(self.root)), ('apagar', ate_apagar))}
        self.assertEqual(medidas[2], medidas[60])
        self.assertEqual(medidas[60]['interrompidos'], (1, 1), 'uma leitura por passada')
        self.assertEqual(medidas[60]['conferir'], (1, 1))

    def test_o_que_espera_segura_a_apuracao_que_se_sabe_e_sem_saber_so_o_item(self):
        pasta, d = self.root / apagamento.MANIFESTOS, 'd' * 32
        pasta.mkdir(parents=True)
        registro = self.root / apagamento.REGISTRO_APAGAMENTOS
        segura = lambda item, caso: apagamento.pendente(self.root, {'id': item, 'caso': caso})  # noqa: E731
        semear = {'manifesto quebrado': lambda i: (pasta / f'{i}.json').write_bytes(b'\0' * 80),
                  'quarentena sem manifesto': lambda i: (self.root / 'casos' / apagamento.QUARENTENA / i / '0').mkdir(parents=True)}
        limpar = {'manifesto quebrado': lambda i: (pasta / f'{i}.json').unlink(),
                  'quarentena sem manifesto': lambda i: [(self.root / 'casos' / apagamento.QUARENTENA / i / p).rmdir() for p in ('0', '')]}
        for forma in semear:
            with self.subTest(forma=forma):
                semear[forma](d)  # neither the trash nor the record knows it: only the item itself is held
                self.assertTrue(segura(d, 'gama'))
                self.assertFalse(segura('f' * 32, 'alpha') or segura('f' * 32, 'beta'))
                self.assertIn('apuração desconhecida', '\n'.join(apagamento.avisos_da_subida(self.root)))
                self.assertEqual([apagamento.pendente_do_caso(self.root, c) for c in ('alpha', 'beta')], ['nao_sei', 'nao_sei'])
                registro.write_text('{cortada\n' + json.dumps({'item_id': d, 'caso': 'beta'}) + '\n[]\n', encoding='utf-8')
                self.assertTrue(segura('f' * 32, 'beta'), 'o registro de apagamentos diz o caso')
                self.assertFalse(segura('f' * 32, 'alpha'))
                self.assertEqual([apagamento.pendente_do_caso(self.root, c) for c in ('alpha', 'beta')], ['nao', 'sim'])
                avisos = '\n'.join(apagamento.avisos_da_subida(self.root))
                self.assertIn('apuração conhecida', avisos)
                self.assertIn('tem 2 linha(s) que não se lê(em)', avisos)
                self.assertNotIn('beta', avisos, 'o aviso ao operador não diz de quem é a apuração')
                registro.unlink()
                limpar[forma](d)
                semear[forma](self.item['id'])  # in the trash: its case
                self.assertTrue(segura('f' * 32, 'alpha'))
                self.assertFalse(segura('f' * 32, 'beta'))
                bom = (self.root / 'lixeira/registro.json').read_bytes()
                for sem_caso in (b'""', b'null', b'3', b'"../x"', b'"Alpha\\n"'):  # read well, and it is not a case
                    (self.root / 'lixeira/registro.json').write_bytes(
                        b'{"itens": [{"id": "%s", "caso": %s}]}' % (self.item['id'].encode(), sem_caso))
                    self.assertTrue(segura(self.item['id'], 'alpha'))
                    self.assertFalse(segura('f' * 32, 'alpha'))
                    for em_qual in ('registro.json', 'apagamentos.jsonl'):
                        if em_qual == 'apagamentos.jsonl':
                            registro.write_bytes(b'{"item_id": "%s", "caso": %s}\n' % (self.item['id'].encode(), sem_caso))
                        self.assertIsNone(apagamento._caso_de(self.root, self.item['id']), (em_qual, sem_caso))
                        self.assertIn('apuração desconhecida', '\n'.join(apagamento.avisos_da_subida(self.root)))
                    registro.unlink()
                for ruim in (b'\0' * 30, b'[]', b'', b'{"itens": [{}]}', b'{"itens": 3}'):  # a registry that is not read: no answer
                    (self.root / 'lixeira/registro.json').write_bytes(ruim)
                    self.assertTrue(segura('f' * 32, 'alpha') and segura('f' * 32, 'beta'))
                    self.assertEqual([apagamento.pendente_do_caso(self.root, c) for c in ('alpha', 'beta')], ['nao_sei', 'nao_sei'])
                (self.root / 'lixeira/registro.json').write_bytes(bom)
                limpar[forma](self.item['id'])

    def test_a_leitura_que_falha_recusa_o_pedido_e_nao_vira_sem_caso(self):
        import erros
        (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
        (self.root / apagamento.MANIFESTOS / f"{'d' * 32}.json").write_bytes(b'{')  # waits, and no one knows its case
        (self.root / apagamento.REGISTRO_APAGAMENTOS).write_bytes(b'')
        confirmacao, ler, ler_texto = self.token(), Path.read_bytes, Path.read_text
        for alvo in ('registro.json', 'apagamentos.jsonl'):
            def negado(original, alvo=alvo):
                def lendo(caminho, *a, **k):
                    if caminho.name == alvo and caminho.parent.name == 'lixeira':
                        raise PermissionError(13, 'Permission denied')
                    return original(caminho, *a, **k)
                return lendo
            with self.subTest(alvo=alvo), mock.patch.object(Path, 'read_bytes', negado(ler)), \
                    mock.patch.object(Path, 'read_text', negado(ler_texto)):
                with self.assertRaises(ValueError) as recusa:
                    apagamento.conferir_sem_pendencia(self.root, self.item)
                self.assertEqual(str(recusa.exception), apagamento.LEITURA_FALHOU)
                self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'falha_leitura')
                self.assertTrue(apagamento.marcar_pendentes(self.root, [self.item])[0]['apagamento_pendente'])
                self.assertIn('apuração desconhecida', '\n'.join(apagamento.avisos_da_subida(self.root)))
        self.assertEqual(self.retrato(), self.antes)
        apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')  # read again: only the unknown item is held
        self.assertEqual(self.retrato(), {})

    def test_o_registro_do_caso_apagado_diz_que_havia_resto_sem_apuracao_conhecida(self):
        pasta = self.root / apagamento.MANIFESTOS
        pasta.mkdir(parents=True)
        outro = lixeira.adicionar(self.root, 'caso', 'beta', 'Título beta')
        (pasta / f"{outro['id']}.json").write_bytes(b'{')  # its case is known: no rest of unknown case
        conversa = lixeira.adicionar(self.root, 'conversa', 'alpha', 'Pergunta', conversa=CHAT, rodadas=['R001'])
        (pasta / f"{'d' * 32}.json").write_bytes(b'{')  # only the deletion of a WHOLE case may leave a part of it behind
        apagamento.apagar(self.root, conversa['id'], lixeira.alcance(self.root, conversa['id'])['confirmacao'], quem='admin')
        apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        registros = self.registros()
        self.assertEqual([r.get('resto_sem_apuracao_conhecida') for r in registros], [None, True])
        self.assertNotIn('d' * 32, json.dumps(registros))

    def test_o_resto_de_apuracao_conhecida_nao_entra_no_registro(self):
        outro = lixeira.adicionar(self.root, 'caso', 'beta', 'Título beta')
        (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
        (self.root / apagamento.MANIFESTOS / f"{outro['id']}.json").write_bytes(b'{')
        apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertNotIn('resto_sem_apuracao_conhecida', self.registros()[0])

    def test_sem_resto_o_registro_do_caso_apagado_nao_muda(self):
        apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertNotIn('resto_sem_apuracao_conhecida', self.registros()[0])

    def test_a_recusa_diz_o_item_e_nao_promete_que_reiniciar_resolve(self):
        import erros
        (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
        (self.root / apagamento.MANIFESTOS / f"{self.item['id']}.json").write_bytes(b'{')
        with self.assertRaises(ValueError) as recusa:
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        texto = str(recusa.exception)
        self.assertIn(f"conferir a quarentena do item {self.item['id']}.", texto)
        self.assertNotIn('só se resolve na próxima partida', texto)
        self.assertEqual(erros.codigo_de(texto)[0], 'apagamento_pendente')
        self.assertEqual(erros.codigo_de(f'{apagamento.PENDENTE}.')[0], 'apagamento_pendente')

    def test_a_nota_da_lixeira_na_tela_abre_como_o_texto_do_servidor_diz_o_id_e_nao_manda_a_outra_janela(self):
        """The screen keeps its own copy of the server's first sentence (interface/gerenciar.js, with its English in
        i18n_en.js and a third copy in the node test); what follows is the screen's: the whole id and what to do for each
        phase of the manifest. In the local Windows mode the start of the Mesa goes to a hidden window, so the note no longer
        sends the person there."""
        nota = apagamento.PENDENTE.split(' Feche os programas')[0]
        copias = {'interface/gerenciar.js': f"  const PENDING = '{nota}';\n", 'interface/i18n_en.js': f'    "{nota}": "',
                  'testes/lixeira_apagar.cjs': f"const PENDENTE = '{nota}';\n"}
        for arquivo, linha in copias.items():
            with self.subTest(arquivo=arquivo):
                texto = (TESTES.parent / arquivo).read_bytes().decode('utf-8').replace('\r\n', '\n')
                self.assertIn(linha, texto)
                self.assertNotIn('indicado na partida da Mesa', texto)
        tela = (TESTES.parent / 'interface/gerenciar.js').read_text(encoding='utf-8')
        for fase in ('removendo', 'renomeando', 'conflito', 'manual'):
            self.assertIn(f"    {fase}: '", tela)
        self.assertIn('### Quarentena do apagamento', (TESTES.parent / 'deploy/BACKUP.md').read_text(encoding='utf-8'))

    def test_a_quarentena_vazia_que_sobrou_nao_prende_a_lixeira(self):
        # P84 (a), R3 (published): the empty folder holds nothing. Here it used to hold the item until the next start.
        vazia = self.root / 'casos' / apagamento.QUARENTENA / self.item['id']
        vazia.mkdir(parents=True)
        self.assertFalse(apagamento.pendente(self.root, self.item))
        self.assertEqual(apagamento._orfas(self.root.resolve()), [])
        avisos = '\n'.join(apagamento.avisos_da_subida(self.root))
        # Its own line, with the id (N1 of the Coruja in 6d0a0a9: it was counted with the ones "sem manifesto", which wait
        # for a person and are named one by one, and no line named it).
        self.assertIn(f"1 item(ns) com a pasta de quarentena vazia ({self.item['id']})", avisos,
                      'o livro de registros fecha até a partida tirar a pasta')
        self.assertNotIn('sem manifesto', avisos)
        self.assertNotIn('ESPERA uma pessoa', avisos)
        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {})
        self.assertFalse(vazia.exists())
        self.assertFalse(apagamento.pendente(self.root, self.item))
        self.assertEqual(apagamento.avisos_da_subida(self.root), [])

    def test_n2_a_orfa_que_e_link_ou_juncao_fica_e_o_alvo_tambem(self):
        alvo = self.root / 'casos/vazio_de_outro'
        alvo.mkdir()
        orfa = self.root / 'casos' / apagamento.QUARENTENA / ('d' * 32)
        orfa.parent.mkdir(parents=True)
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(alvo), str(orfa))
        else:
            os.symlink(alvo, orfa)
        self.addCleanup(lambda: os.path.lexists(orfa) and (os.rmdir(orfa) if os.name == 'nt' else os.unlink(orfa)))
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual(apagamento.retomar(self.root)['orfas'], 1)
        self.assertTrue(os.path.lexists(orfa) and alvo.is_dir())

    def test_o_rmdir_que_falha_no_fim_da_remocao_nao_segura_o_manifesto_e_a_partida_tira_a_vazia(self):
        # P84 (a), R3 (published): the quarantine left EMPTY holds nothing, so the manifest goes. Here it used to stay.
        rmdir = Path.rmdir

        def preso(caminho):
            if caminho.name == self.item['id']:
                raise PermissionError(13, 'Permission denied')
            return rmdir(caminho)
        with mock.patch.object(Path, 'rmdir', preso):
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertEqual(self.manifestos(), [])
        vazias = [p for p in self.quarentena()]
        self.assertTrue(vazias and all(p.is_dir() and p.name == self.item['id'] for p in vazias), 'só as pastas vazias do item')
        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {})
        self.assert_apagado_sem_sobra()

    def test_o_que_sobra_dentro_da_quarentena_no_fim_da_remocao_segura_o_manifesto(self):
        # Without the manifest, what is left would wait for ever: something inside is not the empty folder of the R3.
        gravar = apagamento._gravar_manifesto

        def com_sobra(root, manifesto):
            gravar(root, manifesto)
            if manifesto['fase'] == 'removendo':  # put there by someone else, outside what the manifest names
                (self.root / 'casos' / apagamento.QUARENTENA / self.item['id'] / 'alheio.txt').write_text('alheio', encoding='utf-8')
        with mock.patch.object(apagamento, '_gravar_manifesto', com_sobra), self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertIn('a quarentena não saiu inteira', '\n'.join(aviso.output))
        self.assertEqual([m['fase'] for m in self.manifestos()], ['removendo'])
        self.assertEqual([p.name for p in self.quarentena() if p.is_file()], ['alheio.txt'])
        self.assertEqual(apagamento._orfas(self.root.resolve()), [], 'com o manifesto, não é órfã')

    def test_a_orfa_e_vista_duas_vezes_um_apagamento_que_comeca_ou_termina_nao_e_orfa(self):
        nomes, chamadas = apagamento._nomes, []

        def com_outro_no_meio(pasta):
            achados = nomes(pasta)
            if Path(pasta).name == apagamento.QUARENTENA and Path(pasta).parent.name == 'casos':
                chamadas.append(1)
                achados = [*achados, 'a' * 32]  # seen in the listing; gone when looked at again
            return achados
        with mock.patch.object(apagamento, '_nomes', com_outro_no_meio):
            self.assertEqual(apagamento._orfas(self.root.resolve()), [])
        self.assertTrue(chamadas)

    def test_p1_a_listagem_das_conversas_que_falha_nao_vira_lista_vazia(self):
        scandir = os.scandir

        def negado(caminho='.'):
            if Path(caminho) == self.root.resolve() / 'conversas':
                raise PermissionError(13, 'Permission denied')
            return scandir(caminho)
        confirmacao = self.token()
        # P71 (a) (published): the refusal is ConversaIlegivel, with what to do, and the log says what could not be read.
        with mock.patch.object(apagamento.os, 'scandir', negado), self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
            with self.assertRaises(apagamento.ConversaIlegivel):
                apagamento.alcance(self.root, self.item['id'])
            with self.assertRaises(apagamento.ConversaIlegivel):
                apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')
        self.assertIn('a pasta conversas', '\n'.join(aviso.output))
        self.assert_inteiro_na_lixeira()

    def test_p2_so_nao_encontrado_e_ausente(self):
        arquivo = self.root / 'casos/catalogo.json'
        self.assertTrue(apagamento._existe(arquivo))
        self.assertFalse(apagamento._existe(arquivo / 'x'))
        self.assertFalse(apagamento._existe(self.root / 'nada'))
        for erro in (FileNotFoundError(2, 'x'), NotADirectoryError(20, 'x')):
            with mock.patch.object(apagamento.os, 'lstat', side_effect=erro):
                self.assertFalse(apagamento._existe(arquivo))
        for erro in (PermissionError(13, 'x'), OSError(5, 'x'), OSError(40, 'x'), TimeoutError(110, 'x')):
            with mock.patch.object(apagamento.os, 'lstat', side_effect=erro), self.assertRaises(OSError):
                apagamento._existe(arquivo)

    def com_a_remocao_lenta(self, resumo_esperado):
        """The start with every removal slowed down: it must remove nothing, and leave the cadastro lock free."""
        from cadastrar_documentos import _trava
        desfeito, removidos = os.unlink, []

        def devagar(caminho, *args, **kwargs):  # 70 files at 50 ms would hold the lock for seconds
            if na_quarentena(caminho):
                removidos.append(caminho)
                time.sleep(0.05)
            return desfeito(caminho, *args, **kwargs)
        self.addCleanup(apagamento.aguardar, 60)
        quarentena = sorted(self.quarentena())
        arquivos = {p: p.read_bytes() for p in quarentena if p.is_file()}
        self.assertGreater(len(arquivos), 30, 'o cenário tem arquivos para segurar a trava')
        with mock.patch('apagamento.os.unlink', side_effect=devagar), self.assertLogs('vlado.apagamento', 'WARNING'):
            resumo = apagamento.retomar(self.root, segundo_plano=True)
            self.assertEqual({k: v for k, v in resumo.items() if v}, resumo_esperado)
            inicio = time.monotonic()
            with _trava(self.root, espera=1.0):  # another taking of the lock gets it
                pass
            self.assertLess(time.monotonic() - inicio, 1.0)
            self.assertTrue(apagamento.aguardar(60))
        self.assertEqual(removidos, [])
        self.assertEqual(sorted(self.quarentena()), quarentena)
        self.assertEqual({p: p.read_bytes() for p in quarentena if p.is_file()}, arquivos)

    def test_remocao_de_um_ilegivel_fica_fora_da_trava(self):
        # The Coruja's proof of 22/11 (the files of an unreadable manifest were removed inside the lock): now none is.
        real, vezes = os.rename, [0]

        def cai_na_segunda(origem, destino):
            vezes[0] += 1
            if vezes[0] == 2:
                raise Queda()
            return real(origem, destino)
        for numero in range(70):
            (self.root / f'casos/alpha/derivados_extra/a_mais_{numero:02}.md').write_text('sintético', encoding='utf-8')
        with mock.patch('apagamento.os.rename', side_effect=cai_na_segunda), self.assertRaises(Queda):
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        (self.root / apagamento.MANIFESTOS / f'{self.item["id"]}.json').write_text('{quebrado', encoding='utf-8')
        # The first root renamed may be a small one: the whole quarantine counts.
        for numero in range(70):
            (self.quarentena()[0] / f'a_mais_{numero:02}.md').write_text('sintético', encoding='utf-8')
        self.com_a_remocao_lenta({'por_ler': 1, 'esperam': 1})
        self.assertEqual([i['id'] for i in lixeira.ativos(self.root)], [self.item['id']])
        self.assertTrue(self.no_catalogo())
        self.assertEqual(self.registros(), [])

    def test_manifesto_ilegivel_nao_apaga_nem_conclui_e_o_item_fica_pendente(self):
        # It used to conclude the deletion from the trash: B1 of the Coruja on 738a0ca (a read that fails deletes the original).
        real, vezes = os.rename, [0]

        def cai_na_segunda(origem, destino):
            vezes[0] += 1
            if vezes[0] == 2:
                raise Queda()
            return real(origem, destino)
        with mock.patch('apagamento.os.rename', side_effect=cai_na_segunda), self.assertRaises(Queda):
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        manifesto = self.root / apagamento.MANIFESTOS / f'{self.item["id"]}.json'
        bom = manifesto.read_bytes()
        for conteudo in (b'{quebrado', b'', b'\0' * len(bom), b'[]', b'null', b'\xff\xfe', b'{"fase": "removendo"}'):
            with self.subTest(conteudo=conteudo[:20]):
                manifesto.write_bytes(conteudo)
                antes = (self.retrato(), sorted(self.quarentena()), lixeira.ativos(self.root), self.no_catalogo())
                for _ in range(2):
                    with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'esperam': 1})
                    self.assertIn('nada é apagado nem concluído', '\n'.join(aviso.output))
                    self.assertEqual((self.retrato(), sorted(self.quarentena()), lixeira.ativos(self.root), self.no_catalogo()), antes)
                    self.assertEqual((manifesto.read_bytes(), self.registros()), (conteudo, []))
                    self.assertTrue(apagamento.marcar_pendentes(self.root, lixeira.ativos(self.root))[0]['apagamento_pendente'])
                    self.assertTrue(apagamento.pendente(self.root, {'id': 'f' * 32, 'caso': 'alpha'}), 'a apuração espera')
                    with self.assertRaises(ValueError):
                        apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        manifesto.write_bytes(bom)  # readable again: the next start puts the item back, whole
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assert_inteiro_na_lixeira()

    def test_partida_nunca_cai_e_tenta_de_novo_em_segundo_plano(self):
        import trava_cadastro
        chamadas, feito = [], threading.Event()

        def ocupada_na_primeira(root, **opcoes):
            chamadas.append(opcoes)
            if len(chamadas) == 1:
                raise trava_cadastro.TravaOcupada('trava de cadastro ocupada por outro processo')
            feito.set()
            return {'desfeitos': 0, 'concluidos': 0, 'orfas': 0, 'ilegiveis': 0}
        with mock.patch.object(apagamento, 'retomar', side_effect=ocupada_na_primeira), \
                self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertIsNone(apagamento.retomar_na_partida(self.root, intervalo=0.05))  # no exception
            self.assertTrue(feito.wait(5), 'a retomada não foi tentada de novo')
        self.assertEqual(chamadas[0].get('espera'), 2.0)  # the start waits little for the lock

    def test_quarentena_sem_manifesto_espera_e_o_resto_fica(self):
        orfa = self.root / 'casos' / apagamento.QUARENTENA / ('d' * 32) / '0'
        orfa.mkdir(parents=True)
        (orfa / 'sobra.txt').write_text('sobra sintética', encoding='utf-8')
        alheia = self.root / 'casos' / apagamento.QUARENTENA / 'nao-e-um-item'
        alheia.mkdir()
        for pasta_dos_manifestos in (False, True):
            if pasta_dos_manifestos:
                (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
            with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'orfas': 1, 'esperam': 1})
            self.assertEqual(len([linha for linha in aviso.output if 'd' * 32 in linha]), 1, 'uma linha por item')
            self.assertEqual((orfa / 'sobra.txt').read_text(encoding='utf-8'), 'sobra sintética')
        self.assertTrue(alheia.exists())  # not a name this module writes: left alone
        self.assertEqual(self.retrato(), self.antes)
        self.assertEqual((self.manifestos(), self.registros()), ([], []))  # nothing to record

    def test_remocao_de_quarentena_sem_manifesto_fica_fora_da_trava(self):
        # The Coruja's second proof of 22/11 (a leftover with no manifest was removed inside the lock): now it is not removed.
        sobra = self.root / 'conversas' / apagamento.QUARENTENA / ('e' * 32) / '0'
        sobra.mkdir(parents=True)
        for numero in range(70):
            (sobra / f'sobra_{numero:02}.txt').write_text('sobra sintética', encoding='utf-8')
        self.com_a_remocao_lenta({'orfas': 1, 'esperam': 1})
        self.assertEqual((self.manifestos(), self.registros()), ([], []))
        self.assertEqual(self.retrato(), self.antes)  # the item in the trash untouched


class ConflitoTest(Base):
    """A raiz recriada antes da retomada: o original não some (antes, o manifesto saía, a sobra da quarentena virava órfã e
    a mesma partida a apagava)."""

    def cair_depois_da(self, quantas):
        renomear, gravar, feitas = apagamento._renomear, apagamento._gravar_manifesto, []

        def sem_ponto_sem_volta(root, manifesto):  # everything renamed, and the crash comes before the phase is written
            if manifesto['fase'] == 'removendo':
                raise Queda
            gravar(root, manifesto)

        def caindo(root, origem, destino):
            if len(feitas) == quantas:
                raise Queda
            renomear(root, origem, destino)
            feitas.append(origem)
        alcance = apagamento.alcance(self.root, self.item['id'])
        with mock.patch.object(apagamento, '_renomear', caindo),                 mock.patch.object(apagamento, '_gravar_manifesto', sem_ponto_sem_volta), self.assertRaises(Queda):
            apagamento.apagar(self.root, self.item['id'], alcance['confirmacao'], quem='Admin')
        self.assertEqual(len(feitas), quantas)
        return feitas

    def guardado(self, origem):
        manifesto = ler_json(self.root / apagamento.MANIFESTOS / f"{self.item['id']}.json")
        return self.root / dict(map(tuple, manifesto['raizes']))[origem], manifesto

    def test_a_raiz_recriada_nao_custa_o_original_em_duas_partidas(self):
        for quantas in range(1, len([r for r in apagamento.alcance(self.root, self.item['id'])['raizes']
                                     if (self.root / r).exists()]) + 1):
            with self.subTest(quantas=quantas):
                inteiro = self.retrato()
                origem = self.cair_depois_da(quantas)[0]
                (self.root / origem).mkdir(parents=True)
                (self.root / origem / 'recriado.txt').write_text('recriado', encoding='utf-8')
                for _ in range(2):
                    with self.assertLogs('vlado.apagamento', 'WARNING'):
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'conflitos': 1, 'esperam': 1})
                    destino, manifesto = self.guardado(origem)
                    self.assertTrue(destino.is_dir(), 'o original segue guardado')
                    self.assertEqual(manifesto['fase'], apagamento.CONFLITO)
                    self.assertTrue(apagamento.pendente(self.root, self.item))
                    self.assertTrue(apagamento.marcar_pendentes(self.root, lixeira.ativos(self.root))[0]['apagamento_pendente'])
                    with self.assertRaises(ValueError):
                        apagamento.conferir_sem_pendencia(self.root, self.item)
                    outro = {'id': 'f' * 32, 'caso': 'alpha'}
                    self.assertTrue(apagamento.pendente(self.root, outro), 'outro item da mesma apuração também espera')
                # A person takes the recreated root out of the way: the next start puts the original back, whole.
                (self.root / origem / 'recriado.txt').unlink()
                (self.root / origem).rmdir()
                self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
                self.assertEqual(self.retrato(), inteiro)
                self.assertFalse(apagamento.pendente(self.root, self.item))

    def test_r2_a_origem_ou_o_destino_que_nao_e_do_item_espera_e_nada_se_move(self):
        self.cair_depois_da(1)
        caminho = self.root / apagamento.MANIFESTOS / f"{self.item['id']}.json"
        bom = ler_json(caminho)
        (origem, destino), resto = bom['raizes'][0], bom['raizes'][1:]
        volume, (outro_caso, outra_conversa) = origem.split('/')[0], ('gama', 'd' * 32)
        pares = {'sobe': ['../../fora', destino], 'sobe no meio': [f'{volume}/x/../../fora', destino], 'absoluta': ['/tmp/fora', destino],
                 'unidade': ['C:/fora', destino], 'outro caso': [f'casos/{outro_caso}', destino],
                 'rodadas de outro caso': [f'execucoes/{outro_caso}', destino], 'dentro do caso': ['casos/alpha/manifesto.json', destino],
                 'a própria quarentena': [f'casos/{apagamento.QUARENTENA}/alpha.json', destino], 'a lixeira': ['lixeira/registro.json', destino],
                 'conversa fora do formato': ['conversas/x', destino], 'vazia': ['', destino], 'catálogo': ['casos/catalogo.json', destino],
                 'destino que sobe': [origem, f'{volume}/{apagamento.QUARENTENA}/{self.item["id"]}/../x'],
                 'destino de outro volume': [origem, destino.replace(volume, 'conversas' if volume != 'conversas' else 'casos', 1)],
                 'destino mais fundo': [origem, destino + '/x'], 'destino sem parte': [origem, destino.rsplit('/', 1)[0]],
                 'destino de outro item': [origem, f'{volume}/{apagamento.QUARENTENA}/{"b" * 32}/0'], 'destino nulo': [origem, None]}
        for nome, par in pares.items():
            with self.subTest(nome=nome):
                escrever_json(caminho, {**bom, 'raizes': [par, *resto]})
                antes = self.tudo()
                with self.assertLogs('vlado.apagamento', 'WARNING'):
                    self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'esperam': 1})
                self.assertEqual(self.tudo(), antes)
                self.assertFalse((self.root.parent / 'fora').exists())
        for nome, raizes in (('origem repetida', [[origem, destino], [origem, destino[:-1] + '9']]),
                             ('destino repetido', [[origem, destino], [f'conversas/{outra_conversa}', destino]])):
            with self.subTest(nome=nome):
                escrever_json(caminho, {**bom, 'raizes': raizes})
                with self.assertLogs('vlado.apagamento', 'WARNING'):
                    self.assertEqual(apagamento.retomar(self.root)['por_ler'], 1)
        for nome, item in (('caso fora do formato', {'caso': '../x'}), ('caso nulo', {'caso': None}), ('tipo', {'tipo': 'x'}),
                           ('conversa que não é a dela', {'tipo': 'conversa', 'conversa': 'd' * 32}), ('rodada', {'tipo': 'rodada', 'rodada': 'R001'})):
            with self.subTest(nome=nome):
                escrever_json(caminho, {**bom, 'item': {**bom['item'], **item}})
                with self.assertLogs('vlado.apagamento', 'WARNING'):
                    self.assertEqual(apagamento.retomar(self.root)['por_ler'], 1)
        escrever_json(caminho, bom)
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)

    def test_r2_o_nome_que_se_le_como_padrao_nao_alcanca_a_quarentena_de_outro_item_nem_derruba_a_partida(self):
        """O nome do arquivo entra na conferência do destino como está escrito. Lido como expressão regular, ``[a-f0-9]{32}``
        valeria para a quarentena de QUALQUER item (e o original deste iria parar na pasta de outra apuração), e ``a(`` lançava
        ``re.error``, que ninguém trata: a partida de todos caía."""
        self.cair_depois_da(1)
        do_item = ler_json(self.root / apagamento.MANIFESTOS / f"{self.item['id']}.json")['raizes'][0]
        volume = do_item[0].split('/')[0]
        self.assertEqual(volume, 'casos', 'controle: a primeira raiz do caso é a pasta dele')
        for nome in ('[a-f0-9]{32}', 'a('):
            escrever_json(self.root / apagamento.MANIFESTOS / f'{nome}.json', {
                'item': {'id': nome, 'tipo': 'caso', 'caso': 'gama'}, 'fase': 'renomeando', 'raizes': [['casos/gama', do_item[1]]]})
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'desfeitos': 1, 'por_ler': 2, 'esperam': 2})
        self.assertFalse((self.root / 'casos/gama').exists(), 'o original não foi para a pasta de outra apuração')
        self.assertEqual(self.retrato(), self.antes)
        self.assertEqual(sorted(m['item']['id'] for m in self.manifestos()), ['[a-f0-9]{32}', 'a('], 'os dois esperam uma pessoa')

    def test_r2_o_manifesto_de_todo_tipo_de_item_que_o_programa_grava_passa(self):
        """Controle: o que ``apagar`` grava para caso, conversa e rodada se lê de volta."""
        gravados, gravar = [], apagamento._gravar_manifesto

        def lendo(root, manifesto):
            gravar(root, manifesto)
            gravados.append((manifesto['item']['tipo'], apagamento._ler_manifesto(apagamento._manifesto(root, manifesto['item']['id']))))
        for pasta in apagamento.DE_APOIO:  # each file kept of the case outside its folder: the notice of secrecy, the book's card
            (self.root / pasta).mkdir()
            (self.root / pasta / 'alpha.json').write_text('{}', encoding='utf-8')
        itens = [lixeira.adicionar(self.root, 'rodada', 'alpha', 'Rodada', rodada='R001'),
                 lixeira.adicionar(self.root, 'conversa', 'alpha', 'Conversa', conversa=CHAT, rodadas=['R001']), self.item]
        with mock.patch.object(apagamento, '_gravar_manifesto', lendo):
            for item in itens:
                apagamento.apagar(self.root, item['id'], apagamento.alcance(self.root, item['id'])['confirmacao'], quem='Admin')
        self.assertEqual([tipo for tipo, _ in gravados], [t for t in ('rodada', 'conversa', 'caso') for _ in range(2)])
        self.assertEqual(apagamento.DE_APOIO, ('casos/.aviso_sigilo', 'casos/.livro'))
        for pasta in apagamento.DE_APOIO:
            self.assertIn(f'{pasta}/alpha.json', [o for o, _ in gravados[-1][1]['raizes']])
            self.assertEqual(list((self.root / pasta).iterdir()), [], 'foi com a apuração')
        for tipo, manifesto in gravados[:4]:  # only the whole case takes them: a round or a conversation of it does not
            self.assertFalse([o for o, _ in manifesto['raizes'] if o.startswith('casos/')], tipo)
        self.assertEqual(self.retrato(), {})

    def test_a_ficha_do_livro_sai_antes_da_pasta_e_recriada_no_meio_nao_custa_a_original(self):
        """A condição da Viga para a ficha entrar em ``_escopo`` (plano do livro de registros, v3.1): queda em cada renomeação,
        com e sem a ficha recriada no meio. A ficha sai antes da pasta: com a queda logo depois, a apuração está no lugar e sem
        ficha, e a resposta para o livro tem de ser «sim» (em apagamento), nunca a de uma apuração que nunca foi ativada.
        Recriada antes da retomada, a original ficava na quarentena, o manifesto saía, e a partida seguinte a apagava como
        órfã: agora o apagamento fica em conflito, com a original guardada, até uma pessoa tirar a recriada do caminho."""
        ficha = self.root / 'casos/.livro/alpha.json'
        ficha.parent.mkdir()
        ficha.write_text('{"ficha": "original"}', encoding='utf-8')
        (ficha.parent / 'beta.json').write_text('{"ficha": "de outra apuração"}', encoding='utf-8')
        (ficha.parent / '.ficha.tmp').write_text('{}', encoding='utf-8')  # the card's temporary file: of no case
        total = len([r for r in apagamento.alcance(self.root, self.item['id'])['raizes'] if (self.root / r).exists()])
        self.assertEqual(total, 4, 'controle: a ficha, a pasta, a conversa e as rodadas')
        for quantas in range(1, total + 1):
            for recriada in (False, True):
                with self.subTest(quantas=quantas, recriada=recriada):
                    feitas = self.cair_depois_da(quantas)
                    self.assertEqual(feitas[0], 'casos/.livro/alpha.json', 'a ficha é a primeira a sair')
                    self.assertFalse(ficha.exists())
                    self.assertEqual((self.root / 'casos/alpha').is_dir(), quantas == 1, 'com uma só, a apuração segue no lugar')
                    self.assertEqual(apagamento.pendente_do_caso(self.root, 'alpha'), 'sim')
                    self.assertEqual(apagamento.pendente_dos_casos(self.root, ['alpha', 'beta']), {'alpha': 'sim', 'beta': 'nao'})
                    if recriada:
                        ficha.write_text('{"ficha": "recriada"}', encoding='utf-8')
                        for _ in range(2):
                            with self.assertLogs('vlado.apagamento', 'WARNING'):
                                self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'conflitos': 1, 'esperam': 1})
                            guardada, manifesto = self.guardado('casos/.livro/alpha.json')
                            self.assertEqual(guardada.read_text(encoding='utf-8'), '{"ficha": "original"}')
                            self.assertEqual(manifesto['fase'], apagamento.CONFLITO)
                            self.assertEqual(ficha.read_text(encoding='utf-8'), '{"ficha": "recriada"}')
                            self.assertEqual(self.retrato(), self.antes, 'o resto da apuração voltou ao lugar')
                            self.assertEqual(apagamento.pendente_do_caso(self.root, 'alpha'), 'sim')
                        ficha.unlink()  # a person takes the recreated card out of the way: the next start puts the original back
                    self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
                    self.assertEqual(ficha.read_text(encoding='utf-8'), '{"ficha": "original"}')
                    self.assert_inteiro_na_lixeira()
                    self.assertEqual(apagamento.pendente_do_caso(self.root, 'alpha'), 'nao')
        self.assertEqual(apagamento.apagar(self.root, self.item['id'], self.token(), quem='Admin')['estado'], 'apagado')
        self.assert_apagado_sem_sobra()
        self.assertEqual(sorted(p.name for p in ficha.parent.iterdir()), ['.ficha.tmp', 'beta.json'], 'só a ficha da apuração apagada')

    def test_r2_um_manifesto_que_nao_se_desfaz_nao_segura_os_outros(self):
        self.cair_depois_da(1)
        inteiro_depois = {**self.antes}
        for nome in ('0' * 32, 'f' * 32):  # before and after the good one, in the order they are read
            (self.root / apagamento.MANIFESTOS / f'{nome}.json').write_text(json.dumps({
                'item': {'id': nome, 'tipo': 'caso', 'caso': 'gama'}, 'fase': 'renomeando',
                'raizes': [['../../fora', f'casos/{apagamento.QUARENTENA}/{nome}/0']]}), encoding='utf-8')
            (self.root / 'casos' / apagamento.QUARENTENA / nome / '0').mkdir(parents=True)
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assertEqual(self.retrato(), inteiro_depois)

    def test_r2_o_valueerror_de_um_item_nao_segura_os_outros(self):
        """A path that leaves the data folder (a quarantine that is a link) is a ValueError, and only of that item."""
        self.cair_depois_da(1)
        outro = '0' * 32
        (self.root / apagamento.MANIFESTOS / f'{outro}.json').write_text(json.dumps({
            'item': {'id': outro, 'tipo': 'caso', 'caso': 'gama'}, 'fase': 'renomeando',
            'raizes': [['casos/gama', f'casos/{apagamento.QUARENTENA}/{outro}/0']]}), encoding='utf-8')
        desfazer = apagamento._desfazer

        def lanca(root, raizes):
            if any('gama' in origem for origem, _ in raizes):
                raise ValueError('Caminho fora do projeto')
            desfazer(root, raizes)
        with mock.patch.object(apagamento, '_desfazer', lanca), self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assertEqual(self.retrato(), self.antes)
        self.assertTrue((self.root / apagamento.MANIFESTOS / f'{outro}.json').exists())

    def test_r2_as_listas_que_falham_num_item_nao_seguram_os_outros_e_a_partida_tenta_de_novo(self):
        self.cair_depois_da(1)
        outro = '0' * 32
        (self.root / apagamento.MANIFESTOS / f'{outro}.json').write_text(json.dumps({
            'item': {'id': outro, 'tipo': 'caso', 'caso': 'gama'}, 'fase': 'removendo', 'quem': 'x', 'raizes': [],
            'resumo': {'conversas': [], 'rodadas': [], 'categorias': {}, 'totais': {}, 'confirmacao': 'a' * 64}}), encoding='utf-8')
        with mock.patch.object(apagamento, '_concluir_registros', side_effect=PermissionError(13, 'x')), \
                self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaises(PermissionError):
            apagamento.retomar(self.root)
        self.assertEqual(self.retrato(), self.antes, 'o outro item voltou, na mesma passada')
        self.assertTrue((self.root / apagamento.MANIFESTOS / f'{outro}.json').exists())

    def test_cada_raiz_recriada_sozinha_vira_conflito(self):
        """Não só a primeira: a mutação que olha uma raiz só em ``_sobrou`` passava verde (Coruja)."""
        total = len([r for r in apagamento.alcance(self.root, self.item['id'])['raizes'] if (self.root / r).exists()])
        self.assertGreater(total, 1)
        for qual in range(total):
            with self.subTest(qual=qual):
                inteiro = self.retrato()
                origem = self.cair_depois_da(total)[qual]
                (self.root / origem).mkdir(parents=True)
                (self.root / origem / 'recriado.txt').write_text('recriado', encoding='utf-8')
                for _ in range(2):
                    with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                        self.assertEqual(apagamento.retomar(self.root)['conflitos'], 1)
                    self.assertIn(apagamento.NAO_TIRE_O_MANIFESTO, '\n'.join(aviso.output))
                    self.assertTrue(self.guardado(origem)[0].is_dir())
                (self.root / origem / 'recriado.txt').unlink()
                (self.root / origem).rmdir()
                self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
                self.assertEqual(self.retrato(), inteiro)

    def test_o_par_em_que_nem_origem_nem_destino_existem_espera(self):
        """Um volume que aparece vazio: o manifesto é o único mapa, e não sai (P2 da Coruja). Com o volume de volta, tudo volta."""
        total = len([r for r in apagamento.alcance(self.root, self.item['id'])['raizes'] if (self.root / r).exists()])
        for fase in ('renomeando', apagamento.CONFLITO):
            for qual in range(total):
                with self.subTest(fase=fase, qual=qual):
                    inteiro = self.retrato()
                    origem = self.cair_depois_da(total)[qual]
                    destino, manifesto = self.guardado(origem)
                    caminho = self.root / apagamento.MANIFESTOS / f"{self.item['id']}.json"
                    escrever_json(caminho, {**manifesto, 'fase': fase})
                    fora = self.root / 'fora_do_volume'
                    destino.rename(fora)
                    for _ in range(2):
                        with self.assertLogs('vlado.apagamento', 'WARNING'):
                            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'sem_par': 1, 'esperam': 1})
                        self.assertTrue(caminho.exists())
                        self.assertTrue(apagamento.pendente(self.root, self.item))
                        self.assertIn('não está no lugar nem na quarentena', '\n'.join(apagamento.avisos_da_subida(self.root)))
                    destino.parent.mkdir(parents=True, exist_ok=True)
                    fora.rename(destino)
                    self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
                    self.assertEqual(self.retrato(), inteiro)

    def nas_duas_fases(self):
        """O item em renomeando e, depois, em conflito, sempre com uma raiz recriada no lugar do original."""
        origem = self.cair_depois_da(1)[0]
        (self.root / origem).mkdir(parents=True)
        (self.root / origem / 'recriado.txt').write_text('recriado', encoding='utf-8')
        yield 'renomeando', origem
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            apagamento.retomar(self.root)
        self.assertEqual(self.guardado(origem)[1]['fase'], apagamento.CONFLITO)
        yield apagamento.CONFLITO, origem

    def tudo(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for volume in (*apagamento.VOLUMES, 'lixeira')
                for p in sorted((self.root / volume).rglob('*')) if p.is_file() and p.name != '.cadastro.trava'}

    def test_uma_leitura_que_falha_uma_vez_e_repetida_e_nada_se_perde(self):
        for fase, origem in self.nas_duas_fases():
            for erro in (PermissionError(13, 'x'), OSError(5, 'x'), json.JSONDecodeError('x', '', 0)):
                with self.subTest(fase=fase, erro=erro):
                    antes, vezes, ler = self.tudo(), [], apagamento._ler_estrito

                    def falha_uma_vez(caminho, erro=erro, ler=ler, vezes=vezes):
                        if Path(caminho).parent.name == '.apagando':
                            vezes.append(1)
                            if len(vezes) == 1:
                                raise erro
                        return ler(caminho)
                    with mock.patch.object(apagamento, '_ler_estrito', falha_uma_vez), self.assertLogs('vlado.apagamento', 'WARNING'):
                        resumo = apagamento.retomar(self.root)
                    self.assertGreater(len(vezes), 1, 'a leitura foi repetida')
                    self.assertEqual({k: v for k, v in resumo.items() if v}, {'conflitos': 1, 'esperam': 1})
                    depois = self.tudo()
                    sem_o_manifesto = lambda t: {k: v for k, v in t.items() if not k.startswith('lixeira/.apagando')}  # noqa: E731
                    self.assertEqual(sem_o_manifesto(depois), sem_o_manifesto(antes))

    def test_uma_leitura_que_nunca_da_certo_deixa_tudo_como_esta(self):
        for fase, _ in self.nas_duas_fases():
            with self.subTest(fase=fase):
                antes, ler = self.tudo(), apagamento._ler_estrito

                def falha(caminho, ler=ler):
                    if Path(caminho).parent.name == '.apagando':
                        raise PermissionError(13, 'x')
                    return ler(caminho)
                with mock.patch.object(apagamento, '_ler_estrito', falha):
                    with self.assertLogs('vlado.apagamento', 'WARNING'):
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'esperam': 1})
                    self.assertTrue(apagamento.pendente(self.root, self.item))
                self.assertEqual(self.tudo(), antes)

    def test_o_manifesto_zerado_ou_de_outra_forma_deixa_tudo_como_esta(self):
        for fase, origem in self.nas_duas_fases():
            caminho = self.root / apagamento.MANIFESTOS / f"{self.item['id']}.json"
            bom, dados = caminho.read_bytes(), ler_json(caminho)
            formas = {'zerado': b'\0' * len(bom), 'vazio': b'', 'fase desconhecida': {**dados, 'fase': 'fase_nova'},
                      'sem raizes': {k: v for k, v in dados.items() if k != 'raizes'},
                      'raizes que nao sao lista': {**dados, 'raizes': {}},
                      'outro item': {**dados, 'item': {**dados['item'], 'id': 'b' * 32}},
                      'raiz fora da quarentena': {**dados, 'raizes': [['casos/alpha', 'casos/alpha']]}}
            for nome, forma in formas.items():
                with self.subTest(fase=fase, forma=nome):
                    caminho.write_bytes(forma if isinstance(forma, bytes) else json.dumps(forma).encode())
                    antes = self.tudo()
                    with self.assertLogs('vlado.apagamento', 'WARNING'):
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'esperam': 1})
                    self.assertEqual(self.tudo(), antes)
                    self.assertTrue(apagamento.pendente(self.root, self.item))
            caminho.write_bytes(bom)

    def test_a_pasta_dos_manifestos_que_nao_se_lista_nao_vira_pasta_vazia(self):
        """Path.glob engole o PermissionError: toda quarentena pareceria órfã, e seria apagada."""
        for fase, _ in self.nas_duas_fases():
            with self.subTest(fase=fase):
                antes, scandir = self.tudo(), os.scandir

                def negado(caminho='.', scandir=scandir):
                    if Path(caminho) == self.root.resolve() / apagamento.MANIFESTOS:
                        raise PermissionError(13, 'Permission denied')
                    return scandir(caminho)
                with mock.patch.object(apagamento.os, 'scandir', negado):
                    with self.assertRaises(PermissionError):
                        apagamento.retomar(self.root)
                    self.assertTrue(apagamento.pendente(self.root, self.item))
                    self.assertTrue(apagamento.marcar_pendentes(self.root, [self.item])[0]['apagamento_pendente'])
                self.assertEqual(self.tudo(), antes)

    def test_o_original_que_nao_se_ve_por_um_instante_nao_conta_como_ausente(self):
        """os.path.lexists responde falso a qualquer erro: o manifesto sairia e o original viraria órfão."""
        for fase, origem in self.nas_duas_fases():
            for cego in ('original guardado', 'lugar ocupado'):
                with self.subTest(fase=fase, cego=cego):
                    alvo = (self.guardado(origem)[0] if cego == 'original guardado' else self.root / origem)
                    alvo = alvo.parent.resolve() / alvo.name
                    antes, lstat = self.tudo(), os.lstat

                    def negado(caminho, *a, alvo=alvo, lstat=lstat, **k):
                        if os.fspath(caminho) == os.fspath(alvo):
                            raise PermissionError(13, 'Permission denied')
                        return lstat(caminho, *a, **k)
                    with mock.patch.object(apagamento.os, 'lstat', negado), self.assertLogs('vlado.apagamento', 'WARNING'):
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {})
                    self.assertEqual(self.tudo(), antes)

    def test_muitos_manifestos_ilegiveis_nao_seguram_a_trava(self):
        (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
        for n in range(50):
            (self.root / apagamento.MANIFESTOS / f'{n:032x}.json').write_bytes(b'{')
        esperas = []
        with mock.patch.object(apagamento, 'time', mock.Mock(sleep=esperas.append, monotonic=time.monotonic)),                 self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual(apagamento.retomar(self.root)['por_ler'], 50)
        self.assertLess(sum(esperas), 2.5)
        self.assertEqual(len(esperas), apagamento.REPETIDAS * (apagamento.LEITURAS - 1))

    def test_o_conflito_criado_pela_retomada_em_segundo_plano_tambem_se_anuncia(self):
        """R3 da Coruja sobre o fd91262: a partida já imprimiu os avisos quando a nova tentativa acha o conflito."""
        import trava_cadastro
        origem = self.cair_depois_da(1)[0]
        (self.root / origem).mkdir(parents=True)
        retomar, vezes = apagamento.retomar, []

        def ocupada_na_primeira(root, **opcoes):
            vezes.append(1)
            if len(vezes) == 1:
                raise trava_cadastro.TravaOcupada('trava de cadastro ocupada por outro processo')
            return retomar(root, **opcoes)
        with mock.patch.object(apagamento, 'retomar', ocupada_na_primeira), self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
            self.assertIsNone(apagamento.retomar_na_partida(self.root, intervalo=0.05))
            limite = time.monotonic() + 20
            while time.monotonic() < limite and 'em CONFLITO' not in '\n'.join(aviso.output):
                time.sleep(0.05)
        self.assertIn('em CONFLITO', '\n'.join(aviso.output))

    def cego_na_vez(self, alvo, vez):
        """os.lstat that fails for ``alvo`` only at its ``vez``-th look (a moment), and what it saw."""
        lstat, olhares, alvo = os.lstat, [], os.fspath(alvo.parent.resolve() / alvo.name)

        def negado(caminho, *a, **k):
            if os.fspath(caminho) == alvo:
                olhares.append(1)
                if len(olhares) == vez:
                    raise PermissionError(13, 'Permission denied')
            return lstat(caminho, *a, **k)
        return mock.patch.object(apagamento.os, 'lstat', negado), olhares

    def test_um_olhar_que_falha_uma_vez_so_nunca_custa_o_original(self):
        """Falha de um instante em cada olhar, e não permanente: com a permanente, a conferência seguinte encobre a anterior."""
        for fase, origem in self.nas_duas_fases():
            destino = self.guardado(origem)[0]
            for alvo in (destino, self.root / origem):
                for vez in (1, 2, 3):
                    with self.subTest(fase=fase, alvo=alvo.name, vez=vez):
                        arquivos = {p: p.read_bytes() for p in destino.rglob('*') if p.is_file()}
                        self.assertTrue(arquivos)
                        remendo, _ = self.cego_na_vez(alvo, vez)
                        with remendo, mock.patch.object(apagamento, '_renomear', side_effect=AssertionError('por cima do recriado')), \
                                mock.patch.object(apagamento.log, 'warning'):
                            apagamento.retomar(self.root)
                        self.assertEqual({p: p.read_bytes() for p in destino.rglob('*') if p.is_file()}, arquivos)
                        self.assertTrue((self.root / apagamento.MANIFESTOS / f"{self.item['id']}.json").exists(), 'o mapa fica')
                        self.assertTrue((self.root / origem / 'recriado.txt').exists())

    def test_o_destino_que_nao_se_ve_ao_desfazer_nao_conta_como_nada_a_devolver(self):
        """Mutação viva no parecer da Coruja sobre o 8008380 (``_desfazer`` com os.path.lexists no destino). A parte que está na
        quarentena e não se vê por um instante não é "nada a devolver": pulada, a partida tirava o manifesto, e o original
        ficava na quarentena sem mapa, com o item pela metade na lixeira. Aqui nenhuma raiz foi recriada: é só a volta."""
        feitas = self.cair_depois_da(2)
        destino = self.guardado(feitas[0])[0]
        remendo, olhares = self.cego_na_vez(destino, 1)
        with remendo, self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {}, 'nada desfeito, e nada à espera de uma pessoa')
        self.assertTrue(olhares)
        self.assertIn('renomeação não desfeita', '\n'.join(aviso.output))
        self.assertEqual([m['fase'] for m in self.manifestos()], ['renomeando'], 'o mapa fica para a próxima partida')
        self.assertTrue(destino.exists(), 'o original segue na quarentena')
        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'desfeitos': 1})
        self.assert_inteiro_na_lixeira()

    def test_o_manifesto_que_nao_se_ve_nao_faz_da_quarentena_uma_orfa(self):
        """Mutação viva no parecer da Coruja sobre o 8008380 (``_orfas`` com os.path.lexists no manifesto). "Não deu para ver se
        o manifesto está lá" não é "sem manifesto": a quarentena de um item que tem manifesto não vira órfã, e a partida diz
        que não conseguiu olhar."""
        self.cair_depois_da(1)
        caminho = self.root / apagamento.MANIFESTOS / f"{self.item['id']}.json"
        caminho.write_bytes(b'{')  # it waits for a person, with the original in its quarantine
        lstat, cego = os.lstat, os.fspath(caminho.parent.resolve() / caminho.name)

        def negado(visto, *a, **k):
            if os.fspath(visto) == cego:
                raise PermissionError(13, 'Permission denied')
            return lstat(visto, *a, **k)
        with mock.patch.object(apagamento, 'ESPERA_S', 0):
            with mock.patch.object(apagamento.os, 'lstat', negado):
                with self.assertRaises(PermissionError):
                    apagamento._orfas(self.root.resolve())
                with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                    self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'esperam': 1})
            self.assertIn('quarentena que não se lista', '\n'.join(aviso.output))
            self.assertNotIn('sem manifesto', '\n'.join(aviso.output))
            self.assertEqual(apagamento._orfas(self.root.resolve()), [], 'controle: com o manifesto à vista, não é órfã')
        self.assertTrue(self.quarentena(), 'nada foi tirado da quarentena')

    def test_apagar_nao_deixa_de_fora_a_raiz_que_nao_se_ve_depois_de_conferir_o_alcance(self):
        confirmacao, alcance, conferido = self.token(), apagamento.alcance, []
        raiz = os.fspath(self.root.resolve() / next(r for r in alcance(self.root, self.item['id'])['raizes'] if (self.root / r).exists()))
        lstat = os.lstat

        def confere(*a, **k):
            achado = alcance(*a, **k)
            conferido.append(1)
            return achado

        def negado(caminho, *a, **k):
            if conferido and os.fspath(caminho) == raiz:
                raise PermissionError(13, 'Permission denied')
            return lstat(caminho, *a, **k)
        with mock.patch.object(apagamento, 'alcance', confere), mock.patch.object(apagamento.os, 'lstat', negado), \
                self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaises(ValueError) as recusa:
            apagamento.apagar(self.root, self.item['id'], confirmacao, quem='Admin')
        self.assertIsInstance(recusa.exception.__cause__, PermissionError)  # told as a fixed refusal now (N2), and nothing moved
        self.assertTrue(str(recusa.exception).startswith(apagamento.NADA_APAGADO))
        self.assert_inteiro_na_lixeira()

    def test_o_alcance_nao_omite_a_raiz_que_nao_se_ve(self):
        raiz = next(r for r in apagamento.alcance(self.root, self.item['id'])['raizes'] if (self.root / r).exists())
        remendo, olhares = self.cego_na_vez(self.root / raiz, 1)
        with remendo, self.assertRaises(PermissionError):
            apagamento.alcance(self.root, self.item['id'])
        self.assertTrue(olhares)

    def test_a_parte_que_sumiu_durante_o_proprio_apagar_nao_tira_o_manifesto(self):
        renomear, feitas, confirmacao = apagamento._renomear, [], self.token()
        fora = self.root / 'fora_do_volume'

        def falha_na_segunda(root, origem, destino):
            if len(feitas) == 1:
                (self.root / feitas[0]).rename(fora)  # the volume of the first one is gone
                feitas.append(None)
                raise OSError(13, 'Permission denied')
            renomear(root, origem, destino)
            feitas.append(destino)
        with mock.patch.object(apagamento, '_renomear', falha_na_segunda), self.assertLogs('vlado.apagamento', 'WARNING'), \
                self.assertRaisesRegex(ValueError, 'parte do item já tinha'):
            apagamento.apagar(self.root, self.item['id'], confirmacao, quem='Admin')
        self.assertEqual([m['fase'] for m in self.manifestos()], ['renomeando'])
        self.assertTrue(apagamento.pendente(self.root, self.item))
        (self.root / feitas[0]).parent.mkdir(parents=True, exist_ok=True)
        fora.rename(self.root / feitas[0])
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assert_inteiro_na_lixeira()

    def test_a_gravacao_do_manifesto_vai_ao_disco_antes_de_trocar_o_nome(self):
        passos, fsync, replace = [], os.fsync, os.replace
        with mock.patch.object(apagamento.os, 'fsync', lambda f: passos.append('fsync') or fsync(f)), \
                mock.patch.object(apagamento.os, 'replace', lambda *a: passos.append('replace') or replace(*a)):
            apagamento._gravar_manifesto(self.root, {'item': {'id': 'a' * 32}, 'fase': 'renomeando', 'raizes': []})
        self.assertEqual(passos, ['fsync', 'replace', *(['fsync'] if apagamento.PASTA_TEM_FSYNC else [])])  # and the folder, where it can be
        self.assertEqual([p.name for p in (self.root / apagamento.MANIFESTOS).iterdir()], ['a' * 32 + '.json'])

    def com_fsync_da_pasta(self, erro):
        """Simulated in any system: the folder's descriptor is a fake one, and only its fsync answers ``erro``."""
        import errno
        fsync, fechar, abrir, falso, abertas, fechadas = os.fsync, os.close, os.open, 987654, [], []

        def abre(caminho, modo, *a, **k):
            if Path(caminho) == self.root.resolve() / apagamento.MANIFESTOS:
                abertas.append(caminho)
                return falso
            return abrir(caminho, modo, *a, **k)

        def fsync_da_pasta(descritor):
            if descritor != falso:
                return fsync(descritor)
            if erro is not None:
                raise OSError(getattr(errno, erro), erro)

        def fecha(descritor):
            return fechadas.append(descritor) if descritor == falso else fechar(descritor)
        pilha = contextlib.ExitStack()
        for remendo in (mock.patch.object(apagamento, 'PASTA_TEM_FSYNC', True), mock.patch.object(apagamento.os, 'open', abre),
                        mock.patch.object(apagamento.os, 'fsync', fsync_da_pasta), mock.patch.object(apagamento.os, 'close', fecha)):
            pilha.enter_context(remendo)
        return pilha, abertas, fechadas

    def test_r5_a_pasta_sem_fsync_nao_impede_o_apagamento_e_o_aviso_diz_que_a_garantia_nao_existe(self):
        for erro in ('EINVAL', 'ENOTSUP'):
            with self.subTest(erro=erro):
                fx = Ambiente()
                self.addCleanup(fx.cleanup)
                self.root, item = fx.root, lixeira.adicionar(fx.root, 'caso', 'alpha', 'Alpha')
                confirmacao = apagamento.alcance(fx.root, item['id'])['confirmacao']
                pilha, abertas, fechadas = self.com_fsync_da_pasta(erro)
                with pilha, self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                    self.assertEqual(apagamento.apagar(fx.root, item['id'], confirmacao, quem='Admin')['estado'], 'apagado')
                self.assertEqual(len(abertas), 2, 'a fase renomeando e a removendo')
                self.assertEqual(len(fechadas), 2, 'o descritor não vaza')
                self.assertIn('não há garantia', '\n'.join(aviso.output))
                self.assertIn(erro, '\n'.join(aviso.output))
                self.assertFalse((fx.root / 'casos/alpha').exists())

    def test_r5_qualquer_outro_erro_da_pasta_segue_fatal_e_nada_e_movido(self):
        for erro in ('EIO', 'ENOSPC', 'EACCES', 'EBADF', 'EROFS'):
            with self.subTest(erro=erro):
                fx = Ambiente()
                self.addCleanup(fx.cleanup)
                self.root, item = fx.root, lixeira.adicionar(fx.root, 'caso', 'alpha', 'Alpha')
                confirmacao = apagamento.alcance(fx.root, item['id'])['confirmacao']
                pilha, _, fechadas = self.com_fsync_da_pasta(erro)
                with pilha, self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaises(ValueError) as recusa:
                    apagamento.apagar(fx.root, item['id'], confirmacao, quem='Admin')
                # Not the raw error any more (N2). Nothing was moved, so the manifest that got its name before the folder
                # refused maps nothing and goes with the refusal: the item is free at once, not held until the next start.
                self.assertTrue(str(recusa.exception).startswith(apagamento.NADA_APAGADO), str(recusa.exception))
                self.assertEqual(recusa.exception.__cause__.errno, getattr(errno, erro))
                self.assertTrue(fechadas)
                self.assertTrue((fx.root / 'casos/alpha').exists())
                self.assertEqual(list((fx.root / apagamento.MANIFESTOS).iterdir()), [])
                self.assertFalse(apagamento.pendente(fx.root, item))
                self.assertEqual({k: v for k, v in apagamento.retomar(fx.root).items() if v}, {})

    def test_r5_a_pasta_que_aceita_fsync_nao_avisa(self):
        pilha, abertas, fechadas = self.com_fsync_da_pasta(None)
        with pilha, mock.patch.object(apagamento.log, 'warning') as aviso:
            apagamento._gravar_manifesto(self.root, {'item': {'id': 'a' * 32}, 'fase': 'renomeando', 'raizes': []})
        self.assertEqual((len(abertas), len(fechadas), aviso.called), (1, 1, False))

    def test_apagar_nao_comeca_sem_ver_uma_das_raizes(self):
        confirmacao = self.token()
        raiz = os.fspath(self.root.resolve() / apagamento.alcance(self.root, self.item['id'])['raizes'][0])
        existe = apagamento._existe

        def cego(caminho):
            if os.fspath(caminho) == raiz:
                raise PermissionError(13, 'Permission denied')
            return existe(caminho)
        with mock.patch.object(apagamento, '_existe', cego), self.assertLogs('vlado.apagamento', 'WARNING'), \
                self.assertRaises(ValueError) as recusa:
            apagamento.apagar(self.root, self.item['id'], confirmacao, quem='Admin')
        self.assertIsInstance(recusa.exception.__cause__, PermissionError)  # told as a fixed refusal now (N2)
        self.assertTrue(str(recusa.exception).startswith(apagamento.NADA_APAGADO))
        self.assert_inteiro_na_lixeira()

    def test_o_conflito_nao_segura_o_backup_e_ele_avisa(self):
        """O backup de verdade, pela linha de comando: a saída nomeia o item e diz que o original ficou de fora."""
        import backup
        origem = self.cair_depois_da(1)[0]
        self.assertTrue(backup._apagamentos_renomeando(self.root), 'controle: em renomeando o backup espera')
        (self.root / origem).mkdir(parents=True)
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            apagamento.retomar(self.root)
        self.assertEqual(backup._apagamentos_renomeando(self.root), [])
        (self.root / origem / 'recriado.txt').write_text('recriado', encoding='utf-8')
        with tempfile.TemporaryDirectory() as destino:
            import io
            import tarfile
            for alvo in (destino, '-'):  # a folder, and the package itself in stdout
                feito = subprocess.run([sys.executable, '-c', 'import sys; root, alvo = sys.argv[2:4]; sys.path.insert(0, sys.argv[1]); '
                                        'from pathlib import Path; import backup; backup.ROOT = Path(root); '
                                        'sys.argv = ["backup", "criar", "--destino", alvo]; sys.exit(backup._principal())',
                                        str(TESTES.parent / 'scripts'), str(self.root), alvo],
                                       capture_output=True, timeout=120, env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
                erro = feito.stderr.decode('utf-8')
                self.assertEqual(feito.returncode, 0, erro)
                for trecho in ('apagamento em conflito', self.item['id'], 'apuração conhecida', 'ORIGINAL', 'ficou de fora'):
                    self.assertIn(trecho, erro)
                for trecho in ('alpha', origem):  # neither the case's id nor its path (N2 of the Coruja on fd91262)
                    self.assertNotIn(trecho, erro)
                with (tarfile.open(fileobj=io.BytesIO(feito.stdout)) if alvo == '-'
                      else tarfile.open(next(Path(destino).glob('*.tar.gz')))) as pacote:
                    nomes = pacote.getnames()
            self.assertTrue(any(n.endswith(f'{origem}/recriado.txt') for n in nomes), 'controle: o recriado entrou')
            self.assertFalse([n for n in nomes if '.apagando' in n], 'e o original, não: é o que o aviso diz')

    def test_sem_conflito_o_backup_nao_avisa(self):
        import backup
        self.assertEqual(backup._conflitos(self.root), [])
        self.cair_depois_da(1)
        self.assertEqual(backup._conflitos(self.root), [], 'renomeando tem o aviso dela')

    def test_a_raiz_recriada_durante_o_proprio_apagar_tambem_fica_guardada(self):
        renomear, feitas, alcance = apagamento._renomear, [], apagamento.alcance(self.root, self.item['id'])

        def falha_na_segunda(root, origem, destino):
            if len(feitas) == 1:
                (self.root / feitas[0]).mkdir(parents=True)
                feitas.append(None)
                raise OSError(13, 'Permission denied')
            renomear(root, origem, destino)
            feitas.append(origem)
        with mock.patch.object(apagamento, '_renomear', falha_na_segunda), self.assertLogs('vlado.apagamento', 'WARNING'), \
                self.assertRaisesRegex(ValueError, 'nada foi apagado'):
            apagamento.apagar(self.root, self.item['id'], alcance['confirmacao'], quem='Admin')
        self.assertTrue(self.guardado(feitas[0])[0].exists())
        self.assertTrue(apagamento.pendente(self.root, self.item))


class TemporarioTest(Base):
    """R3 da Coruja na 6d0a0a9: o temporário do manifesto ficava para sempre em ``lixeira/.apagando`` quando a gravação
    falhava (disco cheio) ou caía antes de trocar o nome. Dali em diante o livro de registros recebia «não sei» de todas as
    apurações e a partida avisava de um arquivo estranho; nada o limpava, e o guia não dizia o que fazer com ele."""

    ANTIGO = 'tmpk3_9zq0a'  # tempfile's own name, as the versions up to 6d0a0a9 left it

    def setUp(self):
        super().setUp()
        self.pasta = self.root / apagamento.MANIFESTOS
        self.nosso = f'{self.item["id"]}.abcd_123.tmp'

    def nomes(self):
        return sorted(p.name for p in self.pasta.iterdir()) if self.pasta.is_dir() else []

    def deixar(self, *nomes):
        self.pasta.mkdir(parents=True, exist_ok=True)
        for nome in nomes:
            (self.pasta / nome).write_bytes(b'{"esquema": 1, "item": {"id": "')  # cut in the middle of the write

    def para_o_livro(self):
        return apagamento.pendente_dos_casos(self.root, ['alpha', 'beta'])

    def apagar(self):
        return apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')

    @contextlib.contextmanager
    def disco_cheio(self, na_gravacao):
        """ENOSPC from the fsync of the temporary of the ``na_gravacao``-th manifest written, as a full disk answers."""
        gravar, fsync, estado = apagamento._gravar_manifesto, os.fsync, {'gravacoes': 0, 'agora': False, 'falhou': 0}

        def gravando(root, manifesto):
            estado['gravacoes'] += 1
            estado['agora'] = estado['gravacoes'] == na_gravacao
            try:
                return gravar(root, manifesto)
            finally:
                estado['agora'] = False

        def cheio(descritor):
            if estado['agora'] and not estado['falhou']:
                estado['falhou'] += 1
                raise OSError(errno.ENOSPC, 'No space left on device')
            return fsync(descritor)
        with mock.patch.object(apagamento, '_gravar_manifesto', gravando), mock.patch('apagamento.os.fsync', side_effect=cheio):
            yield estado

    def test_o_disco_cheio_na_primeira_gravacao_nao_deixa_temporario_e_o_livro_segue_sabendo(self):
        with self.disco_cheio(1) as estado, self.assertLogs('vlado.apagamento', 'WARNING'):
            with self.assertRaises(ValueError) as recusa:
                self.apagar()
        self.assertTrue(str(recusa.exception).startswith(apagamento.NADA_APAGADO))  # not "[Errno 28] No space left on device"
        self.assertEqual(recusa.exception.__cause__.errno, errno.ENOSPC)
        self.assertEqual(estado['falhou'], 1)
        self.assertEqual(self.nomes(), [])
        self.assert_inteiro_na_lixeira()  # nothing was moved: the manifest comes before any rename
        self.assertEqual(self.para_o_livro(), {'alpha': 'nao', 'beta': 'nao'})
        self.assertEqual(apagamento.contar_por_concluir(self.root)['estranhos'], 0)
        self.assertEqual(apagamento.avisos_da_subida(self.root), [])
        self.apagar()  # with room again
        self.assert_apagado_sem_sobra()

    def test_o_disco_cheio_no_ponto_sem_volta_nao_deixa_temporario_e_a_partida_devolve(self):
        with self.disco_cheio(2) as estado:
            with self.assertRaises(ValueError) as recusa:
                self.apagar()
        self.assertEqual(estado['falhou'], 1)
        self.assertEqual(str(recusa.exception), apagamento.VOLTA_NA_PARTIDA)
        self.assertEqual(self.nomes(), [f'{self.item["id"]}.json'])  # the manifest of before, and no temporary beside it
        self.assertEqual([m['fase'] for m in self.manifestos()], ['renomeando'])
        self.assertEqual(apagamento.contar_por_concluir(self.root)['estranhos'], 0)
        self.assertEqual(self.para_o_livro(), {'alpha': 'sim', 'beta': 'nao'})  # the case is known: no "não sei" for the others
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assert_inteiro_na_lixeira()

    def test_o_temporario_tem_o_nome_que_a_limpeza_reconhece(self):
        trocar, vistos = os.replace, []

        def anotando(origem, destino):
            if Path(destino).parent == self.pasta:
                vistos.append(Path(origem).name)
            return trocar(origem, destino)
        with mock.patch('apagamento.os.replace', side_effect=anotando):
            self.apagar()
        self.assertEqual(len(vistos), 2)  # renomeando, then the point of no return
        for nome in vistos:
            self.assertTrue(apagamento.TEMPORARIO.fullmatch(nome), nome)
            self.assertTrue(nome.startswith(self.item['id'] + '.'), nome)
            self.assertFalse(nome.endswith('.json'))  # never taken for a manifest by whoever lists the folder
        self.assertTrue(apagamento.TEMPORARIO_ANTIGO.fullmatch(Path(tempfile.NamedTemporaryFile().name).name))

    def test_com_so_o_temporario_que_uma_queda_deixou_a_partida_limpa_e_o_livro_volta_a_saber(self):
        for nome in (self.nosso, self.ANTIGO):
            with self.subTest(nome=nome):
                self.deixar(nome)
                self.assertEqual(self.para_o_livro(), {'alpha': 'nao_sei', 'beta': 'nao_sei'})
                self.assertTrue([a for a in apagamento.avisos_da_subida(self.root) if '1 arquivo(s) estranho(s)' in a])
                with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                    self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {})
                self.assertEqual(len(aviso.output), 1)
                self.assertIn('1 temporário(s) de manifesto removido(s) de lixeira/.apagando', aviso.output[0])
                self.assertNotIn('alpha', aviso.output[0])
                self.assertEqual(self.nomes(), [])
                self.assertEqual(self.para_o_livro(), {'alpha': 'nao', 'beta': 'nao'})
                self.assertEqual(apagamento.avisos_da_subida(self.root), [])
                self.assert_inteiro_na_lixeira()

    def test_a_partida_remove_so_os_seus(self):
        ficam = ['sobra.tmp', 'tmpcurto', 'tmpABCDEFGH', f'{self.item["id"]}.json.tmp', f'{self.nosso}.bak', f'x{self.nosso}',
                 f'{"g" * 32}.abcd_123.tmp']  # not the id of an item
        self.deixar(self.nosso, self.ANTIGO, f'{"b" * 32}.zzzzzzzz.tmp', *ficam)
        (self.pasta / 'tmpdepasta0').mkdir()  # the old name, on a folder: not ours
        (self.pasta / f'{"d" * 32}.abcdefgh.tmp').mkdir()
        ficam = sorted([*ficam, 'tmpdepasta0', f'{"d" * 32}.abcdefgh.tmp'])
        self.assertEqual(apagamento.contar_por_concluir(self.root)['estranhos'], len(ficam) + 3)
        with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
            apagamento.retomar(self.root)
        self.assertIn('3 temporário(s) de manifesto removido(s)', ' '.join(aviso.output))
        self.assertEqual(self.nomes(), ficam)
        self.assertEqual(apagamento.contar_por_concluir(self.root)['estranhos'], len(ficam))  # what is not ours still counts
        self.assertEqual(self.para_o_livro(), {'alpha': 'nao_sei', 'beta': 'nao_sei'})

    def test_o_link_com_nome_de_temporario_nao_e_seguido_nem_removido(self):
        alvo = self.root / 'casos/alpha/derivados_extra'
        if os.name == 'nt':
            import _winapi
            self.pasta.mkdir(parents=True, exist_ok=True)
            _winapi.CreateJunction(str(alvo), str(self.pasta / self.ANTIGO))
        else:
            self.pasta.mkdir(parents=True, exist_ok=True)
            os.symlink(alvo / 'pagina_000.md', self.pasta / self.ANTIGO)
        self.addCleanup(lambda: os.path.lexists(self.pasta / self.ANTIGO) and (
            os.rmdir(self.pasta / self.ANTIGO) if os.name == 'nt' else os.unlink(self.pasta / self.ANTIGO)))
        self.assertEqual(apagamento._limpar_temporarios(self.root), 0)
        self.assertEqual(self.nomes(), [self.ANTIGO])
        self.assertEqual(self.retrato(), self.antes)

    def test_o_proximo_apagamento_tambem_limpa(self):
        self.deixar(self.nosso, self.ANTIGO)
        with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
            self.apagar()
        self.assertIn('2 temporário(s) de manifesto removido(s)', ' '.join(aviso.output))
        self.assertEqual(self.nomes(), [])
        self.assert_apagado_sem_sobra()

    def test_o_temporario_que_nao_sai_e_dito_e_nao_derruba_a_partida(self):
        self.deixar(self.nosso, self.ANTIGO)
        remover = os.unlink

        def em_uso(caminho, *a, **k):
            if Path(caminho).name == self.ANTIGO:
                raise PermissionError(13, 'arquivo em uso')
            return remover(caminho, *a, **k)
        with mock.patch('apagamento.os.unlink', side_effect=em_uso), self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {})
        texto = ' '.join(aviso.output)
        self.assertIn(f'temporário de manifesto {self.ANTIGO} não removido (PermissionError)', texto)
        self.assertIn('1 temporário(s) de manifesto removido(s)', texto)
        self.assertEqual(self.nomes(), [self.ANTIGO])
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            apagamento.retomar(self.root)  # the next start
        self.assertEqual(self.nomes(), [])

    def test_sem_a_pasta_ou_sem_poder_lista_la_a_limpeza_nao_faz_nada_e_nao_lanca(self):
        self.assertFalse(self.pasta.exists())
        self.assertEqual(apagamento._limpar_temporarios(self.root), 0)
        self.deixar(self.nosso)
        with mock.patch.object(apagamento, '_nomes', side_effect=PermissionError(13, 'negado')):
            self.assertEqual(apagamento._limpar_temporarios(self.root), 0)
        self.assertEqual(self.nomes(), [self.nosso])

    def test_o_guia_fala_do_temporario_com_o_nome_e_a_frase_do_registro(self):
        guia = (TESTES.parent / 'deploy/BACKUP.md').read_text(encoding='utf-8')
        for trecho in ('**Um arquivo `.tmp` em `lixeira/.apagando` não é um apagamento.**', '`<item>.<8 letras>.tmp`',
                       '`tmp` seguido de 8', '"temporário(s) de manifesto removido(s)"'):
            self.assertIn(trecho, guia)
        self.deixar(self.nosso)
        with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
            apagamento.retomar(self.root)
        self.assertIn('temporário(s) de manifesto removido(s)', aviso.output[0])  # the words the guide quotes

    def test_se_nem_o_temporario_sai_o_erro_dito_e_o_da_gravacao_e_a_partida_o_remove(self):
        remover = Path.unlink

        def em_uso(caminho, *a, **k):
            if caminho.name.endswith('.tmp'):
                raise PermissionError(13, 'arquivo em uso')
            return remover(caminho, *a, **k)
        with self.disco_cheio(1), mock.patch.object(Path, 'unlink', em_uso), self.assertLogs('vlado.apagamento', 'WARNING'):
            with self.assertRaises(ValueError) as erro:
                self.apagar()
        self.assertTrue(str(erro.exception).startswith(apagamento.NADA_APAGADO))
        self.assertEqual(erro.exception.__cause__.errno, errno.ENOSPC)  # not the "in use" of the temporary
        sobra, = self.nomes()
        self.assertTrue(apagamento.TEMPORARIO.fullmatch(sobra), sobra)
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            apagamento.retomar(self.root)
        self.assertEqual(self.nomes(), [])
        self.assert_inteiro_na_lixeira()


class SubidaTest(Base):
    """Os avisos da partida: um arquivo estranho faz pendente_do_caso responder sim para todos, e alguém precisa saber."""

    def escrever(self, n, fase='removendo', caso='x'):
        item = f'{n:032x}'
        escrever_json(self.root / apagamento.MANIFESTOS / f'{item}.json', {'item': {'id': item, 'caso': caso}, 'fase': fase, 'raizes': []})
        return item

    def test_sem_nada_por_concluir_nao_diz_nada(self):
        self.assertEqual(apagamento.avisos_da_subida(self.root), [])

    def test_conta_cada_coisa_e_diz_o_que_responde_sim_para_todos(self):
        (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
        com = self.escrever(1)
        self.escrever(2, fase=apagamento.CONFLITO)
        (self.root / apagamento.MANIFESTOS / f'{3:032x}.json').write_bytes(b'{')
        (self.root / apagamento.MANIFESTOS / 'sobra.tmp').write_bytes(b'')
        for nome in (com, 'd' * 32, 'Thumbs.db'):  # of a manifest that is read; empty, with no manifest; a stray file
            (self.root / 'casos' / apagamento.QUARENTENA / nome).mkdir(parents=True)
        for volume in ('casos', 'execucoes'):  # something set aside and no manifest: ONE item, in two volumes
            (self.root / volume / apagamento.QUARENTENA / ('e' * 32) / '0').mkdir(parents=True)
        # ilegiveis: the one that is not JSON, and the first (read, of a known case, and not what a manifest in ``removendo``
        # must be): the resumption leaves both as they are, and both are named below
        self.assertEqual(apagamento.contar_por_concluir(self.root), {'manifestos': 3, 'conflitos': 1, 'ilegiveis': 2,
                         'quarentenas': 4, 'orfas': 1, 'vazias': 1, 'estranhos': 2, 'nao_listadas': 0, 'sem_caso': 3})
        avisos = apagamento.avisos_da_subida(self.root)
        texto = '\n'.join(avisos)
        for trecho in ('3 manifesto(s), 4 quarentena(s)', '1 apagamento(s) em CONFLITO', 'Não volte de versão',
                       '2 manifesto(s) que não se lê(em) ou não se reconhece(m), 1 item(ns) com quarentena sem manifesto, '
                       '2 arquivo(s) estranho(s) nas pastas .apagando.',
                       f"1 item(ns) com a pasta de quarentena vazia ({'d' * 32})", 'todas as apurações', '3 de apuração desconhecida',
                       '«não sei»'):
            self.assertIn(trecho, texto)
        self.assertNotIn('AVISO', texto)
        # what waits for a person is named, one line each; the empty one is in none of them
        esperam = [linha for linha in avisos if 'ESPERA uma pessoa' in linha]
        self.assertEqual(sorted(linha.split()[1] for linha in esperam), [f'{1:032x}', f'{3:032x}', 'e' * 32])
        with mock.patch('apagamento.ESPERA_S', 0), self.assertLogs('vlado.apagamento', 'WARNING'):
            resumo = apagamento.retomar(self.root)
        self.assertEqual((resumo['por_ler'], resumo['orfas']), (2, 1))  # the same two numbers, by the resumption
        self.assertNotIn('d' * 32, '\n'.join(esperam))

    def test_n1_o_aviso_conta_o_que_espera_como_a_retomada_por_item(self):
        """A N1 da Coruja na 6d0a0a9: um manifesto que não se lê, com partes em dois volumes, saía como "2 quarentena(s) sem
        manifesto" no aviso, e a retomada dizia que esperava 1."""
        (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
        ilegivel = f'{7:032x}'
        (self.root / apagamento.MANIFESTOS / f'{ilegivel}.json').write_bytes(b'{')
        for volume in ('casos', 'conversas'):
            (self.root / volume / apagamento.QUARENTENA / ilegivel / '0').mkdir(parents=True)
        with mock.patch('apagamento.ESPERA_S', 0), self.assertLogs('vlado.apagamento', 'WARNING'):
            resumo = {k: v for k, v in apagamento.retomar(self.root).items() if v}
        self.assertEqual(resumo, {'por_ler': 1, 'esperam': 1})
        conta = {k: v for k, v in apagamento.contar_por_concluir(self.root).items() if v}
        self.assertEqual(conta, {'manifestos': 1, 'ilegiveis': 1, 'quarentenas': 2, 'sem_caso': 1})
        texto = '\n'.join(apagamento.avisos_da_subida(self.root))
        self.assertIn('1 manifesto(s) que não se lê(em) ou não se reconhece(m) nas pastas .apagando.', texto)
        self.assertNotIn('sem manifesto', texto)
        self.assertEqual(texto.count('ESPERA uma pessoa'), 1)
        # ...and with one more item, set aside in the three volumes and with no manifest at all: one more, in both counts
        for volume in apagamento.VOLUMES:
            (self.root / volume / apagamento.QUARENTENA / ('e' * 32) / '0').mkdir(parents=True)
        with mock.patch('apagamento.ESPERA_S', 0), self.assertLogs('vlado.apagamento', 'WARNING'):
            resumo = {k: v for k, v in apagamento.retomar(self.root).items() if v}
        self.assertEqual(resumo, {'por_ler': 1, 'orfas': 1, 'esperam': 2})
        conta = apagamento.contar_por_concluir(self.root)
        self.assertEqual((conta['ilegiveis'], conta['orfas'], conta['vazias'], conta['quarentenas']), (1, 1, 0, 5))
        self.assertEqual(conta['ilegiveis'] + conta['orfas'], resumo['esperam'])
        texto = '\n'.join(apagamento.avisos_da_subida(self.root))
        self.assertIn('1 manifesto(s) que não se lê(em) ou não se reconhece(m), 1 item(ns) com quarentena sem manifesto nas pastas '
                      '.apagando.', texto)
        self.assertEqual(texto.count('ESPERA uma pessoa'), 2)

    def test_n1_a_pasta_vazia_e_a_que_guarda_algo_do_mesmo_item_contam_uma_vez_e_como_orfa(self):
        vazia = self.root / 'casos' / apagamento.QUARENTENA / ('e' * 32)
        vazia.mkdir(parents=True)
        (self.root / 'execucoes' / apagamento.QUARENTENA / ('e' * 32) / '0').mkdir(parents=True)
        # ...and the other way round, the empty one in the last volume looked at: whichever holds something decides
        (self.root / 'casos' / apagamento.QUARENTENA / ('f' * 32) / '0').mkdir(parents=True)
        (self.root / 'execucoes' / apagamento.QUARENTENA / ('f' * 32)).mkdir(parents=True)
        conta = apagamento.contar_por_concluir(self.root)
        self.assertEqual((conta['orfas'], conta['vazias'], conta['quarentenas']), (2, 0, 4))
        self.assertEqual(apagamento._orfas(self.root.resolve()), ['e' * 32, 'f' * 32])
        for volume in ('casos', 'execucoes'):
            shutil.rmtree(self.root / volume / apagamento.QUARENTENA / ('f' * 32))
        # what cannot be looked at may hold something: an orphan, never an empty one
        (self.root / 'execucoes' / apagamento.QUARENTENA / ('e' * 32) / '0').rmdir()
        self.assertEqual(apagamento.contar_por_concluir(self.root)['vazias'], 1)
        listdir = os.listdir

        def negado(caminho='.'):
            if os.fspath(caminho) == os.fspath(vazia.resolve()):
                raise PermissionError(13, 'Permission denied')
            return listdir(caminho)
        with mock.patch.object(apagamento.os, 'listdir', negado):
            conta = apagamento.contar_por_concluir(self.root)
            self.assertEqual((conta['orfas'], conta['vazias']), (1, 0))
        with mock.patch.object(apagamento, '_quarentena_livre', side_effect=ValueError('fora da raiz')):
            conta = apagamento.contar_por_concluir(self.root)  # it never raises
            self.assertEqual((conta['orfas'], conta['vazias']), (1, 0))

    def test_n1_o_manifesto_que_saiu_no_meio_da_contagem_nao_e_dos_que_esperam(self):
        """A remoção em segundo plano acaba entre as duas leituras da contagem: o manifesto que saiu não espera ninguém."""
        (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
        self.escrever(2, fase=apagamento.CONFLITO)
        conta = apagamento.contar_por_concluir(self.root)  # control: there, and a conflict
        self.assertEqual((conta['manifestos'], conta['conflitos'], conta['ilegiveis']), (1, 1, 0))
        with mock.patch.object(apagamento, '_ler_manifesto', side_effect=FileNotFoundError(2, 'x')):
            conta = apagamento.contar_por_concluir(self.root)
        self.assertEqual((conta['manifestos'], conta['conflitos'], conta['ilegiveis']), (1, 0, 0))
        with mock.patch.object(apagamento, '_ler_manifesto', side_effect=RuntimeError('qualquer outra coisa')):
            conta = apagamento.contar_por_concluir(self.root)  # it never raises, and what was not recognized waits
        self.assertEqual((conta['manifestos'], conta['conflitos'], conta['ilegiveis']), (1, 0, 1))

    def test_n3_o_manifesto_que_saiu_antes_da_primeira_leitura_nao_e_contado_nem_vira_aviso(self):
        """N3 da Coruja na e2690a4. A remoção em segundo plano acaba entre a listagem da pasta e a PRIMEIRA leitura: o
        manifesto que saiu era contado como ilegível, o item dele como um a resolver e como de apuração desconhecida, três
        linhas falsas no aviso da partida. O que ele tiver deixado na quarentena é visto como de item sem manifesto."""
        (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
        item = self.escrever(2)
        with mock.patch.object(apagamento, '_ler_estrito', side_effect=FileNotFoundError(2, 'x')):
            conta = apagamento.contar_por_concluir(self.root)
            avisos = apagamento.avisos_da_subida(self.root)
        self.assertEqual(({k: v for k, v in conta.items() if v}, avisos), ({}, []))
        with mock.patch.object(apagamento, '_ler_estrito', side_effect=PermissionError(13, 'x')):
            conta = apagamento.contar_por_concluir(self.root)  # control: the one that is there and is not read still waits
        self.assertEqual((conta['manifestos'], conta['ilegiveis']), (1, 1))
        (self.root / 'casos' / apagamento.QUARENTENA / item / '0').mkdir(parents=True)  # something set aside, and no manifest

        def sai(caminho):
            caminho.unlink()
            raise FileNotFoundError(2, 'x')
        with mock.patch.object(apagamento, '_ler_estrito', sai):
            conta = apagamento.contar_por_concluir(self.root)
        self.assertEqual({k: v for k, v in conta.items() if v}, {'quarentenas': 1, 'orfas': 1, 'sem_caso': 1})

    def test_n1_o_manifesto_em_conflito_que_a_retomada_nao_reconhece_conta_uma_vez_e_nao_como_conflito(self):
        """Cada manifesto num número só, o da retomada. O que diz «conflito» com uma raiz fora da quarentena do item não é
        desfeito nem guardado por ela (``por_ler``): o aviso não afirma que o original dele está na quarentena."""
        (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
        self.escrever(2, fase=apagamento.CONFLITO)  # control: one the resumption recognizes
        item = f'{4:032x}'
        escrever_json(self.root / apagamento.MANIFESTOS / f'{item}.json', {
            'item': {'id': item, 'tipo': 'rodada', 'caso': 'x', 'rodada': 'R001'}, 'fase': apagamento.CONFLITO,
            'raizes': [['execucoes/x/R001', f'casos/{apagamento.QUARENTENA}/{item}/0']]})  # set aside in another volume
        conta = {k: v for k, v in apagamento.contar_por_concluir(self.root).items() if v}
        self.assertEqual(conta, {'manifestos': 2, 'conflitos': 1, 'ilegiveis': 1})
        avisos = apagamento.avisos_da_subida(self.root)
        texto = '\n'.join(avisos)
        self.assertIn('1 apagamento(s) em CONFLITO', texto)
        self.assertIn('1 manifesto(s) que não se lê(em) ou não se reconhece(m) nas pastas .apagando.', texto)
        self.assertEqual([linha.split()[1] for linha in avisos if 'ESPERA uma pessoa' in linha], [item])
        with mock.patch('apagamento.ESPERA_S', 0), self.assertLogs('vlado.apagamento', 'WARNING'):
            resumo = {k: v for k, v in apagamento.retomar(self.root).items() if v}
        self.assertEqual(resumo, {'desfeitos': 1, 'por_ler': 1, 'esperam': 1})  # the control had nothing set aside: undone
        conta = {k: v for k, v in apagamento.contar_por_concluir(self.root).items() if v}
        self.assertEqual(conta, {'manifestos': 1, 'ilegiveis': 1})
        avisos = apagamento.avisos_da_subida(self.root)
        self.assertNotIn('em CONFLITO', '\n'.join(avisos))
        self.assertEqual([linha.split()[1] for linha in avisos if 'ESPERA uma pessoa' in linha], [item])

    def test_n1_mais_pastas_vazias_do_que_o_aviso_nomeia(self):
        ids = [f'{n:032x}' for n in range(1, apagamento.NOMEADOS + 3)]
        for item in ids:
            (self.root / 'conversas' / apagamento.QUARENTENA / item).mkdir(parents=True)
        texto = '\n'.join(apagamento.avisos_da_subida(self.root))
        self.assertIn(f"{len(ids)} item(ns) com a pasta de quarentena vazia ({', '.join(ids[:apagamento.NOMEADOS])} e mais 2)", texto)
        self.assertNotIn(ids[apagamento.NOMEADOS], texto)
        da_vazia, = [linha for linha in texto.split('\n') if 'pasta de quarentena vazia' in linha]
        self.assertTrue(da_vazia.endswith('Enquanto existir, conta como apagamento por concluir para o livro de registros e para a '
                                          'fonte protegida.'), da_vazia)
        self.assertIn('não guarda nada e não espera ninguém', da_vazia)
        self.assertIn('tenta de novo na próxima', da_vazia)
        guia = ' '.join((TESTES.parent / 'deploy/BACKUP.md').read_text(encoding='utf-8').split())
        self.assertIn('ela diz numa linha própria quantos itens estão assim e o id dos três primeiros', guia)
        self.assertEqual(apagamento.NOMEADOS, 3, 'o guia diz três')
        with self.assertNoLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {})  # rmdir: they go
        self.assertEqual(apagamento.avisos_da_subida(self.root), [])

    def test_acima_de_cem_o_custo_vira_aviso(self):
        (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
        for n in range(apagamento.AVISO_POR_CONCLUIR):
            self.escrever(n)
        self.assertNotIn('AVISO', '\n'.join(apagamento.avisos_da_subida(self.root)))
        self.escrever(apagamento.AVISO_POR_CONCLUIR)
        self.assertIn('AVISO: mais de 100', '\n'.join(apagamento.avisos_da_subida(self.root)))

    def test_a_contagem_nunca_lanca(self):
        (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
        with mock.patch.object(apagamento.os, 'scandir', side_effect=PermissionError(13, 'x')):
            self.assertEqual(apagamento.contar_por_concluir(self.root)['nao_listadas'], 1 + len(apagamento.VOLUMES))
            self.assertIn('não se listam', '\n'.join(apagamento.avisos_da_subida(self.root)))

    def test_a_mensagem_do_conflito_tem_codigo_e_ingles(self):
        import erros
        self.assertEqual(erros.codigo_de(apagamento.CONFLITO_NO_APAGAR)[0], 'apagamento_em_conflito')
        self.assertIn('    apagamento_em_conflito: "', (TESTES.parent / 'interface/i18n_en.js').read_text(encoding='utf-8'))

    def test_a_subida_imprime_os_avisos(self):
        import inspect
        import interface_pesquisa
        fonte = inspect.getsource(interface_pesquisa)
        self.assertLess(fonte.index('apagamento.retomar_na_partida(server.root)'), fonte.index('apagamento.avisos_da_subida(server.root)'))


class PendenteDoCasoTest(Base):
    """Fecho de segurança para o livro de registros e a fonte protegida: o que não dá para saber conta como pendente."""

    def setUp(self):
        super().setUp()
        self.manifestos = self.root / apagamento.MANIFESTOS
        self.manifestos.mkdir(parents=True, exist_ok=True)

    def manifesto(self, caso='alpha', fase='renomeando', item='a' * 32, nome=None):
        escrever_json(self.manifestos / f'{nome or item}.json', {'item': {'id': item, 'caso': caso}, 'fase': fase, 'raizes': []})

    def responde(self, alpha, beta):
        self.assertEqual([apagamento.pendente_do_caso(self.root, c) for c in ('alpha', 'beta')], [alpha, beta])
        # Asked together, from one reading, each case gets the answer it gets alone: every scenario of this class checks it.
        self.assertEqual(apagamento.pendente_dos_casos(self.root, ['alpha', 'beta']), {'alpha': alpha, 'beta': beta})

    def test_sem_apagamento_e_com_item_so_na_lixeira_nao_ha_pendencia(self):
        self.responde('nao', 'nao')
        self.manifestos.rmdir()
        self.responde('nao', 'nao')

    def test_raiz_que_nao_e_pasta_e_nao_sei_e_volume_ausente_e_nao(self):
        """R2 da Coruja sobre o 3f6bdb7, menos o volume ausente (decisão do Maestro: instalação nova não tem lixeira/ nem
        conversas/). Antes: a raiz ausente respondia não. Não detecta o volume desmontado que aparece como pasta vazia."""
        self.assertEqual(apagamento.pendente_do_caso(self.root / 'raiz_ausente', 'alpha'), 'sim')
        (self.root / 'raiz_arquivo').write_bytes(b'')
        self.assertEqual(apagamento.pendente_do_caso(self.root / 'raiz_arquivo', 'alpha'), 'sim')
        for volume in ('lixeira', *apagamento.VOLUMES):
            for forma in ('ausente', 'arquivo'):
                with self.subTest(volume=volume, forma=forma):
                    guardado = self.root / f'{volume}_guardado'
                    (self.root / volume).rename(guardado)
                    if forma == 'arquivo':
                        (self.root / volume).write_bytes(b'')
                    self.responde(*[{'arquivo': 'sim', 'ausente': 'nao'}[forma]] * 2)
                    (self.root / volume).unlink(missing_ok=True)
                    guardado.rename(self.root / volume)
                    self.responde('nao', 'nao')

    def test_o_volume_que_e_link_sem_destino_e_sim_para_todas_as_apuracoes(self):
        """Mutação viva no parecer da Coruja sobre o 8008380 (``_nomes`` devolvendo vazio quando o volume é um link quebrado). O
        volume que está lá e não leva a lugar nenhum não é o volume ausente de uma instalação nova: não dá para ver o que há
        na quarentena dele, e a resposta é sim para todas (última decisão do Maestro sobre o volume). O link é de verdade:
        junção no Windows, link simbólico fora dele."""
        for volume in ('lixeira', *apagamento.VOLUMES):
            with self.subTest(volume=volume):
                guardado = self.root / f'{volume}_guardado'
                (self.root / volume).rename(guardado)
                try:
                    with ligacao(self.root / volume, self.root / f'{volume}_sem_destino'):
                        self.assertTrue(os.path.lexists(self.root / volume) and not (self.root / volume).exists(),
                                        'controle: está lá e não leva a nada')
                        with self.assertRaises(OSError):
                            apagamento._nomes(self.root / volume / apagamento.QUARENTENA)
                        self.responde('sim', 'sim')
                finally:
                    guardado.rename(self.root / volume)  # back, whatever the answer was: the next volume starts whole
                self.responde('nao', 'nao')

    def test_o_volume_ausente_de_uma_instalacao_nova_nao_prende_a_partida_nem_a_lixeira(self):
        nova = self.root / 'nova'
        (nova / 'casos').mkdir(parents=True)
        self.assertEqual({k: v for k, v in apagamento.retomar(nova).items() if v}, {})
        self.assertFalse(apagamento.pendente(nova, {'id': 'a' * 32, 'caso': 'alpha'}))
        self.assertEqual(apagamento.pendente_do_caso(nova, 'alpha'), 'nao', 'o livro se ativa numa instalação nova')
        self.assertEqual(apagamento.avisos_da_subida(nova), [])
        (nova / 'casos' / apagamento.QUARENTENA / ('c' * 32)).mkdir(parents=True)  # no lixeira/, and a quarantine: cannot tell
        self.assertEqual(apagamento.pendente_do_caso(nova, 'alpha'), 'nao_sei')
        (nova / 'casos' / apagamento.QUARENTENA / ('c' * 32)).rmdir()
        (nova / 'lixeira').write_bytes(b'')  # ...but a file where the folder should be is not a new installation
        with self.assertRaises(OSError):
            apagamento.retomar(nova)
        self.assertTrue(apagamento.pendente(nova, {'id': 'a' * 32, 'caso': 'alpha'}))

    def test_nao_sei_chave_repetida(self):
        caminho = self.manifestos / f"{'a' * 32}.json"
        for conteudo in ('{"item": {"id": "%s", "caso": "gama", "caso": "alpha"}}', '{"item": {"id": "%s", "caso": "alpha", "caso": "gama"}}',
                         '{"item": {}, "item": {"id": "%s", "caso": "gama"}}'):
            with self.subTest(conteudo=conteudo):
                caminho.write_text(conteudo % ('a' * 32), encoding='utf-8')
                self.responde('nao_sei', 'nao_sei')

    def test_manifesto_legivel_em_qualquer_fase_so_o_caso_dele(self):
        for fase in ('renomeando', 'removendo', apagamento.CONFLITO, 'fase_nova'):
            with self.subTest(fase=fase):
                self.manifesto(fase=fase)
                (self.root / 'casos' / apagamento.QUARENTENA / ('a' * 32)).mkdir(parents=True, exist_ok=True)
                self.responde('sim', 'nao')

    def test_nao_sei_manifesto_ilegivel(self):
        for conteudo in (b'{', b'', b'\xff\xfe', b'[]', b'{"fase": "renomeando"}', b'{"item": {}}', b'null'):
            with self.subTest(conteudo=conteudo):
                (self.manifestos / f"{'a' * 32}.json").write_bytes(conteudo)
                self.responde('nao_sei', 'nao_sei')

    def test_nao_sei_manifesto_sem_o_caso(self):
        for caso in (None, '', 3, [], 'Alpha', 'alpha\n', '../alpha'):  # R1 of the Coruja on 3f6bdb7: an empty case is an unknown one
            with self.subTest(caso=caso):
                self.manifesto(caso=caso)
                self.responde('nao_sei', 'nao_sei')

    def test_nao_sei_pasta_que_esta_la_e_responde_nao_encontrada(self):
        """R2 da Coruja sobre o 3f6bdb7 (a minha leitura dela): um link sem destino não é pasta vazia."""
        for relativo in (apagamento.MANIFESTOS, *(f'{v}/{apagamento.QUARENTENA}' for v in apagamento.VOLUMES)):
            with self.subTest(relativo=relativo):
                alvo, scandir = self.root / relativo, os.scandir
                criada = not alvo.exists()
                alvo.mkdir(parents=True, exist_ok=True)

                def sem_destino(caminho, alvo=alvo, scandir=scandir):
                    if Path(caminho) == alvo:
                        raise FileNotFoundError(2, 'No such file or directory')
                    return scandir(caminho)
                with mock.patch.object(apagamento.os, 'scandir', sem_destino):
                    self.responde('sim', 'sim')
                if criada:
                    alvo.rmdir()
        self.responde('nao', 'nao')

    def test_nao_sei_manifesto_com_id_que_nao_e_o_do_nome(self):
        self.manifesto(nome='b' * 32)
        self.responde('nao_sei', 'nao_sei')

    def test_nao_sei_arquivo_estranho_na_pasta_dos_manifestos(self):
        (self.manifestos / 'sobra.tmp').write_bytes(b'')
        self.responde('nao_sei', 'nao_sei')

    def test_nao_sei_quarentena_sem_manifesto_em_cada_volume(self):
        for volume in apagamento.VOLUMES:
            with self.subTest(volume=volume):
                orfa = self.root / volume / apagamento.QUARENTENA / ('c' * 32)
                orfa.mkdir(parents=True)
                self.responde('nao_sei', 'nao_sei')
                orfa.rmdir()
        self.responde('nao', 'nao')

    def test_nao_sei_quarentena_de_um_item_e_manifesto_de_outro(self):
        self.manifesto(caso='gama')
        (self.root / 'execucoes' / apagamento.QUARENTENA / ('c' * 32)).mkdir(parents=True)
        self.responde('nao_sei', 'nao_sei')

    def test_nao_sei_pasta_que_nao_se_lista(self):
        for relativo in (apagamento.MANIFESTOS, *(f'{v}/{apagamento.QUARENTENA}' for v in apagamento.VOLUMES)):
            with self.subTest(relativo=relativo):
                original = os.scandir

                def negado(caminho, alvo=self.root / relativo):
                    if Path(caminho) == alvo:
                        raise PermissionError(13, 'Permission denied')
                    return original(caminho)
                with mock.patch.object(apagamento.os, 'scandir', negado):
                    self.responde('sim', 'sim')

    def test_nao_sei_pasta_que_e_arquivo(self):
        (self.root / 'casos' / apagamento.QUARENTENA).write_bytes(b'')
        self.responde('sim', 'sim')

    def test_nao_sei_manifesto_que_some_ou_se_nega_no_meio_da_leitura(self):
        self.manifesto(caso='gama')
        for erro in (FileNotFoundError(2, 'x'), PermissionError(13, 'x'), MemoryError(), RecursionError()):
            with self.subTest(erro=type(erro).__name__), mock.patch.object(Path, 'read_bytes', side_effect=erro):
                self.responde('nao_sei', 'nao_sei')

    def test_nao_sei_caso_ou_raiz_invalidos_sem_lancar(self):
        for caso in (None, '', 3, [], b'alpha'):
            self.assertEqual(apagamento.pendente_do_caso(self.root, caso), 'sim')
        for raiz in (None, 3, object()):
            self.assertEqual(apagamento.pendente_do_caso(raiz, 'alpha'), 'sim')

    def test_nao_grava_nao_toma_a_trava_e_nao_le_a_lixeira(self):
        import cadastrar_documentos
        self.manifesto()
        antes = {p.relative_to(self.root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
                 for p in self.root.rglob('*') if p.is_file()}
        with mock.patch.object(cadastrar_documentos, '_trava', side_effect=AssertionError('trava')), \
                mock.patch.object(lixeira, 'ativos', side_effect=AssertionError('lixeira')), \
                mock.patch.object(lixeira, 'registros', side_effect=AssertionError('lixeira')):
            self.assertEqual(apagamento.pendente_do_caso(self.root, 'alpha'), 'sim')
            self.assertEqual(apagamento.pendente_do_caso(self.root, 'beta'), 'nao')
        self.assertEqual(antes, {p.relative_to(self.root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
                                 for p in self.root.rglob('*') if p.is_file()})

    def test_o_que_nao_diz_o_caso_e_resolvido_pela_lixeira_e_depois_pelo_registro(self):
        registro, i = self.root / apagamento.REGISTRO_APAGAMENTOS, 'a' * 32
        lixo = self.root / 'lixeira/registro.json'
        bom = lixo.read_bytes()
        formas = {'manifesto ilegível': lambda: (self.manifestos / f'{i}.json').write_bytes(b'{'),
                  'manifesto sem o caso': lambda: self.manifesto(caso=None),
                  'manifesto de outro id': lambda: self.manifesto(item='b' * 32, nome=i),
                  'quarentena sem manifesto': lambda: (self.root / 'casos' / apagamento.QUARENTENA / i).mkdir(parents=True)}
        for forma, semear in formas.items():
            with self.subTest(forma=forma):
                semear()
                self.responde('nao_sei', 'nao_sei')
                registro.write_text(json.dumps({'item_id': i, 'caso': 'beta'}) + '\n', encoding='utf-8')
                self.responde('nao', 'sim')
                escrever_json(lixo, {'versao': 1, 'itens': [{'id': i, 'caso': 'alpha'}]})  # the trash comes first
                self.responde('sim', 'nao')
                for nome, ilegivel in (('registro.json', lixo), ('apagamentos.jsonl', registro)):
                    lixo.write_bytes(bom)
                    ler, ler_texto = Path.read_bytes, Path.read_text

                    def negado(original, ilegivel=ilegivel):
                        def lendo(caminho, *a, **k):
                            if caminho.name == ilegivel.name and caminho.parent.name == 'lixeira':
                                raise PermissionError(13, 'Permission denied')
                            return original(caminho, *a, **k)
                        return lendo
                    with mock.patch.object(Path, 'read_bytes', negado(ler)), mock.patch.object(Path, 'read_text', negado(ler_texto)):
                        self.responde('nao_sei', 'nao_sei')
                registro.unlink()
                (self.manifestos / f'{i}.json').unlink(missing_ok=True)
                if (self.root / 'casos' / apagamento.QUARENTENA / i).exists():
                    (self.root / 'casos' / apagamento.QUARENTENA / i).rmdir()
                self.responde('nao', 'nao')

    def test_o_resto_do_caso_vence_o_resto_que_nao_se_sabe_de_quem_e(self):
        self.manifesto(caso='alpha')
        (self.manifestos / f"{'b' * 32}.json").write_bytes(b'{')
        self.responde('sim', 'nao_sei')

    def test_arquivo_estranho_na_quarentena_e_nao_sei(self):
        (self.root / 'conversas' / apagamento.QUARENTENA).mkdir(parents=True)
        (self.root / 'conversas' / apagamento.QUARENTENA / 'Thumbs.db').write_bytes(b'')
        self.responde('nao_sei', 'nao_sei')

    def test_a_resposta_compara_como_texto_e_lanca_como_booleano(self):
        self.manifesto()
        self.assertEqual((apagamento.SIM, apagamento.NAO, apagamento.NAO_SEI), ('sim', 'nao', 'nao_sei'))
        for resposta in (apagamento.SIM, apagamento.NAO, apagamento.NAO_SEI, apagamento.pendente_do_caso(self.root, 'alpha')):
            self.assertEqual(json.loads(json.dumps({'r': resposta}))['r'], str(resposta))
            self.assertTrue(resposta in ('sim', 'nao', 'nao_sei') and resposta == str(resposta))
            for uso in (bool, lambda r: not r, lambda r: r and 1, lambda r: r or 1, lambda r: 1 if r else 2, lambda r: any([r]),
                        lambda r: [1 for _ in (1,) if r]):
                with self.assertRaises(TypeError):
                    uso(resposta)

    @staticmethod
    def usos_booleanos(fonte):
        """Where the source uses a call of pendente_do_caso for its truth (the TypeError only shows when it runs)."""
        import ast
        achados = []

        def e_a_chamada(no):
            if isinstance(no, ast.Subscript):  # pendente_dos_casos(...)[caso]: the answer of one case, taken on the spot
                no = no.value
            nome = getattr(no, 'func', None)
            return isinstance(no, ast.Call) and (getattr(nome, 'attr', None) or getattr(nome, 'id', None)) in (
                'pendente_do_caso', 'pendente_dos_casos')
        for no in ast.walk(ast.parse(fonte)):
            verdades = []
            if isinstance(no, (ast.If, ast.While, ast.IfExp, ast.Assert)):
                verdades = [no.test]
            elif isinstance(no, ast.BoolOp):
                verdades = no.values
            elif isinstance(no, ast.UnaryOp) and isinstance(no.op, ast.Not):
                verdades = [no.operand]
            elif isinstance(no, ast.comprehension):
                verdades = no.ifs
            elif isinstance(no, ast.Call) and getattr(no.func, 'id', None) in ('bool', 'any', 'all', 'filter'):
                verdades = no.args
            elif isinstance(no, ast.Compare):
                # Compared with a boolean, or by identity: never what was meant.
                if any(e_a_chamada(x) for x in (no.left, *no.comparators)) and (
                        any(isinstance(x, ast.Constant) and isinstance(x.value, bool) for x in (no.left, *no.comparators))
                        or any(isinstance(op, (ast.Is, ast.IsNot)) for op in no.ops)):
                    achados.append(no.lineno)
            achados += [v.lineno for v in verdades if e_a_chamada(v)]
        return achados

    def test_a_leitura_que_falha_no_meio_nao_da_nao_a_ninguem(self):
        # One item found in the trash, the other needs the deletion record, and that read fails in this same call.
        for i in ('a' * 32, 'b' * 32):
            (self.manifestos / f'{i}.json').write_bytes(b'{')
        escrever_json(self.root / 'lixeira/registro.json', {'versao': 1, 'itens': [{'id': 'a' * 32, 'caso': 'alpha'}]})
        registro = self.root / apagamento.REGISTRO_APAGAMENTOS
        registro.write_text(json.dumps({'item_id': 'b' * 32, 'caso': 'gama'}) + '\n', encoding='utf-8')
        self.responde('sim', 'nao')  # control: all of it read
        ler = Path.read_bytes

        def negado(caminho):
            if caminho.name == registro.name:
                raise PermissionError(13, 'Permission denied')
            return ler(caminho)
        with mock.patch.object(Path, 'read_bytes', negado):
            self.responde('sim', 'nao_sei')

    def test_o_manifesto_de_outro_id_e_resolvido_pelo_nome_do_arquivo_e_nao_pelo_conteudo(self):
        self.manifesto(caso='alpha', item='b' * 32, nome='a' * 32)
        registro = self.root / apagamento.REGISTRO_APAGAMENTOS
        registro.write_text(''.join(json.dumps({'item_id': i, 'caso': c}) + '\n' for i, c in (('b' * 32, 'alpha'), ('a' * 32, 'beta'))),
                            encoding='utf-8')
        self.responde('nao', 'sim')

    def test_nenhum_modulo_usa_a_resposta_como_booleano(self):
        """Só vê a chamada pelo nome. O adaptador do livro (livro_ativacao) chega à função por outro nome, e aqui NÃO aparece: ali
        quem pega é o TypeError, e o teste do merge tem de exercitar o adaptador de verdade, e não um substituto dele."""
        chamada = 'apagamento.pendente_do_caso(r, c)'
        for uso in (f'if {chamada}: pass', f'if not {chamada}: pass', f'x = {chamada} or y', f'x = y and {chamada}', f'x = 1 if {chamada} else 2',
                    f'while {chamada}: pass', f'x = bool({chamada})', f'assert {chamada}', f'x = [1 for a in b if {chamada}]',
                    f'x = {chamada} is True', f'x = {chamada} == False', f'x = any([1]) and {chamada}', 'if pendente_do_caso(r, c): pass'):
            self.assertTrue(self.usos_booleanos(uso), f'controle: o teste acha {uso!r}')
        for uso in (f'if {chamada} == apagamento.NAO: pass', f'x = {chamada}', f'return_ = f({chamada})', f'x = {chamada} in (a, b)'):
            self.assertEqual(self.usos_booleanos(uso), [], uso)
        # The same for the answer of several cases: the whole answer is never a truth, and neither is the one of a case.
        varios = 'apagamento.pendente_dos_casos(r, cs)'
        for uso in (f'if {varios}: pass', f'if {varios}[c]: pass', f'x = not {varios}[c]', f'x = {varios}[c] or y', f'x = {varios}[c] is True',
                    'x = [c for c in cs if pendente_dos_casos(r, cs)[c]]'):
            self.assertTrue(self.usos_booleanos(uso), f'controle: o teste acha {uso!r}')
        for uso in (f'x = {varios}', f'if {varios}[c] == apagamento.SIM: pass', f'x = {varios}.get(c, apagamento.SIM)'):
            self.assertEqual(self.usos_booleanos(uso), [], uso)
        for arquivo in (TESTES.parent / 'scripts').glob('*.py'):
            self.assertEqual(self.usos_booleanos(arquivo.read_text(encoding='utf-8-sig')), [], arquivo.name)

    def test_o_que_espera_e_resolvido_com_uma_leitura_so(self):
        """100 sem caso: a lixeira e o registro de apagamentos são lidos uma vez por consulta, e não uma por item."""
        for n in range(100):
            (self.manifestos / f'{n:032x}.json').write_bytes(b'{')
        (self.root / apagamento.REGISTRO_APAGAMENTOS).write_bytes(b'')
        lidos, ler = [], Path.open

        def contando(caminho, *a, **k):
            if caminho.parent.name == 'lixeira':
                lidos.append(caminho.name)
            return ler(caminho, *a, **k)
        with mock.patch.object(Path, 'open', contando):
            self.assertEqual([apagamento.pendente_do_caso(self.root, c) for c in ('alpha', 'beta')], ['nao_sei'] * 2)
        self.assertEqual(sorted(lidos), ['apagamentos.jsonl'] * 2 + ['registro.json'] * 2)  # two calls
        del lidos[:]
        with mock.patch.object(Path, 'open', contando):  # ...and the two cases asked together: one call, one reading
            self.assertEqual(apagamento.pendente_dos_casos(self.root, ['alpha', 'beta']), {'alpha': 'nao_sei', 'beta': 'nao_sei'})
        self.assertEqual(sorted(lidos), ['apagamentos.jsonl', 'registro.json'])

    def test_o_custo_nao_cresce_com_a_lixeira(self):
        """Counted, not timed: the same folders listed and the same files read with 1 and with 2000 items in the trash."""
        def contar():
            listadas, lidos, scandir, read_bytes = [], [], os.scandir, Path.read_bytes
            with mock.patch.object(apagamento.os, 'scandir', lambda c: listadas.append(1) or scandir(c)), \
                    mock.patch.object(Path, 'read_bytes', lambda p: lidos.append(1) or read_bytes(p)):
                apagamento.pendente_do_caso(self.root, 'beta')
            return len(listadas), len(lidos)
        self.manifesto(caso='gama')
        um = contar()
        for n in range(2000):
            (self.root / f'lixeira/item_{n}.json').write_bytes(b'{}')
        registro = ler_json(self.root / 'lixeira/registro.json')
        chave = next(k for k, v in registro.items() if isinstance(v, list))
        registro[chave] = registro[chave] * 2000
        escrever_json(self.root / 'lixeira/registro.json', registro)
        self.assertEqual(um, contar())
        self.assertEqual(um, (1 + len(apagamento.VOLUMES), 1))

    def test_so_o_livro_e_a_fonte_protegida_podem_chamar(self):
        """Um 'sim para todos' não pode recusar cadastro nem edição (exigência do Maestro)."""
        import re
        permitidos = re.compile(r'(apagamento|fonte_protegida|origens|livro\w*|ativar_livro)\.py')
        chamada = re.compile(r'pendente_dos?_casos?')  # the answer of one case and the one of several: the same rule
        self.assertEqual([bool(chamada.search(nome)) for nome in ('pendente_do_caso(', 'pendente_dos_casos(', 'pendente(')],
                         [True, True, False], 'controle: o teste acha as duas funções, e só elas')
        for arquivo in (TESTES.parent / 'scripts').glob('*.py'):
            if chamada.search(arquivo.read_text(encoding='utf-8')):
                self.assertRegex(arquivo.name, permitidos)


class PendenteDosCasosTest(Base):
    """``pendente_dos_casos``: as respostas de várias apurações com UMA leitura (a passada do livro de registros pergunta uma
    vez por todas). Que cada resposta é a de ``pendente_do_caso`` está conferido em todos os cenários da classe acima, pelo
    ``responde`` dela; aqui, o que é próprio da pergunta conjunta."""

    def setUp(self):
        super().setUp()
        self.manifestos = self.root / apagamento.MANIFESTOS
        self.manifestos.mkdir(parents=True, exist_ok=True)

    def manifesto(self, caso, item):
        escrever_json(self.manifestos / f'{item}.json', {'item': {'id': item, 'caso': caso}, 'fase': 'renomeando', 'raizes': []})

    @contextlib.contextmanager
    def contando(self):
        """What a call lists and reads: folders, manifests, the trash's registry and the deletion record."""
        visto, scandir, ler, abrir = {'pastas': 0, 'manifestos': 0, 'lixeira': [], 'tudo': 0}, os.scandir, Path.read_bytes, Path.open

        def listando(caminho):
            visto['pastas'] += 1
            return scandir(caminho)

        def lendo(caminho, *a, **k):
            visto['manifestos'] += caminho.parent.name == apagamento.QUARENTENA
            return ler(caminho, *a, **k)

        def abrindo(caminho, *a, **k):
            visto['tudo'] += 1
            if caminho.parent.name == 'lixeira':
                visto['lixeira'].append(caminho.name)
            return abrir(caminho, *a, **k)
        with mock.patch.object(apagamento.os, 'scandir', listando), mock.patch.object(Path, 'read_bytes', lendo), \
                mock.patch.object(Path, 'open', abrindo):
            yield visto

    def test_muitas_apuracoes_custam_o_mesmo_que_uma(self):
        """O pior caso que o livro mediu: algo espera sem dizer de quem é, e cada pergunta lia a lixeira de novo. Contado, não
        cronometrado: com 1 e com 60 apurações, as mesmas pastas listadas e os mesmos arquivos lidos, uma vez cada."""
        for n in range(30):  # they wait and name no case: the trash and the deletion record have to be read
            (self.manifestos / f'{n:032x}.json').write_bytes(b'{')
        self.manifesto('gama', 'a' * 32)
        (self.root / apagamento.REGISTRO_APAGAMENTOS).write_text(json.dumps({'item_id': f'{3:032x}', 'caso': 'delta'}) + '\n', encoding='utf-8')
        casos = ['alpha', 'beta', 'gama', 'delta', *(f'caso_{n}' for n in range(56))]
        with self.contando() as uma:
            self.assertEqual(apagamento.pendente_dos_casos(self.root, ['alpha']), {'alpha': 'nao_sei'})
        with self.contando() as muitas:
            respostas = apagamento.pendente_dos_casos(self.root, casos)
        self.assertEqual(muitas, uma)
        self.assertEqual(uma, {'pastas': 1 + len(apagamento.VOLUMES), 'manifestos': 31, 'lixeira': ['registro.json', 'apagamentos.jsonl'],
                               'tudo': 33})
        self.assertEqual(respostas, {**dict.fromkeys(casos, 'nao_sei'), 'gama': 'sim', 'delta': 'sim'})
        self.assertEqual(list(respostas), casos, 'na ordem pedida')
        with self.contando() as uma_a_uma:  # control: asked one by one, everything is read once for each case
            self.assertEqual({c: apagamento.pendente_do_caso(self.root, c) for c in casos}, respostas)
        self.assertEqual(uma_a_uma, {'pastas': 60 * uma['pastas'], 'manifestos': 60 * 31, 'lixeira': uma['lixeira'] * 60, 'tudo': 60 * 33})

    def test_a_lixeira_negada_e_tentada_uma_vez_e_ninguem_recebe_nao(self):
        (self.manifestos / f"{'b' * 32}.json").write_bytes(b'{')
        self.manifesto('gama', 'a' * 32)
        tentativas = []

        def negada(caminho):
            tentativas.append(caminho.name)
            raise PermissionError(13, 'Permission denied')
        with mock.patch.object(apagamento, 'ler_json', negada):
            respostas = apagamento.pendente_dos_casos(self.root, ['alpha', 'beta', 'gama', 'delta'])
            self.assertEqual(tentativas, ['registro.json'], 'uma tentativa para as quatro apurações')
            self.assertEqual([apagamento.pendente_do_caso(self.root, c) for c in respostas], list(respostas.values()))
        self.assertEqual(tentativas, ['registro.json'] * 5, 'controle: uma a uma, uma tentativa por apuração')
        self.assertEqual(respostas, {'alpha': 'nao_sei', 'beta': 'nao_sei', 'gama': 'sim', 'delta': 'nao_sei'})

    def test_sem_nada_esperando_a_lixeira_nao_e_lida_e_nada_e_gravado(self):
        import cadastrar_documentos
        self.manifesto('gama', 'a' * 32)
        antes = {p.relative_to(self.root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.rglob('*') if p.is_file()}
        with mock.patch.object(cadastrar_documentos, '_trava', side_effect=AssertionError('trava')), \
                mock.patch.object(lixeira, 'ativos', side_effect=AssertionError('lixeira')), \
                mock.patch.object(lixeira, 'registros', side_effect=AssertionError('lixeira')), self.contando() as visto:
            self.assertEqual(apagamento.pendente_dos_casos(self.root, ['alpha', 'gama']), {'alpha': 'nao', 'gama': 'sim'})
        self.assertEqual(visto, {'pastas': 1 + len(apagamento.VOLUMES), 'manifestos': 1, 'lixeira': [], 'tudo': 1})
        self.assertEqual(antes, {p.relative_to(self.root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
                                 for p in self.root.rglob('*') if p.is_file()})

    def test_o_que_nao_e_nome_responde_sim_e_sem_nome_nenhum_nada_e_lido(self):
        self.manifesto('alpha', 'a' * 32)
        with self.contando() as visto:
            self.assertEqual(apagamento.pendente_dos_casos(self.root, []), {})
            self.assertEqual(apagamento.pendente_dos_casos(self.root, [None, '', 3, b'alpha']), {None: 'sim', '': 'sim', 3: 'sim', b'alpha': 'sim'})
            for nada in (None, 3, object()):  # not a collection of cases: no one was asked about
                self.assertEqual(apagamento.pendente_dos_casos(self.root, nada), {})
        self.assertEqual(visto, {'pastas': 0, 'manifestos': 0, 'lixeira': [], 'tudo': 0})
        # What cannot be a key has no answer; the names next to it have theirs. A name twice is one answer.
        self.assertEqual(apagamento.pendente_dos_casos(self.root, ['beta', [], {}, 'alpha', None, 'beta']), {'beta': 'nao', 'alpha': 'sim', None: 'sim'})
        self.assertEqual(apagamento.pendente_dos_casos(self.root, 'alpha'), {'alpha': 'sim'}, 'um nome sozinho é essa apuração, e não as letras dele')
        self.assertEqual(apagamento.pendente_dos_casos(self.root, (c for c in ('beta', 'alpha'))), {'beta': 'nao', 'alpha': 'sim'})
        self.assertEqual(apagamento.pendente_dos_casos(self.root, {'alpha': 1, 'beta': 2}), {'alpha': 'sim', 'beta': 'nao'})

        def cai_no_meio():
            yield 'beta'
            raise OSError(5, 'x')
        self.assertEqual(apagamento.pendente_dos_casos(self.root, cai_no_meio()), {'beta': 'nao'}, 'o que foi pedido até ali; não lança')

    def test_a_raiz_que_nao_se_ve_e_sim_para_todos_os_nomes(self):
        (self.root / 'raiz_arquivo').write_bytes(b'')
        for raiz in (self.root / 'raiz_ausente', self.root / 'raiz_arquivo', None, 3, object()):
            self.assertEqual(apagamento.pendente_dos_casos(raiz, ['alpha', 'beta', None]), {'alpha': 'sim', 'beta': 'sim', None: 'sim'})
        (self.root / 'casos' / apagamento.QUARENTENA).write_bytes(b'')  # a file where a quarantine should be: cannot be listed
        self.assertEqual(apagamento.pendente_dos_casos(self.root, ['alpha', 'beta']), {'alpha': 'sim', 'beta': 'sim'})

    def test_cada_resposta_compara_como_texto_e_lanca_como_booleano(self):
        self.manifesto('alpha', 'a' * 32)
        (self.manifestos / 'sobra.tmp').write_bytes(b'')
        respostas = apagamento.pendente_dos_casos(self.root, ['alpha', 'beta', None])
        self.assertEqual(respostas, {'alpha': 'sim', 'beta': 'nao_sei', None: 'sim'})
        self.assertEqual(json.loads(json.dumps({str(k): v for k, v in respostas.items()})), {'alpha': 'sim', 'beta': 'nao_sei', 'None': 'sim'})
        for resposta in respostas.values():
            self.assertIsInstance(resposta, apagamento.Resposta)
            for uso in (bool, lambda r: not r, lambda r: 1 if r else 2):
                with self.assertRaises(TypeError):
                    uso(resposta)
        # An answer passed back as a case is not a name: SIM, and neither function raises.
        self.assertEqual(apagamento.pendente_do_caso(self.root, apagamento.NAO), 'sim')
        self.assertEqual(apagamento.pendente_dos_casos(self.root, [apagamento.NAO]), {'nao': 'sim'})


class ComMesa(Base):
    def subir_mesa(self):
        import http.client
        from interface_pesquisa import Servidor
        self.http = http.client
        self.server = Servidor(('127.0.0.1', 0), self.root)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(3)))
        self.addCleanup(apagamento.aguardar, 60)

    def post(self, operation, data):
        con = self.http.HTTPConnection('127.0.0.1', self.server.server_port, timeout=60)
        try:
            con.request('POST', '/api/' + operation, json.dumps(data),
                        {'Content-Type': 'application/json', 'Origin': self.server.origin,
                         'X-Session-Token': self.server.token})
            resposta = con.getresponse()
            return resposta.status, json.loads(resposta.read() or b'{}')
        finally:
            con.close()


class RecusasTest(ComMesa):
    """N2 e N3 da Coruja na 6d0a0a9. Antes de mover qualquer coisa, o apagar deixava sair o erro cru do sistema (em 116 das
    554 falhas que ela forçou), com caminho interno quando o erro trazia um, e nada dizia se algo tinha sido feito. A recusa
    de que a parte volta na partida não tinha código nem inglês. E uma falha passageira ao olhar a quarentena dizia que um
    apagamento tinha ficado pela metade, sem haver nenhum."""

    CAMINHO = 'C:/dados/casos/alpha/segredo.json'

    def recusada(self, remendo, confirmacao=None):
        """(text, log lines) of a deletion refused under ``remendo``."""
        confirmacao = confirmacao or self.token()  # before the patch: the reach reads the same files
        with remendo, self.assertLogs('vlado.apagamento', 'WARNING') as aviso, self.assertRaises(ValueError) as recusa:
            apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')
        self.recusa = recusa.exception
        return str(recusa.exception), aviso.output

    def test_n2_o_erro_do_sistema_antes_de_mover_vira_recusa_fixa_com_referencia(self):
        import erros
        # (the root that cannot be seen is in test_apagar_nao_comeca_sem_ver_uma_das_raizes, blind to that one path only)
        falhas = {
            'ao ler a lixeira': ('_item', OSError(errno.EIO, 'Input/output error', self.CAMINHO), 'ao conferir o item', 'OSError, EIO'),
            'ao medir o alcance': ('alcance', PermissionError(errno.EACCES, 'Permission denied', self.CAMINHO), 'ao conferir o item',
                                   'PermissionError, EACCES'),
            'ao olhar a quarentena': ('_quarentena_ocupada', OSError(errno.EIO, 'Input/output error', self.CAMINHO),
                                      'ao conferir o item', 'OSError, EIO'),
            # The name of this number is the system's (WSAETIMEDOUT on Windows).
            'ao procurar o que espera': ('_que_esperam', TimeoutError(errno.ETIMEDOUT, 'timed out'), 'ao conferir o item',
                                         f'TimeoutError, {errno.errorcode[errno.ETIMEDOUT]}'),
            'sem número': ('alcance', OSError('rede fora'), 'ao conferir o item', 'OSError, sem número'),
            'disco cheio no manifesto': ('_gravar_manifesto', OSError(errno.ENOSPC, 'No space left on device', self.CAMINHO),
                                         'ao gravar o manifesto', 'OSError, ENOSPC'),
        }
        for nome, (onde, erro, etapa, tipo) in falhas.items():
            with self.subTest(nome=nome):
                texto, aviso = self.recusada(mock.patch.object(apagamento, onde, side_effect=erro))
                self.assertIs(self.recusa.__cause__, erro)
                self.assertTrue(texto.startswith(apagamento.NADA_APAGADO + ' (ref. '), texto)
                ref = texto[len(apagamento.NADA_APAGADO) + len(' (ref. '):-len(').')]
                self.assertEqual(texto, f'{apagamento.NADA_APAGADO} (ref. {ref}).')
                self.assertEqual((len(ref), ref.isdigit(), set(ref) <= set('0123456789abcdef')), (8, False, True))
                for proibido in (self.CAMINHO, 'alpha', 'Errno', 'segredo', 'Permission denied'):  # the raw text of the system
                    self.assertNotIn(proibido, texto)
                    self.assertNotIn(proibido, ' '.join(aviso))
                self.assertEqual(erros.codigo_de(texto), ('apagamento_nao_comecou', {'ref': ref}))
                self.assertEqual(aviso, [f"WARNING:vlado.apagamento:Apagamento definitivo {self.item['id']} não começou (ref {ref}): "
                                         f'falha {etapa} ({tipo}). Nada foi movido.'])
                self.assert_inteiro_na_lixeira()
        self.assertEqual(apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')['estado'], 'apagado')

    def test_n2_pela_mesa_a_tela_recebe_o_codigo_e_a_referencia_e_nunca_o_caminho(self):
        self.subir_mesa()
        status, alcance = self.post('lixeira-alcance', {'item': self.item['id']})
        self.assertEqual(status, 200)
        erro = PermissionError(errno.EACCES, 'Permission denied', self.CAMINHO)
        with mock.patch.object(apagamento, '_gravar_manifesto', side_effect=erro), self.assertLogs('vlado.apagamento', 'WARNING'):
            status, recusa = self.post('lixeira-apagar', {'item': self.item['id'], 'confirmacao': alcance['confirmacao'],
                                                          'nome': 'Título alpha'})
        self.assertEqual((status, recusa.get('codigo')), (400, 'apagamento_nao_comecou'))
        self.assertEqual(recusa['erro'], f"{apagamento.NADA_APAGADO} (ref. {recusa['parametros']['ref']}).")
        self.assertNotIn('segredo', json.dumps(recusa, ensure_ascii=False))
        self.assert_inteiro_na_lixeira()

    def lixeira_presa(self):
        """``lixeira.ler_json`` as with the trash's register held by an antivirus or a backup: (the patch, the reads refused)."""
        registro, ler, recusadas = self.root.resolve() / 'lixeira/registro.json', lixeira.ler_json, []

        def presa(caminho):
            if Path(caminho).resolve() == registro:
                recusadas.append(str(caminho))
                raise PermissionError(errno.EACCES, 'Permission denied', str(caminho))
            return ler(caminho)
        return mock.patch.object(lixeira, 'ler_json', presa), recusadas

    def test_n1_antes_do_apagar_o_erro_do_sistema_tambem_vira_a_recusa_fixa(self):
        """N1 da Coruja na e2690a4. A rota confere o nome digitado (duas leituras da lixeira) e a janela consulta o alcance
        ANTES de o apagar ser chamado; com a lixeira presa por um antivírus ou um backup no instante do clique, a tela recebia
        "[Errno 13] Permission denied: '<pasta da instalação>/lixeira/registro.json'", e o guia de quem opera dizia "nunca"."""
        import erros
        pasta_presa = PermissionError(errno.EACCES, 'Permission denied', self.CAMINHO)
        confirmacao = self.token()
        casos = (('ao ler a lixeira', lambda: apagamento.nome_para_confirmar(self.root, self.item['id']), None),
                 ('ao consultar o alcance', lambda: lixeira.alcance(self.root, self.item['id']), None),
                 ('ao consultar o alcance', lambda: apagamento.alcance_publico(self.root, self.item['id']),
                  mock.patch.object(apagamento, '_varrer', side_effect=pasta_presa)))
        for etapa, chamar, remendo in casos:
            with self.subTest(etapa=etapa, remendo='a pasta do item' if remendo else 'a lixeira'):
                recusadas = None
                if remendo is None:
                    remendo, recusadas = self.lixeira_presa()
                with remendo, self.assertLogs('vlado.apagamento', 'WARNING') as aviso, self.assertRaises(ValueError) as recusa:
                    chamar()
                self.assertNotEqual(recusadas, [], 'a leitura da lixeira foi mesmo recusada')
                texto = str(recusa.exception)
                self.assertIsInstance(recusa.exception.__cause__, PermissionError)
                self.assertTrue(texto.startswith(apagamento.NADA_APAGADO + ' (ref. '), texto)
                ref = texto[len(apagamento.NADA_APAGADO) + len(' (ref. '):-len(').')]
                self.assertEqual(texto, f'{apagamento.NADA_APAGADO} (ref. {ref}).')
                self.assertEqual(erros.codigo_de(texto), ('apagamento_nao_comecou', {'ref': ref}))
                self.assertEqual(aviso.output, [f"WARNING:vlado.apagamento:Apagamento definitivo {self.item['id']} não começou "
                                                f'(ref {ref}): falha {etapa} (PermissionError, EACCES). Nada foi movido.'])
                for proibido in (str(self.root.resolve()), 'registro.json', self.CAMINHO, 'alpha', 'Errno', 'Permission denied'):
                    self.assertNotIn(proibido, texto)
                    self.assertNotIn(proibido, ' '.join(aviso.output))
                self.assert_inteiro_na_lixeira()
        # What is not a failure of the system answers as before. And the inner reach still raises it: `apagar` reads it
        # inside its own block, and names its own stage.
        with self.assertRaisesRegex(ValueError, 'Só é possível apagar definitivamente um item que está na lixeira'):
            apagamento.nome_para_confirmar(self.root, 'f' * 32)
        with self.assertRaisesRegex(ValueError, 'Identificador da lixeira inválido'):
            apagamento.alcance_publico(self.root, '../fora')
        with mock.patch.object(apagamento, '_varrer', side_effect=pasta_presa), self.assertRaises(PermissionError):
            apagamento.alcance(self.root, self.item['id'])
        self.assertEqual(apagamento.nome_para_confirmar(self.root, self.item['id']), 'Título alpha')
        self.assertEqual(lixeira.alcance(self.root, self.item['id'])['confirmacao'], confirmacao)

    def test_n1_pela_mesa_a_janela_e_a_conferencia_do_nome_nunca_mostram_o_caminho(self):
        self.subir_mesa()
        status, alcance = self.post('lixeira-alcance', {'item': self.item['id']})
        self.assertEqual(status, 200)
        pedido = {'item': self.item['id'], 'confirmacao': alcance['confirmacao'], 'nome': alcance['nome_para_confirmar']}
        pasta_presa = PermissionError(errno.EACCES, 'Permission denied', str(self.root.resolve() / 'casos/alpha/documentos'))
        for operacao, dados, da_lixeira in (('lixeira-apagar', pedido, True), ('lixeira-alcance', {'item': self.item['id']}, True),
                                            ('lixeira-alcance', {'item': self.item['id']}, False)):
            with self.subTest(operacao=operacao, da_lixeira=da_lixeira):
                remendo, recusadas = (self.lixeira_presa() if da_lixeira else
                                      (mock.patch.object(apagamento, '_varrer', side_effect=pasta_presa), None))
                with remendo, self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                    status, recusa = self.post(operacao, dados)
                self.assertNotEqual(recusadas, [], 'a leitura da lixeira foi mesmo recusada')
                self.assertEqual((status, recusa.get('codigo')), (400, 'apagamento_nao_comecou'), recusa)
                self.assertEqual(recusa['erro'], f"{apagamento.NADA_APAGADO} (ref. {recusa['parametros']['ref']}).")
                self.assertIn(f"(ref {recusa['parametros']['ref']})", ' '.join(aviso.output))
                tela = json.dumps(recusa, ensure_ascii=False)
                for proibido in ('registro.json', 'documentos', 'Errno', 'Permission denied', self.root.resolve().name):
                    self.assertNotIn(proibido, tela)
                self.assert_inteiro_na_lixeira()
        status, resposta = self.post('lixeira-apagar', pedido)  # with the cause gone, the same request goes through
        self.assertEqual(status, 200, resposta)

    def test_n2_a_trava_de_cadastro_que_o_sistema_recusa_tambem_vira_a_recusa_fixa(self):
        """N2 da Coruja na e2690a4. As 5 respostas cruas que restavam, de 1.578 falhas forçadas, nasciam ao pegar a trava de
        cadastro, antes do trecho tratado: a pasta casos/ que o sistema não deixa ver, o arquivo da trava que não abre, a pasta
        da trava antiga que ele não deixa ver. A trava OCUPADA não é erro do sistema: segue com a frase dela."""
        import erros
        import trava_cadastro
        casos = self.root.resolve() / 'casos'
        criar, existe = Path.mkdir, Path.exists

        def sem_criar(caminho, *a, **k):
            if caminho == casos:
                raise PermissionError(errno.EACCES, 'Permission denied', self.CAMINHO)
            return criar(caminho, *a, **k)

        def sem_ver(caminho, *a, **k):
            if caminho == casos / trava_cadastro.ANTIGA:
                raise OSError(errno.EIO, 'Input/output error', self.CAMINHO)
            return existe(caminho, *a, **k)
        nao_abre = OSError(errno.ENOSPC, 'No space left on device', self.CAMINHO)
        falhas = {'a pasta casos/': (mock.patch.object(Path, 'mkdir', sem_criar), 'PermissionError, EACCES'),
                  'o arquivo da trava': (mock.patch.object(trava_cadastro, '_abrir', side_effect=nao_abre), 'OSError, ENOSPC'),
                  'a pasta da trava antiga': (mock.patch.object(Path, 'exists', sem_ver), 'OSError, EIO')}
        for nome, (remendo, tipo) in falhas.items():
            with self.subTest(nome=nome):
                texto, aviso = self.recusada(remendo)
                self.assertIsInstance(self.recusa.__cause__, OSError)
                ref = texto[len(apagamento.NADA_APAGADO) + len(' (ref. '):-len(').')]
                self.assertEqual(texto, f'{apagamento.NADA_APAGADO} (ref. {ref}).')
                self.assertEqual(erros.codigo_de(texto), ('apagamento_nao_comecou', {'ref': ref}))
                self.assertEqual(aviso, [f"WARNING:vlado.apagamento:Apagamento definitivo {self.item['id']} não começou (ref {ref}): "
                                         f'falha ao pegar a trava de cadastro ({tipo}). Nada foi movido.'])
                self.assert_inteiro_na_lixeira()
        confirmacao = self.token()
        with trava_cadastro.trava(self.root), self.assertRaises(trava_cadastro.TravaOcupada) as ocupada:
            apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')  # busy: the lock's own sentence
        self.assertTrue(str(ocupada.exception).startswith('Há um cadastro ou congelamento em andamento'), ocupada.exception)
        self.assert_inteiro_na_lixeira()
        self.assertEqual(apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')['estado'], 'apagado')

    def test_n2_o_guia_diz_onde_quem_opera_acha_a_referencia(self):
        guia = ' '.join((TESTES.parent / 'deploy/MONITORAMENTO.md').read_text(encoding='utf-8').split())
        inicio = apagamento.NADA_APAGADO[:apagamento.NADA_APAGADO.index('. ')]  # the first sentence, as the screen shows it
        etapas = ('ao consultar o alcance', 'ao ler a lixeira', 'ao pegar a trava de cadastro', 'ao conferir o item',
                  'ao gravar o manifesto')
        for trecho in (inicio, f'`{apagamento.log.name}`', '`(ref. 1a2b3c4d)`', 'grep "ref 1a2b3c4d"',
                       f'{", ".join(etapas[:-1])} ou {etapas[-1]}', 'o caminho que o erro traz não é gravado',
                       'a consulta do que seria apagado e a conferência do nome digitado'):
            self.assertIn(trecho, guia)
        # ...and the stages the guide names are the ones the program writes in the log, each in one place
        fonte = (TESTES.parent / 'scripts/apagamento.py').read_text(encoding='utf-8')
        for etapa in etapas:
            self.assertEqual(fonte.count(f"_nada_apagado(identificador, exc, '{etapa}')"), 1)
        self.assertEqual(fonte.count('_nada_apagado(identificador, exc, '), len(etapas))

    def test_a_referencia_nunca_e_so_de_digitos(self):
        """A tela recebe a referência como parâmetro do código, e ali um texto só de dígitos chega como número, sem os zeros
        da frente: quem opera procuraria no registro uma referência que não está lá."""
        import erros
        with mock.patch.object(apagamento.secrets, 'token_hex', side_effect=['00123456', '99999999', '0a123456']):
            self.assertEqual(apagamento._referencia(), '0a123456')
        self.assertEqual(erros.codigo_de(f'{apagamento.NADA_APAGADO} (ref. 0a123456).'), ('apagamento_nao_comecou', {'ref': '0a123456'}))

    def test_n3_as_recusas_do_apagamento_tem_codigo_e_ingles_cada_uma_o_seu(self):
        import erros
        ingles = (TESTES.parent / 'interface/i18n_en.js').read_text(encoding='utf-8')
        codigos = {apagamento.VOLTA_NA_PARTIDA: 'apagamento_volta_na_partida',
                   apagamento.INTEIRO_ATE_A_PARTIDA: 'apagamento_inteiro_ate_a_partida',
                   f'{apagamento.NADA_APAGADO} (ref. 0a1b2c3d).': 'apagamento_nao_comecou',
                   apagamento.CONFLITO_NO_APAGAR: 'apagamento_em_conflito',
                   apagamento.CONFIRMADO_SEM_CONCLUIR: 'apagamento_confirmado',
                   apagamento.FALHA_SEM_SABER: 'apagamento_incerto',
                   apagamento.FERRAMENTA_EM_CURSO: 'ferramenta_em_curso',
                   f'{apagamento.PENDENTE} do item {self.item["id"]}.': 'apagamento_pendente',
                   apagamento.LEITURA_FALHOU: 'falha_leitura',
                   'Não foi possível apagar tudo (arquivo em uso ou sem permissão). O item continua na lixeira; feche programas '
                   'que usem esses arquivos e tente de novo.': 'apagamento_incompleto'}
        for texto, codigo in codigos.items():
            with self.subTest(codigo=codigo):
                self.assertEqual(erros.codigo_de(texto)[0], codigo)
                self.assertIn(f'    {codigo}: "', ingles)
        self.assertIn('(ref. {ref})."', next(l for l in ingles.splitlines() if l.startswith('    apagamento_nao_comecou: "')))

    def test_as_recusas_que_mandam_reiniciar_dizem_o_que_faz_quem_nao_reinicia_a_mesa(self):
        """Three refusals tell the person to restart the Mesa. In the hosted installation that is not hers to do, and two of
        them stopped there (sentence review of 04/12/2026). The three say the same way out, with the same words, in
        Portuguese and in English; and no sentence of the deletion tells to restart without it."""
        ingles = (TESTES.parent / 'interface/i18n_en.js').read_text(encoding='utf-8').splitlines()
        saida = 'reinicie a Mesa; se isso não cabe a você, avise quem opera o Vlado.'
        saida_en = 'restart the Mesa; if that is not yours to do, tell whoever operates Vlado.'
        for texto, codigo in ((apagamento.VOLTA_NA_PARTIDA, 'apagamento_volta_na_partida'),
                              (apagamento.INTEIRO_ATE_A_PARTIDA, 'apagamento_inteiro_ate_a_partida'),
                              (apagamento.PENDENTE, 'apagamento_pendente')):
            with self.subTest(codigo=codigo):
                self.assertEqual(texto.count(saida), 1)
                self.assertEqual(next(l for l in ingles if l.startswith(f'    {codigo}: "')).count(saida_en), 1)
        for nome, texto in vars(apagamento).items():
            if nome.isupper() and isinstance(texto, str) and 'reinicie a Mesa' in texto:
                with self.subTest(frase=nome):
                    self.assertEqual(texto.count('reinicie a Mesa'), texto.count(saida))
        for linha in ingles:
            if linha.startswith('    apagamento_') and 'restart the Mesa' in linha:
                with self.subTest(ingles=linha.split(':')[0].strip()):
                    self.assertEqual(linha.count('restart the Mesa'), linha.count(saida_en))

    def test_n3_a_quarentena_que_nao_se_ve_nao_e_a_que_tem_algo(self):
        pasta = self.root.resolve() / 'conversas' / apagamento.QUARENTENA / self.item['id']
        relativo = f'conversas/{apagamento.QUARENTENA}/{self.item["id"]}'
        ocupada = lambda: apagamento._quarentena_ocupada(self.root.resolve(), relativo)  # noqa: E731
        self.assertFalse(ocupada())  # absent
        pasta.mkdir(parents=True)
        self.assertFalse(ocupada())  # a real folder, empty
        (pasta / '0').mkdir()
        self.assertTrue(ocupada())
        (pasta / '0').rmdir()
        lstat, listdir = os.lstat, os.listdir

        def sem_ver(caminho, *a, **k):
            if os.fspath(caminho) == os.fspath(pasta):
                raise PermissionError(errno.EACCES, 'Permission denied')
            return lstat(caminho, *a, **k)

        def sem_listar(caminho='.'):
            if os.fspath(caminho) == os.fspath(pasta):
                raise PermissionError(errno.EACCES, 'Permission denied')
            return listdir(caminho)
        for remendo in (mock.patch.object(apagamento.os, 'lstat', sem_ver), mock.patch.object(apagamento.os, 'listdir', sem_listar)):
            with remendo:
                self.assertFalse(apagamento._quarentena_livre(self.root.resolve(), relativo))  # in doubt, not free
                with self.assertRaises(PermissionError):
                    ocupada()
        pasta.rmdir()
        pasta.write_bytes(b'')  # a file where the folder should be
        self.assertTrue(ocupada())
        pasta.unlink()
        alvo = self.root / 'casos/vazio_de_outro'
        alvo.mkdir()
        with ligacao(pasta, alvo):  # a link to an empty folder is not the empty folder
            self.assertTrue(ocupada())

    def test_n3_a_falha_passageira_ao_olhar_a_quarentena_nao_diz_que_um_apagamento_ficou_pela_metade(self):
        confirmacao, lstat = self.token(), os.lstat
        pasta = os.fspath(self.root.resolve() / 'conversas' / apagamento.QUARENTENA / self.item['id'])

        def sem_ver(caminho, *a, **k):
            if os.fspath(caminho) == pasta:
                raise PermissionError(errno.EACCES, 'Permission denied', pasta)
            return lstat(caminho, *a, **k)
        texto, _ = self.recusada(mock.patch.object(apagamento.os, 'lstat', sem_ver), confirmacao)
        self.assertNotIn('ficou pela metade', texto)
        self.assertTrue(texto.startswith(apagamento.NADA_APAGADO), texto)
        self.assert_inteiro_na_lixeira()
        self.assertEqual(apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')['estado'], 'apagado')

    def test_n2_o_manifesto_que_ganhou_nome_sem_nada_movido_sai_na_hora_e_se_nao_sai_espera_a_partida(self):
        """A pasta dos manifestos recusa o fsync depois de o manifesto ganhar o nome: nada foi movido, e o manifesto não é
        mapa de nada. Ele sai com a recusa e o item fica livre; se nem ele sai, a pessoa é mandada esperar a partida."""
        confirmacao, remover = self.token(), Path.unlink
        nome = f'{self.item["id"]}.json'

        def preso(caminho, *a, **k):
            if caminho.name == nome and caminho.parent.name == apagamento.QUARENTENA:
                raise PermissionError(13, 'arquivo em uso')
            return remover(caminho, *a, **k)
        pasta_recusa = (mock.patch.object(apagamento, 'PASTA_TEM_FSYNC', True),
                        mock.patch.object(apagamento, '_fsync_da_pasta', side_effect=OSError(errno.EIO, 'Input/output error')))
        with pasta_recusa[0], pasta_recusa[1]:
            texto, aviso = self.recusada(contextlib.nullcontext(), confirmacao)
        self.assertTrue(texto.startswith(apagamento.NADA_APAGADO), texto)
        self.assertIn('falha ao gravar o manifesto (OSError, EIO)', aviso[0])
        self.assertEqual(self.manifestos(), [])
        self.assertFalse(apagamento.pendente(self.root, self.item))
        self.assert_inteiro_na_lixeira()
        with pasta_recusa[0], pasta_recusa[1], mock.patch.object(Path, 'unlink', preso):
            texto, aviso = self.recusada(contextlib.nullcontext(), confirmacao)
        self.assertEqual(texto, apagamento.INTEIRO_ATE_A_PARTIDA)  # nothing was set aside: the sentence does not say it was
        self.assertIn('nada foi movido e o manifesto gravado não saiu (OSError)', aviso[0])
        self.assertEqual(self.retrato(), self.antes)  # nothing was moved
        self.assertEqual([m['fase'] for m in self.manifestos()], ['renomeando'])
        self.assertTrue(apagamento.pendente(self.root, self.item))
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assert_inteiro_na_lixeira()
        self.assertEqual(apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')['estado'], 'apagado')

    def test_o_manifesto_que_nao_sai_depois_de_tudo_voltar_e_dito_como_inteiro_ate_a_partida(self):
        confirmacao, renomear, remover, idas = self.token(), os.rename, Path.unlink, [0]

        def em_uso(origem, destino):
            if not na_quarentena(origem):
                idas[0] += 1
                if idas[0] > 1:  # the second root is in use: the first one goes back
                    raise PermissionError(13, 'arquivo em uso')
            return renomear(origem, destino)

        def preso(caminho, *a, **k):
            if caminho.name == f'{self.item["id"]}.json' and caminho.parent.name == apagamento.QUARENTENA:
                raise PermissionError(13, 'arquivo em uso')
            return remover(caminho, *a, **k)
        with mock.patch('apagamento.ESPERA_S', 0), mock.patch('apagamento.os.rename', side_effect=em_uso), \
                mock.patch.object(Path, 'unlink', preso):
            texto, _ = self.recusada(contextlib.nullcontext(), confirmacao)
        # Not the raw "[Errno 13]", not "continua na lixeira" (it is held), and not "parte do item já tinha sido separada".
        self.assertEqual(texto, apagamento.INTEIRO_ATE_A_PARTIDA)
        self.assertEqual(self.retrato(), self.antes)  # every root is back
        self.assertEqual([m['fase'] for m in self.manifestos()], ['renomeando'])
        self.assertTrue(apagamento.pendente(self.root, self.item))
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assert_inteiro_na_lixeira()


class PendenteTest(ComMesa):
    """The Coruja's remark: after a rename undone only in part, the trash kept offering Restore and Delete for
    the item while the refusal said not to. Now it flags the item and refuses both until the next start."""

    def pela_metade(self):
        real, feitas = os.rename, [0]

        def em_uso(origem, destino):
            if apagamento.QUARENTENA in Path(origem).parts:  # putting a root back: in use too
                raise PermissionError(13, 'arquivo em uso')
            feitas[0] += 1
            if feitas[0] > 1:  # the second root is in use
                raise PermissionError(13, 'arquivo em uso')
            return real(origem, destino)
        with mock.patch('apagamento.ESPERA_S', 0), mock.patch('apagamento.os.rename', side_effect=em_uso), \
                self.assertLogs('vlado.apagamento', 'WARNING'), \
                self.assertRaisesRegex(ValueError, 'volta à lixeira na próxima partida'):
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertEqual([m['fase'] for m in self.manifestos()], ['renomeando'])

    def pendentes(self):
        return {i['id']: i['apagamento_pendente'] for i in apagamento.marcar_pendentes(self.root, lixeira.ativos(self.root))}

    def test_item_pela_metade_sinalizado_e_recusado_ate_a_partida(self):
        self.assertFalse(lixeira.alcance(self.root, self.item['id'])['apagamento_pendente'])
        self.pela_metade()
        manifestos = self.manifestos()
        self.assertTrue(lixeira.alcance(self.root, self.item['id'])['apagamento_pendente'])
        self.assertEqual(self.pendentes(), {self.item['id']: True})
        with self.assertRaises(ValueError) as recusa:
            lixeira.restaurar(self.root, self.item['id'])
        self.assertEqual(str(recusa.exception), f"{apagamento.PENDENTE} do item {self.item['id']}.")
        with self.assertRaises(ValueError) as recusa:
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertEqual(str(recusa.exception), f"{apagamento.PENDENTE} do item {self.item['id']}.")
        self.assertEqual(self.manifestos(), manifestos)  # what the next start needs is untouched
        self.assertEqual([i['id'] for i in lixeira.ativos(self.root)], [self.item['id']])
        apagamento.retomar(self.root)  # the next start
        self.assert_inteiro_na_lixeira()
        self.assertEqual(self.pendentes(), {self.item['id']: False})
        self.assertFalse(lixeira.alcance(self.root, self.item['id'])['apagamento_pendente'])
        lixeira.restaurar(self.root, self.item['id'])  # now it can
        self.assertEqual(lixeira.ativos(self.root), [])

    def test_item_da_mesma_apuracao_tambem_espera_e_o_de_outra_nao(self):
        # A conversation of the case may have its folder in that quarantine: deleting it now would be
        # undone by the next start (the folder comes back), so it waits too. Another case does not.
        conversa = lixeira.adicionar(self.root, 'conversa', 'alpha', 'Pergunta sintética', conversa=CHAT, rodadas=['R001'])
        outra = lixeira.adicionar(self.root, 'caso', 'beta', 'Título beta')
        self.pela_metade()
        self.assertEqual(self.pendentes(), {self.item['id']: True, conversa['id']: True, outra['id']: False})
        token = lixeira.alcance(self.root, conversa['id'])['confirmacao']
        with self.assertRaises(ValueError) as recusa:
            apagamento.apagar(self.root, conversa['id'], token, quem='admin')
        self.assertEqual(str(recusa.exception), f"{apagamento.PENDENTE} do item {self.item['id']}.")
        with self.assertRaises(ValueError) as recusa:
            lixeira.restaurar(self.root, conversa['id'])
        self.assertEqual(str(recusa.exception), f"{apagamento.PENDENTE} do item {self.item['id']}.")
        apagamento.retomar(self.root)
        self.assertEqual(self.pendentes(), {self.item['id']: False, conversa['id']: False, outra['id']: False})
        self.assertEqual(self.retrato(), self.antes)

    # --- what holds the item, and in which phase (R5 of the Coruja in 6d0a0a9) ------------------------------------------
    # The note of the pending line sent the person to a notice of the start, which nobody sees when the Mesa is opened by
    # its shortcut, and the buttons that would refuse with the id are off. The list says the id and the phase.

    def seguram(self):
        return {i['id']: i.get('apagamento_seguram') for i in apagamento.marcar_pendentes(self.root, lixeira.ativos(self.root))}

    def test_a_lista_e_o_alcance_dizem_o_id_que_segura_e_a_fase(self):
        conversa = lixeira.adicionar(self.root, 'conversa', 'alpha', 'Pergunta sintética', conversa=CHAT, rodadas=['R001'])
        outra = lixeira.adicionar(self.root, 'caso', 'beta', 'Título beta')
        self.assertEqual(self.seguram(), {self.item['id']: None, conversa['id']: None, outra['id']: None})
        self.assertNotIn('apagamento_seguram', lixeira.alcance(self.root, self.item['id']))
        # A rename undone only in part: the next start puts it back. It holds every item of the case, so on the line of
        # the conversation the id is not the line's own; the other case has nothing to say.
        self.pela_metade()
        do_caso = [{'item': self.item['id'], 'fase': 'renomeando'}]
        self.assertEqual(self.seguram(), {self.item['id']: do_caso, conversa['id']: do_caso, outra['id']: None})
        marcados = {i['id']: i for i in apagamento.marcar_pendentes(self.root, lixeira.ativos(self.root))}
        self.assertNotIn('apagamento_seguram', marcados[outra['id']])  # absent, not empty: nothing holds it
        self.assertEqual(set(marcados[conversa['id']]) - set(conversa), {'apagamento_pendente', 'apagamento_seguram'})
        for item in (self.item, conversa):
            alcance = lixeira.alcance(self.root, item['id'])
            self.assertEqual((alcance['apagamento_pendente'], alcance['apagamento_seguram']), (True, do_caso), item['tipo'])
        self.assertNotIn('apagamento_seguram', lixeira.alcance(self.root, outra['id']))
        # Ids and phases only: no title, no case, no path of what waits.
        self.assertEqual({chave for entrada in do_caso for chave in entrada}, {'item', 'fase'})
        # The place taken before the original went back: the start cannot settle it, and says so in the phase.
        (self.root / 'casos/alpha').mkdir()
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual(apagamento.retomar(self.root)['conflitos'], 1)
        em_conflito = [{'item': self.item['id'], 'fase': 'conflito'}]
        self.assertEqual(self.seguram(), {self.item['id']: em_conflito, conversa['id']: em_conflito, outra['id']: None})
        self.assertEqual(lixeira.alcance(self.root, conversa['id'])['apagamento_seguram'], em_conflito)
        # The person takes the recreated folder out of the way and the next start settles it: nothing is said any more.
        (self.root / 'casos/alpha').rmdir()
        apagamento.retomar(self.root)
        self.assertEqual(self.seguram(), {self.item['id']: None, conversa['id']: None, outra['id']: None})
        self.assertEqual(self.retrato(), self.antes)

    def test_o_apagamento_confirmado_que_nao_concluiu_segura_so_o_proprio_item(self):
        conversa = lixeira.adicionar(self.root, 'conversa', 'alpha', 'Pergunta sintética', conversa=CHAT, rodadas=['R001'])
        with mock.patch.object(apagamento, '_atualizar_registros', side_effect=PermissionError(13, 'x')), \
                self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaises(ValueError) as recusa:
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertEqual(str(recusa.exception), apagamento.CONFIRMADO_SEM_CONCLUIR)
        self.assertEqual([m['fase'] for m in self.manifestos()], ['removendo'])
        self.assertEqual(self.seguram(), {self.item['id']: [{'item': self.item['id'], 'fase': 'removendo'}], conversa['id']: None})
        apagamento.retomar(self.root)  # the next start concludes by itself
        self.assertEqual(self.seguram(), {})
        self.assert_apagado_sem_sobra()

    def test_o_que_espera_uma_pessoa_vem_sem_fase(self):
        """No manifest that can be read for the id: one that cannot be read, a quarantine with none. ``fase`` is None."""
        conversa = lixeira.adicionar(self.root, 'conversa', 'alpha', 'Pergunta sintética', conversa=CHAT, rodadas=['R001'])
        outra = lixeira.adicionar(self.root, 'caso', 'beta', 'Título beta')
        manifesto = self.root / apagamento.MANIFESTOS / f"{self.item['id']}.json"
        manifesto.parent.mkdir(parents=True)
        manifesto.write_bytes(b'{"esquema": 1, "fase": "renom')  # cut short
        sem_fase = [{'item': self.item['id'], 'fase': None}]
        self.assertEqual(self.seguram(), {self.item['id']: sem_fase, conversa['id']: sem_fase, outra['id']: None})
        manifesto.write_bytes(json.dumps({'esquema': 1, 'item': {'id': self.item['id'], 'tipo': 'caso', 'caso': 'alpha'},
                                          'fase': 'de outra versão', 'raizes': []}).encode('utf-8'))  # a phase nobody knows
        self.assertEqual(self.seguram()[self.item['id']], sem_fase)
        manifesto.unlink()
        self.assertEqual(self.seguram()[self.item['id']], None)
        orfa = self.root / 'casos' / apagamento.QUARENTENA / outra['id'] / '0'
        orfa.mkdir(parents=True)
        (orfa / 'manifesto.json').write_text('{}', encoding='utf-8')  # a quarantine with no manifest: may be an original
        da_outra = [{'item': outra['id'], 'fase': None}]
        self.assertEqual(self.seguram(), {self.item['id']: None, conversa['id']: None, outra['id']: da_outra})
        self.assertEqual(lixeira.alcance(self.root, outra['id'])['apagamento_seguram'], da_outra)

    def test_a_lista_nomeia_os_mesmos_tres_que_a_recusa(self):
        ids = sorted(f'{n:x}' * 32 for n in (9, 3, 12, 5))
        (self.root / apagamento.MANIFESTOS).mkdir(parents=True)
        with (self.root / apagamento.REGISTRO_APAGAMENTOS).open('a', encoding='utf-8') as registro:
            for item_id in ids:  # the deletion record says their case: each holds every item of it
                registro.write(json.dumps({'item_id': item_id, 'caso': 'alpha'}) + '\n')
                (self.root / apagamento.MANIFESTOS / f'{item_id}.json').write_bytes(b'{')
        self.assertEqual(apagamento.NOMEADOS, 3)
        self.assertEqual(self.seguram()[self.item['id']], [{'item': i, 'fase': None} for i in ids[:3]])
        with self.assertRaises(ValueError) as recusa:
            lixeira.restaurar(self.root, self.item['id'])
        self.assertEqual(str(recusa.exception), f"{apagamento.PENDENTE} do item {', '.join(ids[:3])}.")

    def test_sem_conseguir_ler_as_pastas_tudo_fica_pendente_e_ninguem_diz_por_que(self):
        outra = lixeira.adicionar(self.root, 'caso', 'beta', 'Título beta')
        with mock.patch.object(apagamento, '_nomes', side_effect=PermissionError(13, 'negado')):
            marcados = apagamento.marcar_pendentes(self.root, lixeira.ativos(self.root))
            self.assertEqual(apagamento._marca(self.root, self.item), {'apagamento_pendente': True})
        self.assertEqual({i['id']: i['apagamento_pendente'] for i in marcados}, {self.item['id']: True, outra['id']: True})
        self.assertFalse([i for i in marcados if 'apagamento_seguram' in i])

    def test_o_portao_do_servico_hospedado_so_entrega_o_que_segura_itens_da_propria_redacao(self):
        import autorizacao
        outra = lixeira.adicionar(self.root, 'caso', 'beta', 'Título beta')
        self.pela_metade()
        orfa = self.root / 'casos' / apagamento.QUARENTENA / outra['id'] / '0'
        orfa.mkdir(parents=True)
        (orfa / 'x').write_text('x', encoding='utf-8')
        resposta = {'casos': [], 'conversas': [], 'lixeira': apagamento.marcar_pendentes(self.root, lixeira.ativos(self.root))}
        for casos, ids in ((('alpha',), {self.item['id']}), (('beta',), {outra['id']}), ((), set())):
            vista = autorizacao.filtrar(self.root, 'piloto', {'papel': 'dono', 'casos': casos}, 'gerenciar-listar', resposta)
            self.assertEqual({i['id'] for i in vista['lixeira']}, ids, casos)
            # What holds an item of a case is of that case (or the item itself): no id of another newsroom's deletion.
            self.assertEqual({s['item'] for i in vista['lixeira'] for s in i['apagamento_seguram']}, ids, casos)

    def test_pela_mesa_o_sinal_e_as_recusas_com_codigo(self):
        self.subir_mesa()
        self.pela_metade()
        status, lista = self.post('gerenciar-listar', {})
        self.assertEqual((status, [(i['id'], i['apagamento_pendente']) for i in lista['lixeira']]),
                         (200, [(self.item['id'], True)]))
        self.assertEqual(lista['lixeira'][0]['apagamento_seguram'], [{'item': self.item['id'], 'fase': 'renomeando'}])
        status, alcance = self.post('lixeira-alcance', {'item': self.item['id']})
        self.assertEqual((status, alcance['apagamento_pendente']), (200, True))
        self.assertEqual(alcance['apagamento_seguram'], [{'item': self.item['id'], 'fase': 'renomeando'}])
        esperado = (400, f"{apagamento.PENDENTE} do item {self.item['id']}.", 'apagamento_pendente')
        status, recusa = self.post('restaurar', {'item': self.item['id']})
        self.assertEqual((status, recusa.get('erro'), recusa.get('codigo')), esperado)
        status, recusa = self.post('lixeira-apagar', {'item': self.item['id'], 'confirmacao': alcance['confirmacao'],
                                                      'nome': 'Título alpha'})
        self.assertEqual((status, recusa.get('erro'), recusa.get('codigo')), esperado)
        apagamento.retomar(self.root)
        self.assert_inteiro_na_lixeira()


class MesaRespondeTest(ComMesa):
    """Through the server: the deletion's answer comes back at once and other operations that take
    the cadastro lock and the conversations' lock answer while the files are still being removed."""

    def setUp(self):
        super().setUp()
        grande = self.root / 'casos/alpha/derivados_grandes'
        grande.mkdir()
        for numero in range(1500):
            (grande / f'f{numero:05}.txt').write_bytes(b'x' * 64)
        self.antes = self.retrato()
        self.subir_mesa()

    def test_mesa_responde_durante_um_apagamento_grande(self):
        real = os.unlink

        def devagar(caminho, *args, **kwargs):  # 1500+ files at 4 ms: about 6 s of removal
            if na_quarentena(caminho):
                time.sleep(0.004)
            return real(caminho, *args, **kwargs)
        status, alcance = self.post('lixeira-alcance', {'item': self.item['id']})
        self.assertEqual(status, 200, alcance)
        with mock.patch('apagamento.os.unlink', side_effect=devagar):
            inicio = time.monotonic()
            status, feito = self.post('lixeira-apagar', {'item': self.item['id'], 'confirmacao': alcance['confirmacao'],
                                                         'nome': 'Título alpha'})
            self.assertEqual((status, feito.get('estado')), (200, 'apagado'), feito)
            self.assertLess(time.monotonic() - inicio, 3)  # the answer does not wait for the files
            self.assertTrue(self.quarentena())  # still being removed
            inicio = time.monotonic()
            status, lista = self.post('gerenciar-listar', {})  # takes the cadastro lock and the conversations' lock
            self.assertEqual(status, 200, lista)
            self.assertLess(time.monotonic() - inicio, 1.5)
            self.assertEqual(lista['lixeira'], [])
            self.assertTrue(self.quarentena(), 'a remoção terminou antes da conferência: o teste não mediu nada')
            self.assertTrue(apagamento.aguardar(60))
        self.assert_apagado_sem_sobra()


class ContencaoTest(Base):
    """O que a contenção publicou (P83 (b) e P84 (a), 251a238) e continua valendo por cima do B1: na dúvida a partida
    espera, a quarentena do próprio item recusa o apagamento, e a quarentena VAZIA não recusa nem prende nada. Onde a
    fase ``conflito`` e o manifesto conferido do B1 mudaram o que acontece, o teste diz o que mudou."""

    def cair_na_segunda(self):
        real, vezes = os.rename, [0]

        def cai_na_segunda(origem, destino):
            vezes[0] += 1
            if vezes[0] == 2:
                raise Queda()
            return real(origem, destino)
        with mock.patch('apagamento.os.rename', side_effect=cai_na_segunda), self.assertRaises(Queda):
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        return self.root / apagamento.MANIFESTOS / f'{self.item["id"]}.json'

    def retrato_do_disco(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob('*')
                if p.is_file() and p.name != '.cadastro.trava'}

    def pendente_do_item(self):
        return f"{apagamento.PENDENTE} do item {self.item['id']}."

    def test_manifesto_ilegivel_ou_de_fase_desconhecida_espera_e_nada_e_apagado(self):
        # Until P83 (b): an unreadable manifest concluded the deletion from the trash, and an unknown phase concluded too.
        # ``conflito`` left the list of unknown phases: it is a phase now, and its undo is tried again (ConflitoTest).
        manifesto = self.cair_na_segunda()
        bom, dados = manifesto.read_bytes(), ler_json(manifesto)
        formas = [b'{quebrado', b'', b'\0' * 80, b'[]', b'null', b'\xff\xfe', b'{}', b'{"fase": "removendo"}', b'{"item": {}, "fase": "removendo"}',
                  *(json.dumps({**dados, 'fase': fase}).encode() for fase in ('fase_nova', 'removendo ', 'REMOVENDO', '', None, 1))]
        for conteudo in formas:
            with self.subTest(conteudo=conteudo[-60:]):
                manifesto.write_bytes(conteudo)
                antes = self.retrato_do_disco()
                for _ in range(2):
                    with mock.patch('apagamento.ESPERA_S', 0), self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'esperam': 1})
                    self.assertEqual(self.retrato_do_disco(), antes)
                    linhas = [linha for linha in aviso.output if self.item['id'] in linha]
                    self.assertEqual(len(linhas), 1, 'uma linha por item')
                    self.assertNotIn('alpha', linhas[0])
                self.assertEqual([i['id'] for i in lixeira.ativos(self.root)], [self.item['id']])
        manifesto.write_bytes(bom)  # readable again: the next start puts the item back, whole
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assert_inteiro_na_lixeira()

    def test_a_leitura_do_manifesto_que_falha_espera_nas_duas_fases(self):
        for fase in ('renomeando', 'removendo'):
            for erro in (PermissionError(13, 'x'), OSError(5, 'x')):
                with self.subTest(fase=fase, erro=erro):
                    manifesto = self.cair_na_segunda()
                    escrever_json(manifesto, {**ler_json(manifesto), 'fase': fase})
                    antes, ler = self.retrato_do_disco(), Path.read_bytes

                    def falha(caminho, erro=erro, ler=ler, manifesto=manifesto.resolve()):  # the manifest is read as bytes now
                        if caminho == manifesto:
                            raise erro
                        return ler(caminho)
                    with mock.patch('apagamento.ESPERA_S', 0), mock.patch.object(Path, 'read_bytes', falha), \
                            self.assertLogs('vlado.apagamento', 'WARNING'):
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'esperam': 1})
                    self.assertEqual(self.retrato_do_disco(), antes)
                    escrever_json(manifesto, {**ler_json(manifesto), 'fase': 'renomeando'})
                    apagamento.retomar(self.root)

    def test_a_listagem_dos_manifestos_que_falha_nao_faz_de_toda_quarentena_orfa(self):
        self.cair_na_segunda()
        antes, listdir = self.retrato_do_disco(), os.listdir

        def negado(caminho='.'):
            if Path(caminho) == self.root.resolve() / apagamento.MANIFESTOS:
                raise PermissionError(13, 'Permission denied')
            return listdir(caminho)
        scandir = os.scandir

        def negado_scandir(caminho='.'):  # Path.glob goes through scandir, and hides this
            if Path(caminho) == self.root.resolve() / apagamento.MANIFESTOS:
                raise PermissionError(13, 'Permission denied')
            return scandir(caminho)
        with mock.patch.object(apagamento.os, 'listdir', negado), mock.patch.object(apagamento.os, 'scandir', negado_scandir), \
                self.assertRaises(PermissionError):
            apagamento.retomar(self.root)
        self.assertEqual(self.retrato_do_disco(), antes)
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assert_inteiro_na_lixeira()

    def test_o_manifesto_com_o_nome_de_outro_item_espera_e_a_quarentena_que_ele_nao_cobre_tambem(self):
        # Published: said once, because the id written INSIDE the manifest counted as known. By the rule of the B1 a
        # manifest only counts under its own name: it waits, and the quarantine it does not answer for waits as an orphan.
        manifesto = self.cair_na_segunda()
        outro = manifesto.with_name('f' * 32 + '.json')
        manifesto.rename(outro)
        escrever_json(outro, {**ler_json(outro), 'fase': 'x'})
        antes = self.retrato_do_disco()
        with mock.patch('apagamento.ESPERA_S', 0), self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'orfas': 1, 'esperam': 2})
        self.assertEqual((len(aviso.output), self.retrato_do_disco()), (2, antes))
        self.assertTrue(apagamento.pendente(self.root, self.item), 'o item da quarentena continua preso')

    def test_a_orfa_com_o_original_da_raiz_recriada_nao_e_apagada(self):
        # What the published version left behind: the manifest gone, and the original in the quarantine.
        original = self.root / 'casos' / apagamento.QUARENTENA / self.item['id'] / '0'
        original.parent.mkdir(parents=True)
        os.rename(self.root / 'casos/alpha', original)
        (self.root / 'casos/alpha').mkdir()
        (self.root / 'casos/alpha/recriado.txt').write_text('recriado', encoding='utf-8')
        antes = self.retrato_do_disco()
        for _ in range(2):
            with self.assertLogs('vlado.apagamento', 'WARNING'):
                self.assertEqual(apagamento.retomar(self.root)['esperam'], 1)
            self.assertEqual(self.retrato_do_disco(), antes)

    def test_a_queda_com_a_raiz_recriada_nao_custa_o_original_nas_partidas_seguintes(self):
        # Published: undone at the first start, and the leftover waited as an orphan. Now the manifest stays, in ``conflito``.
        self.cair_na_segunda()
        original = {p.read_bytes() for p in self.quarentena() if p.is_file()}
        (self.root / 'casos/alpha').mkdir(parents=True, exist_ok=True)
        (self.root / 'casos/alpha/recriado.txt').write_text('recriado', encoding='utf-8')
        for _ in range(3):  # it is said already at the first start
            with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'conflitos': 1, 'esperam': 1})
            self.assertEqual(len([linha for linha in aviso.output if self.item['id'] in linha]), 1)
            self.assertEqual({p.read_bytes() for p in self.quarentena() if p.is_file()}, original)
        self.assertEqual([m['fase'] for m in self.manifestos()], [apagamento.CONFLITO])
        self.assertEqual((self.root / 'casos/alpha/recriado.txt').read_text(encoding='utf-8'), 'recriado')

    def test_a_origem_que_nao_se_ve_num_instante_nao_tem_o_arquivo_recriado_substituido(self):
        # R6 of the Coruja. Windows refuses a rename onto a file: there os.replace stands for what os.rename does on Linux.
        renomear = os.replace if os.name == 'nt' else os.rename
        for erro in (OSError(5, 'x'), PermissionError(13, 'x'), NotADirectoryError(20, 'x')):
            with self.subTest(erro=erro):
                self.setUp()
                aviso = self.root.resolve() / 'casos/.aviso_sigilo/alpha.json'
                aviso.parent.mkdir(parents=True)
                aviso.write_text('antigo', encoding='utf-8')
                gravar, lstat, falhas = apagamento._gravar_manifesto, os.lstat, []

                def cai_no_ponto_sem_volta(root, manifesto, gravar=gravar):
                    if manifesto['fase'] == 'removendo':
                        raise Queda
                    gravar(root, manifesto)

                def um_instante(caminho, *a, aviso=aviso, erro=erro, lstat=lstat, falhas=falhas, **k):
                    if os.fspath(caminho) == os.fspath(aviso) and not falhas:
                        falhas.append(1)
                        raise erro
                    return lstat(caminho, *a, **k)
                with mock.patch.object(apagamento, '_gravar_manifesto', cai_no_ponto_sem_volta), self.assertRaises(Queda):
                    apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
                self.assertFalse(aviso.exists())
                aviso.parent.mkdir(exist_ok=True)
                aviso.write_text('novo', encoding='utf-8')
                with mock.patch('apagamento.os.rename', side_effect=renomear) as renomeios:
                    with mock.patch.object(apagamento.os, 'lstat', um_instante), self.assertLogs('vlado.apagamento', 'WARNING') as dito:
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {})
                    self.assertTrue(falhas, 'a falha aconteceu')
                    self.assertTrue(any('não desfeita' in linha and self.item['id'] in linha for linha in dito.output))
                    self.assertEqual([m['fase'] for m in self.manifestos()], ['renomeando'], 'a próxima partida tenta de novo')
                    self.assertNotIn(aviso, [Path(c.args[1]) for c in renomeios.call_args_list])
                    self.assertEqual(aviso.read_text(encoding='utf-8'), 'novo')
                    with self.assertLogs('vlado.apagamento', 'WARNING'):  # seen again: the original waits, the recreated one stays
                        # Published: {'desfeitos': 1, 'esperam': 1}, the manifest gone. Now it stays, in ``conflito``.
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'conflitos': 1, 'esperam': 1})
                self.assertEqual(aviso.read_text(encoding='utf-8'), 'novo')
                self.assertEqual([p.read_text(encoding='utf-8') for p in self.quarentena() if p.is_file()], ['antigo'])
                self.assertEqual(self.retrato(), self.antes)
                self.assertEqual([m['fase'] for m in self.manifestos()], [apagamento.CONFLITO])

    def test_a_raiz_que_nao_voltou_volta_na_partida_seguinte(self):
        self.cair_na_segunda()
        alvo, lstat = os.fspath(self.root.resolve() / 'casos/alpha'), os.lstat

        def negado(caminho, *a, **k):
            if os.fspath(caminho) == alvo:
                raise OSError(5, 'x')
            return lstat(caminho, *a, **k)
        with mock.patch.object(apagamento.os, 'lstat', negado), self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {})
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assert_inteiro_na_lixeira()

    def test_apagar_de_novo_o_item_que_tem_quarentena_e_recusado_e_ela_nao_e_tocada(self):
        # The orphan now stays: the same item deleted again would be renamed onto it (on Linux, a file is replaced).
        (self.root / 'casos/.aviso_sigilo').mkdir()
        (self.root / 'casos/.aviso_sigilo/alpha.json').write_text('{"novo": 1}', encoding='utf-8')
        confirmacao = self.token()
        formas = {'pasta cheia': lambda p: ((p / '0').mkdir(parents=True), (p / '0/original.txt').write_text('original', encoding='utf-8')),
                  'arquivo no lugar da primeira parte': lambda p: (p.mkdir(parents=True), (p / '0').write_text('original', encoding='utf-8')),
                  'pasta vazia dentro': lambda p: (p / 'x').mkdir(parents=True),
                  'arquivo no lugar da quarentena': lambda p: (p.parent.mkdir(parents=True, exist_ok=True), p.write_text('x', encoding='utf-8'))}
        for volume in apagamento.VOLUMES:
            for nome, semear in formas.items():
                with self.subTest(volume=volume, forma=nome):
                    quarentena = self.root / volume / apagamento.QUARENTENA / self.item['id']
                    semear(quarentena)
                    antes = self.retrato_do_disco()
                    with self.assertRaises(ValueError) as recusa:
                        apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')
                    self.assertEqual(str(recusa.exception), self.pendente_do_item())
                    with self.assertRaises(ValueError) as recusa:  # the B1 on top: it is not restored either
                        lixeira.restaurar(self.root, self.item['id'])
                    self.assertEqual(str(recusa.exception), self.pendente_do_item())
                    self.assertEqual(self.retrato_do_disco(), antes, 'nada movido, nem manifesto gravado')
                    self.assertTrue(quarentena.exists())
                    shutil.rmtree(quarentena) if quarentena.is_dir() else quarentena.unlink()
        self.assertEqual(apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')['estado'], 'apagado')

    def sem_rmdir(self, *alvos):
        """rmdir denied on these folders, and only on them."""
        rmdir, negadas = os.rmdir, {os.fspath(a) for a in alvos}

        def negado(caminho, *a, **k):
            if os.fspath(caminho) in negadas:
                raise PermissionError(13, 'Permission denied')
            return rmdir(caminho, *a, **k)
        return mock.patch.object(apagamento.os, 'rmdir', negado)

    def quarentenas_do_item(self):
        return [self.root.resolve() / volume / apagamento.QUARENTENA / self.item['id'] for volume in apagamento.VOLUMES]

    def apagar_sem_cair_em_nada(self):
        """Delete, checking at each rename that its destination is free."""
        renomear, destinos = os.rename, []

        def conferido(origem, destino):
            if na_quarentena(destino):
                destinos.append(os.path.lexists(destino))
            return renomear(origem, destino)
        with mock.patch('apagamento.os.rename', side_effect=conferido):
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertEqual(set(destinos), {False}, 'nenhuma parte caiu por cima de nada')
        self.assertEqual((self.retrato(), lixeira.ativos(self.root), self.manifestos()), ({}, [], []))
        self.assertEqual([p for p in self.quarentena() if p.is_file()], [])
        self.assertEqual([r['item_id'] for r in self.registros()], [self.item['id']])

    def test_a_quarentena_vazia_do_item_nao_recusa_nem_quando_o_rmdir_falha(self):
        for indices in ((0,), (1,), (2,), (0, 1, 2)):
            for rmdir_falha in (False, True):
                with self.subTest(volumes=indices, rmdir_falha=rmdir_falha):
                    self.setUp()
                    pastas = [self.quarentenas_do_item()[n] for n in indices]
                    for pasta in pastas:
                        pasta.mkdir(parents=True)
                    self.assertFalse(apagamento.pendente(self.root, self.item), 'a vazia não prende o item')
                    with self.sem_rmdir(*(pastas if rmdir_falha else ())):
                        self.apagar_sem_cair_em_nada()
                    self.assertEqual([p.exists() for p in pastas], [rmdir_falha] * len(pastas))

    def test_a_vazia_sai_com_rmdir_antes_de_apagar(self):
        pastas = self.quarentenas_do_item()
        for pasta in pastas:
            pasta.mkdir(parents=True)
        vistas, gravar = [], apagamento._gravar_manifesto

        def olhar(*a):
            vistas.append([p.exists() for p in pastas])
            return gravar(*a)
        with mock.patch.object(apagamento, '_gravar_manifesto', olhar):
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertEqual(vistas[0], [False] * 3)

    def test_depois_de_uma_renomeacao_que_falha_com_o_rmdir_negado_apagar_de_novo_passa(self):
        # R3 of the Coruja: "try again" was refused until the next start, over an empty folder.
        confirmacao = self.token()
        with self.sem_rmdir(*self.quarentenas_do_item()):
            with mock.patch('apagamento.ESPERA_S', 0), \
                    mock.patch('apagamento.os.rename', side_effect=PermissionError(13, 'arquivo em uso')), \
                    self.assertRaisesRegex(ValueError, 'tente de novo'):
                apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')
            self.assertTrue(any(p.is_dir() for p in self.quarentenas_do_item()), 'a vazia ficou')
            self.assertEqual((self.manifestos(), self.retrato()), ([], self.antes))
            self.assertFalse(apagamento.pendente(self.root, self.item))
            lixeira.alcance(self.root, self.item['id'])  # and the trash still answers for it
            self.apagar_sem_cair_em_nada()

    def test_a_vazia_que_o_rmdir_nao_tira_na_partida_nao_espera_ninguem(self):
        # Published: the start counted it in `esperam` and named it. It holds nothing: no orphan, and the item is free.
        vazias = self.quarentenas_do_item()
        for pasta in vazias:
            pasta.mkdir(parents=True)
        with self.sem_rmdir(*vazias):
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {})
            self.assertFalse(apagamento.pendente(self.root, self.item))
        self.assertTrue(all(p.is_dir() for p in vazias))
        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {})
        self.assertFalse(any(p.exists() for p in vazias), 'a partida seguinte tira')

    def test_a_cheia_num_volume_recusa_e_a_vazia_de_outro_nao_e_tocada(self):
        confirmacao = self.token()
        for cheia in range(3):
            with self.subTest(cheia=cheia):
                pastas = self.quarentenas_do_item()
                for pasta in pastas:
                    pasta.mkdir(parents=True)
                (pastas[cheia] / '0').write_text('original', encoding='utf-8')
                with self.assertRaises(ValueError) as recusa:
                    apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')
                self.assertEqual(str(recusa.exception), self.pendente_do_item())
                self.assertTrue(all(p.is_dir() for p in pastas))
                self.assertEqual((pastas[cheia] / '0').read_text(encoding='utf-8'), 'original')
                self.assertEqual((self.retrato(), self.manifestos(), self.registros()), (self.antes, [], []))
                for pasta in pastas:
                    shutil.rmtree(pasta)

    def test_a_quarentena_que_e_ligacao_recusa_mesmo_vazia(self):
        confirmacao, alvo = self.token(), self.root / 'oca'
        alvo.mkdir()
        for pasta in self.quarentenas_do_item():
            for destino in (alvo, self.root / 'nada'):
                with self.subTest(pasta=pasta.parts[-3], destino=destino.name):
                    pasta.parent.mkdir(parents=True, exist_ok=True)
                    with ligacao(pasta, destino), self.assertRaises(ValueError) as recusa:
                        apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')
                    self.assertEqual(str(recusa.exception), self.pendente_do_item())
                    self.assertEqual((self.retrato(), self.manifestos(), list(alvo.iterdir())), (self.antes, [], []))

    def test_a_quarentena_que_nao_se_lista_recusa(self):
        confirmacao, listdir = self.token(), os.listdir
        for pasta in self.quarentenas_do_item():
            for erro in (PermissionError(13, 'x'), OSError(5, 'x'), FileNotFoundError(2, 'x'), NotADirectoryError(20, 'x')):
                with self.subTest(pasta=pasta.parts[-3], erro=erro):
                    pasta.mkdir(parents=True, exist_ok=True)

                    def negado(caminho='.', pasta=os.fspath(pasta), erro=erro):
                        if os.fspath(caminho) == pasta:
                            raise erro
                        return listdir(caminho)
                    with mock.patch.object(apagamento.os, 'listdir', negado), self.assertRaises(ValueError) as recusa:
                        apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')
                    self.assertEqual(str(recusa.exception), self.pendente_do_item())
                    self.assertTrue(pasta.is_dir())
                    self.assertEqual((self.retrato(), self.manifestos()), (self.antes, []))
                    pasta.rmdir()

    def test_apagar_e_recusado_quando_a_quarentena_do_item_nao_se_ve(self):
        """Recusado, e nada muda no disco. Até a N3 da Coruja na 6d0a0a9 a recusa dizia que um apagamento tinha ficado pela
        metade, sem haver nenhum: o que não se viu não é o que está lá, e a recusa agora diz o que houve, com referência.
        (A pasta de quarentena que existe sem manifesto e não se lista segue pendente: o teste de cima.)"""
        confirmacao, lstat = self.token(), os.lstat
        for volume in apagamento.VOLUMES:
            for erro in (PermissionError(13, 'x'), OSError(5, 'x'), NotADirectoryError(20, 'x')):
                with self.subTest(volume=volume, erro=erro):
                    alvo = os.fspath(self.root.resolve() / volume / apagamento.QUARENTENA / self.item['id'])

                    def negado(caminho, *a, alvo=alvo, erro=erro, **k):
                        if os.fspath(caminho) == alvo:
                            raise erro
                        return lstat(caminho, *a, **k)
                    antes = self.retrato_do_disco()
                    with mock.patch.object(apagamento.os, 'lstat', negado), self.assertLogs('vlado.apagamento', 'WARNING') as aviso, \
                            self.assertRaises(ValueError) as recusa:
                        apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')
                    self.assertTrue(str(recusa.exception).startswith(apagamento.NADA_APAGADO), str(recusa.exception))
                    self.assertNotIn('ficou pela metade', str(recusa.exception))
                    self.assertIs(recusa.exception.__cause__, erro)
                    self.assertIn(f'falha ao conferir o item ({type(erro).__name__}, ', aviso.output[0])
                    self.assertEqual(self.retrato_do_disco(), antes)

    def test_a_quarentena_de_outro_item_nao_recusa(self):
        (self.root / 'casos' / apagamento.QUARENTENA / ('d' * 32) / '0').mkdir(parents=True)
        self.assertEqual(apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')['estado'], 'apagado')
        self.assertTrue((self.root / 'casos' / apagamento.QUARENTENA / ('d' * 32) / '0').is_dir())

    def test_a_quarentena_vazia_sem_manifesto_sai_com_rmdir(self):
        vazia = self.root / 'casos' / apagamento.QUARENTENA / ('d' * 32)
        vazia.mkdir(parents=True)
        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {})
        self.assertFalse(vazia.exists())

    def test_o_que_espera_nao_segura_o_que_se_resolve(self):
        self.cair_na_segunda()
        for nome in ('0' * 32, 'f' * 32):  # before and after the good one, in the order they are read
            (self.root / apagamento.MANIFESTOS / f'{nome}.json').write_bytes(b'{')
        with mock.patch('apagamento.ESPERA_S', 0), self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v},
                             {'desfeitos': 1, 'por_ler': 2, 'esperam': 2})
        self.assertEqual(self.retrato(), self.antes)

    def test_a_orfa_nao_segura_o_que_se_resolve(self):
        self.cair_na_segunda()
        (self.root / 'conversas' / apagamento.QUARENTENA / ('e' * 32) / '0').mkdir(parents=True)
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v},
                             {'desfeitos': 1, 'orfas': 1, 'esperam': 1})


if __name__ == '__main__':
    unittest.main()
