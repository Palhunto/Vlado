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

    def test_manifesto_ilegivel_ou_de_fase_desconhecida_espera_e_nada_e_apagado(self):
        # Until P83 (b): an unreadable manifest concluded the deletion from the trash, and an unknown phase concluded too.
        manifesto = self.cair_na_segunda()
        bom, dados = manifesto.read_bytes(), ler_json(manifesto)
        formas = [b'{quebrado', b'', b'\0' * 80, b'[]', b'null', b'\xff\xfe', b'{}', b'{"fase": "removendo"}', b'{"item": {}, "fase": "removendo"}',
                  *(json.dumps({**dados, 'fase': fase}).encode() for fase in ('conflito', 'fase_nova', 'removendo ', 'REMOVENDO', '', None, 1))]
        for conteudo in formas:
            with self.subTest(conteudo=conteudo[-60:]):
                manifesto.write_bytes(conteudo)
                antes = self.retrato_do_disco()
                for _ in range(2):
                    with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'esperam': 1})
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
                    antes, ler = self.retrato_do_disco(), apagamento.ler_json

                    def falha(caminho, erro=erro, ler=ler, manifesto=manifesto):
                        if Path(caminho) == manifesto.resolve():
                            raise erro
                        return ler(caminho)
                    with mock.patch.object(apagamento, 'ler_json', falha), self.assertLogs('vlado.apagamento', 'WARNING'):
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'esperam': 1})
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
        arquivos = {p: p.read_bytes() for p in self.quarentena() if p.is_file()}
        self.assertGreaterEqual(len(arquivos), 70)
        with mock.patch('apagamento.os.unlink', side_effect=devagar), self.assertLogs('vlado.apagamento', 'WARNING'):
            resumo = apagamento.retomar(self.root, segundo_plano=True)
            self.assertEqual({k: v for k, v in resumo.items() if v}, resumo_esperado)
            inicio = time.monotonic()
            with _trava(self.root, espera=1.0):  # another taking of the lock gets it
                pass
            self.assertLess(time.monotonic() - inicio, 1.0)
            self.assertTrue(apagamento.aguardar(60))
        self.assertEqual(removidos, [])
        self.assertEqual({p: p.read_bytes() for p in self.quarentena() if p.is_file()}, arquivos)

    def test_remocao_de_um_ilegivel_fica_fora_da_trava(self):
        # The Coruja's proof of 22/11 (the files of an unreadable manifest were removed inside the lock): now none is removed.
        self.cair_na_segunda().write_text('{quebrado', encoding='utf-8')
        pasta = next(p for p in self.quarentena() if p.name == self.item['id'])
        for numero in range(70):
            (pasta / f'a_mais_{numero:02}.md').write_text('sintético', encoding='utf-8')
        self.com_a_remocao_lenta({'esperam': 1})
        self.assertEqual([i['id'] for i in lixeira.ativos(self.root)], [self.item['id']])
        self.assertTrue(self.no_catalogo())
        self.assertEqual(self.registros(), [])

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
        for _ in range(2):
            with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'esperam': 1})
            self.assertEqual(len([linha for linha in aviso.output if 'd' * 32 in linha]), 1)
            self.assertEqual((orfa / 'sobra.txt').read_text(encoding='utf-8'), 'sobra sintética')
        self.assertTrue(alheia.exists())  # not a name this module writes: left alone
        self.assertEqual(self.retrato(), self.antes)
        self.assertEqual((self.manifestos(), self.registros()), ([], []))  # nothing to record

    def test_o_manifesto_com_o_nome_de_outro_item_que_espera_e_dito_uma_vez(self):
        manifesto = self.cair_na_segunda()
        outro = manifesto.with_name('f' * 32 + '.json')
        manifesto.rename(outro)
        escrever_json(outro, {**ler_json(outro), 'fase': 'x'})
        antes = self.retrato_do_disco()
        with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'esperam': 1})
        self.assertEqual((len(aviso.output), self.retrato_do_disco()), (1, antes))

    def test_a_orfa_com_o_original_da_raiz_recriada_nao_e_apagada(self):
        # The undo does not overwrite the recreated root, the manifest goes, and the original stays in the quarantine.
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
        self.cair_na_segunda()
        original = {p.read_bytes() for p in self.quarentena() if p.is_file()}
        (self.root / 'casos/alpha').mkdir(parents=True, exist_ok=True)
        (self.root / 'casos/alpha/recriado.txt').write_text('recriado', encoding='utf-8')
        for esperado in ({'desfeitos': 1, 'esperam': 1}, {'esperam': 1}, {'esperam': 1}):  # it is said already at the first start
            with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, esperado)
            self.assertEqual(len([linha for linha in aviso.output if self.item['id'] in linha]), 1)
            self.assertEqual({p.read_bytes() for p in self.quarentena() if p.is_file()}, original)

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
                        self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'desfeitos': 1, 'esperam': 1})
                self.assertEqual(aviso.read_text(encoding='utf-8'), 'novo')
                self.assertEqual([p.read_text(encoding='utf-8') for p in self.quarentena() if p.is_file()], ['antigo'])
                self.assertEqual(self.retrato(), self.antes)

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
                    self.assertEqual(str(recusa.exception), apagamento.PENDENTE)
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
            self.apagar_sem_cair_em_nada()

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
                self.assertEqual(str(recusa.exception), apagamento.PENDENTE)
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
                    self.assertEqual(str(recusa.exception), apagamento.PENDENTE)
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
                    self.assertEqual(str(recusa.exception), apagamento.PENDENTE)
                    self.assertTrue(pasta.is_dir())
                    self.assertEqual((self.retrato(), self.manifestos()), (self.antes, []))
                    pasta.rmdir()

    def test_apagar_e_recusado_quando_a_quarentena_do_item_nao_se_ve(self):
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
                    with mock.patch.object(apagamento.os, 'lstat', negado), self.assertRaises(ValueError) as recusa:
                        apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')
                    self.assertEqual(str(recusa.exception), apagamento.PENDENTE)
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

    def test_remocao_de_quarentena_sem_manifesto_fica_fora_da_trava(self):
        # The Coruja's second proof of 22/11 (a leftover with no manifest was removed inside the lock): now it is not removed.
        sobra = self.root / 'conversas' / apagamento.QUARENTENA / ('e' * 32) / '0'
        sobra.mkdir(parents=True)
        for numero in range(70):
            (sobra / f'sobra_{numero:02}.txt').write_text('sobra sintética', encoding='utf-8')
        self.com_a_remocao_lenta({'esperam': 1})
        self.assertEqual((self.manifestos(), self.registros()), ([], []))
        self.assertEqual(self.retrato(), self.antes)  # the item in the trash untouched

    def test_o_que_espera_nao_segura_o_que_se_resolve(self):
        self.cair_na_segunda()
        for nome in ('0' * 32, 'f' * 32):  # before and after the good one, in the order they are read
            (self.root / apagamento.MANIFESTOS / f'{nome}.json').write_bytes(b'{')
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'desfeitos': 1, 'esperam': 2})
        self.assertEqual(self.retrato(), self.antes)

    def test_a_orfa_nao_segura_o_que_se_resolve(self):
        self.cair_na_segunda()
        (self.root / 'conversas' / apagamento.QUARENTENA / ('e' * 32) / '0').mkdir(parents=True)
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'desfeitos': 1, 'esperam': 1})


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
        self.assertEqual(str(recusa.exception), apagamento.PENDENTE)
        with self.assertRaises(ValueError) as recusa:
            apagamento.apagar(self.root, self.item['id'], self.token(), quem='admin')
        self.assertEqual(str(recusa.exception), apagamento.PENDENTE)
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
        self.assertEqual(str(recusa.exception), apagamento.PENDENTE)
        with self.assertRaises(ValueError) as recusa:
            lixeira.restaurar(self.root, conversa['id'])
        self.assertEqual(str(recusa.exception), apagamento.PENDENTE)
        apagamento.retomar(self.root)
        self.assertEqual(self.pendentes(), {self.item['id']: False, conversa['id']: False, outra['id']: False})
        self.assertEqual(self.retrato(), self.antes)

    def test_pela_mesa_o_sinal_e_as_recusas_com_codigo(self):
        self.subir_mesa()
        self.pela_metade()
        status, lista = self.post('gerenciar-listar', {})
        self.assertEqual((status, [(i['id'], i['apagamento_pendente']) for i in lista['lixeira']]),
                         (200, [(self.item['id'], True)]))
        status, alcance = self.post('lixeira-alcance', {'item': self.item['id']})
        self.assertEqual((status, alcance['apagamento_pendente']), (200, True))
        esperado = (400, apagamento.PENDENTE, 'apagamento_pendente')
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


if __name__ == '__main__':
    unittest.main()
