"""Classes de durabilidade (Working/viga-duravel.md, aprovada pelo Maestro em 03/12): o que grava com fsync, o que não grava, o
ponto de fecho e a leitura de um arquivo corrente que uma queda de energia deixou só com bytes zero."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import comum  # noqa: E402
from codex_apuracao import Conversas  # noqa: E402
from fluxo_codex import Fluxo  # noqa: E402


class Contagem:
    """Counts each fsync of a file, by name (the folder's fsync is POSIX only)."""

    def __init__(self):
        self.nomes = []
        self.real = comum._fsync_arquivo

    def __enter__(self):
        def fsync(descritor):
            self.nomes.append(os.path.basename(_nome(descritor)))
            self.real(descritor)
        self.patch = mock.patch.object(comum, '_fsync_arquivo', fsync)
        self.patch.start()
        return self

    def __exit__(self, *exc):
        self.patch.stop()


def _nome(descritor):
    if os.name == 'nt':
        import ctypes
        import msvcrt
        buf = ctypes.create_unicode_buffer(1024)
        ctypes.windll.kernel32.GetFinalPathNameByHandleW(msvcrt.get_osfhandle(descritor), buf, 1024, 0)
        return buf.value
    return os.readlink(f'/proc/self/fd/{descritor}') if os.path.isdir('/proc/self/fd') else '?'


def zerar(caminho):
    """What the 03/12 power loss left: the right size, only zero bytes."""
    tamanho = Path(caminho).stat().st_size
    Path(caminho).write_bytes(b'\x00' * tamanho)


class ClassesTest(unittest.TestCase):
    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory()
        self.pasta = Path(self._pasta.name)
        self.addCleanup(self._pasta.cleanup)

    def test_so_o_duravel_vai_ao_disco_na_hora(self):
        with Contagem() as c:
            comum.gravar_atomico(self.pasta / 'gasto.json', b'{}')
            comum.gravar_atomico(self.pasta / 'conversa.json', b'{}', classe=comum.CORRENTE)
            comum.gravar_atomico(self.pasta / 'ferramenta.json', b'{}', classe=comum.NOVO)
            comum.escrever_json(self.pasta / 'consulta.json', {}, exclusivo=True, classe=comum.NOVO)
            comum.escrever_json(self.pasta / 'recibo.json', {}, exclusivo=True)
        self.assertEqual(len(c.nomes), 2)
        self.assertEqual(json.loads((self.pasta / 'conversa.json').read_text()), {})  # written all the same

    def test_o_fecho_leva_ao_disco_os_novos_da_pasta_uma_vez_e_so_os_dela(self):
        rodada, outra = self.pasta / 'R001', self.pasta / 'R002'
        (rodada / 'saidas').mkdir(parents=True)
        outra.mkdir()
        comum.gravar_atomico(rodada / 'saidas' / 'a.json', b'1', classe=comum.NOVO)
        comum.escrever_json(rodada / 'saidas' / 'b.json', {}, exclusivo=True, classe=comum.NOVO)
        comum.gravar_atomico(rodada / 'saidas' / 'c.json', b'1', classe=comum.NOVO)
        (rodada / 'saidas' / 'c.json').unlink()  # moved or removed before the closing point: skipped
        comum.gravar_atomico(outra / 'd.json', b'1', classe=comum.NOVO)
        comum.gravar_atomico(self.pasta / 'R0010.json', b'1', classe=comum.NOVO)  # a name that starts like the folder
        with Contagem() as c:
            self.assertEqual(comum.fechar(rodada), 3)
            self.assertEqual(comum.fechar(rodada), 0)
        self.assertEqual(sorted(c.nomes), ['a.json', 'b.json'])
        with Contagem() as c:
            comum.fechar(self.pasta)
        self.assertEqual(sorted(c.nomes), ['R0010.json', 'd.json'])

    def test_falha_do_disco_no_fecho_devolve_os_que_faltam(self):
        for nome in ('a.json', 'b.json'):
            comum.gravar_atomico(self.pasta / nome, b'1', classe=comum.NOVO)
        with mock.patch.object(comum, '_fsync_arquivo', side_effect=OSError(5, 'EIO')):
            with self.assertRaises(OSError):
                comum.fechar(self.pasta)
        with Contagem() as c:
            self.assertEqual(comum.fechar(self.pasta), 2)
        self.assertEqual(sorted(c.nomes), ['a.json', 'b.json'])


class LeituraCorrenteTest(unittest.TestCase):
    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory()
        self.arquivo = Path(self._pasta.name) / 'conversa.json'
        self.addCleanup(self._pasta.cleanup)

    def test_zerado_le_o_ultimo_fecho(self):
        comum.gravar_atomico(self.arquivo, b'{"v": 1}', classe=comum.CORRENTE)
        comum.gravar_fecho(self.arquivo, b'{"v": 1}')
        self.assertEqual(comum.copia_de_fecho(self.arquivo).name, 'conversa.fecho.json')
        comum.gravar_atomico(self.arquivo, b'{"v": 2}', classe=comum.CORRENTE)
        self.assertEqual(comum.ler_corrente(self.arquivo), ({'v': 2}, 'atual'))
        zerar(self.arquivo)
        with self.assertLogs('vlado.gravacao', 'WARNING'):
            self.assertEqual(comum.ler_corrente(self.arquivo), ({'v': 1}, 'fecho'))
        for ruim in (b'', b'{"v": 3', b'[1]', b'\x00\x00\n'):
            with self.subTest(ruim=ruim), self.assertLogs('vlado.gravacao', 'WARNING'):
                self.arquivo.write_bytes(ruim)
                self.assertEqual(comum.ler_corrente(self.arquivo)[1], 'fecho')

    def test_sem_fecho_legivel_e_danificado_e_sem_arquivo_e_o_de_sempre(self):
        self.arquivo.write_bytes(b'\x00' * 40)
        with self.assertRaises(comum.Danificado):
            comum.ler_corrente(self.arquivo)
        comum.copia_de_fecho(self.arquivo).write_bytes(b'\x00' * 40)
        with self.assertRaises(comum.Danificado):
            comum.ler_corrente(self.arquivo)
        self.arquivo.unlink()
        with self.assertRaises(FileNotFoundError):  # the copy never brings back a file that is not there
            comum.ler_corrente(self.arquivo)

    def test_valido_decide_o_que_e_danificado(self):
        comum.gravar_fecho(self.arquivo, b'{"id": "a"}')
        self.arquivo.write_bytes(b'{"id": "b"}')
        self.assertEqual(comum.ler_corrente(self.arquivo, lambda d: d.get('id') == 'a')[0], {'id': 'a'})


class FluxoTest(unittest.TestCase):
    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self._pasta.cleanup)
        self.run = Path(self._pasta.name) / 'R001'
        (self.run / 'saidas').mkdir(parents=True)
        self.meta = {'caso': 'caso_a', 'rodada': 'R001'}

    def fluxo(self):
        return Fluxo(Path(self._pasta.name), self.run, self.meta, {}, instrucoes={})

    def test_a_etapa_aceita_fecha_os_novos_antes_da_copia_que_a_aceita(self):
        fluxo = self.fluxo()
        fluxo.begin('inventario', 1)
        artefato = fluxo.artifact('inventario', 'texto da etapa')
        comum.escrever_json(self.run / 'saidas' / 'codex_ferramenta_0001.json', {}, exclusivo=True, classe=comum.NOVO)
        ordem = []
        real_fechar, real_fecho = comum.fechar, comum.gravar_fecho
        with mock.patch.object(comum, 'fechar', lambda p: ordem.append(('fechar', real_fechar(p)))), \
                mock.patch.object(comum, 'gravar_fecho', lambda p, c: (ordem.append(('copia', p.name)), real_fecho(p, c))):
            fluxo.accepted['inventario'] = artefato
            fluxo.checkpoint(fecho=True)
        self.assertEqual(ordem, [('fechar', 2), ('copia', 'codex_fluxo_estado.json')])
        self.assertEqual((self.run / 'saidas/codex_fluxo_estado.fecho.json').read_bytes(), fluxo.state_path.read_bytes())
        fluxo.begin('plano', 1)  # CORRENTE: the copy keeps the closing point
        self.assertNotEqual((self.run / 'saidas/codex_fluxo_estado.fecho.json').read_bytes(), fluxo.state_path.read_bytes())

    def test_estado_zerado_volta_ao_ultimo_fecho_e_sem_fecho_recomeca(self):
        fluxo = self.fluxo()
        fluxo.begin('inventario', 1)
        fluxo.accepted['inventario'] = fluxo.artifact('inventario', 'texto da etapa')
        fluxo.checkpoint(fecho=True)
        fluxo.begin('plano', 1)
        zerar(fluxo.state_path)
        with self.assertLogs('vlado.gravacao', 'WARNING'):
            novo = self.fluxo()
            self.assertTrue(novo.restaurar())
        self.assertEqual(list(novo.accepted), ['inventario'])
        zerar(fluxo.state_path)
        comum.copia_de_fecho(fluxo.state_path).unlink()
        with self.assertLogs('vlado.gravacao', 'WARNING'):
            novo = self.fluxo()
            self.assertTrue(novo.restaurar())
        self.assertEqual(novo.accepted, {})


class ConversaFechoTest(unittest.TestCase):
    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self._pasta.cleanup)
        self.root = Path(self._pasta.name)
        self.manager = Conversas(self.root)
        self.id = 'a' * 32
        pasta = self.root / 'conversas' / self.id
        pasta.mkdir(parents=True)
        self.run = self.root / 'execucoes' / 'caso_a' / 'R001'
        (self.run / 'saidas').mkdir(parents=True)
        self.manager.contexts[self.id] = {'meta': {'id': self.id, 'caso': 'caso_a', 'estado': 'executando'},
                                          'events': [], 'busy': True, 'run': self.run}
        (pasta / 'api_historico.json').write_bytes(b'{"versao": 1}')
        (self.run / 'saidas' / 'codex_fluxo_estado.json').write_bytes(b'{"esquema": 1}')

    def test_salvar_nao_faz_fsync_e_o_fecho_copia_conversa_estado_e_historico(self):
        comum.escrever_json(self.run / 'saidas' / 'codex_ferramenta_0001.json', {}, exclusivo=True, classe=comum.NOVO)
        with Contagem() as c:
            self.manager._save(self.id)
        self.assertEqual(c.nomes, [])
        with Contagem() as c:
            self.manager._fechar(self.id)
        self.assertEqual(c.nomes[0], 'codex_ferramenta_0001.json')  # the round's new files first
        self.assertEqual(len(c.nomes), 4)
        pasta = self.root / 'conversas' / self.id
        self.assertEqual(json.loads((pasta / 'conversa.fecho.json').read_text())['estado'], 'executando')
        self.assertEqual((pasta / 'api_historico.fecho.json').read_bytes(), b'{"versao": 1}')
        self.assertTrue((self.run / 'saidas' / 'codex_fluxo_estado.fecho.json').is_file())

    def test_com_a_trava_do_gerenciador_presa_o_fecho_roda_fora_dela(self):
        feito = threading.Event()
        real = comum.gravar_fecho

        def gravar(p, c):
            self.assertFalse(self.manager.lock._is_owned())
            real(p, c)
            if p.name == 'api_historico.json':  # the last copy: the thread is done
                feito.set()
        with mock.patch.object(comum, 'gravar_fecho', gravar):
            with self.manager.lock:
                self.manager._fechar(self.id)
                self.assertFalse(feito.wait(0.2))  # waits for the lock instead of fsync-ing with it held
            self.assertTrue(feito.wait(10))


    def test_o_registro_da_chamada_e_gravado_fora_da_trava_com_o_numero_reservado_nela(self):
        """(b) of viga-duravel: the call's record is spend (DURAVEL, with fsync) and its fsync no longer holds every
        conversation; two calls at the same time never take the same number."""
        import codex_apuracao
        dentro_da_trava = []
        real = codex_apuracao.escrever_json

        def escrever(caminho, *a, **k):
            dentro_da_trava.append((Path(caminho).name, self.manager.lock._is_owned()))
            return real(caminho, *a, **k)
        with mock.patch.object(codex_apuracao, 'escrever_json', escrever),                 mock.patch.object(self.manager, '_aplicar_limites'), Contagem() as c:
            chamadas = [threading.Thread(target=self.manager._uso, args=(self.id, {'uso': {'entrada': 10, 'saida': 2},
                                                                                     'recusaSemCusto': 'teste'}))
                        for _ in range(4)]
            for t in chamadas:
                t.start()
            for t in chamadas:
                t.join()
        self.assertEqual(sorted(dentro_da_trava), [(f'api_uso_{n:04}.json', False) for n in range(1, 5)])
        self.assertEqual(sorted(n for n in c.nomes if n.startswith('api_uso')), [f'api_uso_{n:04}.json' for n in range(1, 5)])
        self.assertEqual(self.manager.contexts[self.id]['meta']['uso_tokens'], {'entrada': 40, 'saida': 8})


class ConversaDanificadaTest(unittest.TestCase):
    """(c) of viga-duravel: a conversa.json a power loss left with zeros never takes the case's list with it."""

    def setUp(self):
        import codex_apuracao
        self._pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self._pasta.cleanup)
        self.root = Path(self._pasta.name)
        self.manager = Conversas(self.root)
        self.ids = ['a' * 32, 'b' * 32]
        for identificador in self.ids:
            pasta = self.root / 'conversas' / identificador
            pasta.mkdir(parents=True)
            meta = {'id': identificador, 'caso': 'caso_a', 'titulo': 'Pergunta sintética', 'estado': 'executando',
                    'rodadas': [], 'dono': 'conta_x', 'criada_em_utc': '2026-12-03T00:00:00+00:00'}
            comum.gravar_atomico(pasta / 'conversa.json', json.dumps(meta).encode(), classe=comum.CORRENTE)
            codex_apuracao.indexar_conversa(self.root, 'caso_a', identificador)
        self.ruim = self.root / 'conversas' / self.ids[1] / 'conversa.json'

    def listar(self, dono=None, caso='caso_a'):
        return {c['id']: c['estado'] for c in self.manager.listar(caso, dono)['conversas']}

    def test_zerada_sem_fecho_aparece_danificada_para_a_equipe_e_some_para_o_convidado(self):
        zerar(self.ruim)
        with self.assertLogs('vlado.conversas', 'WARNING'):
            self.assertEqual(self.listar(), {self.ids[0]: 'interrompido', self.ids[1]: 'danificada'})
        with self.assertLogs('vlado.conversas', 'WARNING'):
            self.assertEqual(self.listar('conta_x'), {self.ids[0]: 'interrompido'})
        with self.assertLogs('vlado.conversas', 'WARNING'):
            self.assertEqual(self.listar(caso='caso_b'), {})  # not in the index of another case
        with self.assertRaisesRegex(ValueError, 'queda de energia'):
            self.manager._get(self.ids[1])

    def test_zerada_com_fecho_volta_do_fecho_e_e_regravada_inteira(self):
        comum.gravar_fecho(self.ruim, self.ruim.read_bytes())
        zerar(self.ruim)
        with self.assertLogs('vlado.gravacao', 'WARNING'):
            self.assertEqual(self.listar()[self.ids[1]], 'interrompido')
        self.assertEqual(json.loads(self.ruim.read_text())['id'], self.ids[1])
        self.assertEqual(list(self.ruim.parent.glob('conversa.ilegivel-*')), [])  # zeros carry nothing to keep
        self.ruim.write_bytes(b'{"id": "corta')
        with self.assertLogs('vlado.gravacao', 'WARNING'):
            ctx = self.manager._get(self.ids[1])
        self.assertEqual(ctx['meta']['estado'], 'interrompido')
        self.assertTrue(any('queda de energia' in json.dumps(e['dados'], ensure_ascii=False) for e in ctx['events']))
        guardado, = self.ruim.parent.glob('conversa.ilegivel-*')
        self.assertEqual(guardado.read_bytes(), b'{"id": "corta')

    def test_cauda_zerada_de_eventos_e_descartada_e_o_meio_ruim_nao(self):
        import codex_apuracao
        arquivo = self.root / 'eventos.jsonl'
        bons = [{'seq': 1, 'tipo': 'pergunta'}, {'seq': 2, 'tipo': 'estado'}]
        corpo = b''.join(json.dumps(e).encode() + b'\n' for e in bons)
        arquivo.write_bytes(corpo + b'\x00' * 300)
        with self.assertLogs('vlado.conversas', 'WARNING'):
            self.assertEqual(codex_apuracao.ler_eventos(arquivo), bons)
        self.assertEqual(arquivo.read_bytes(), corpo)
        self.assertEqual(list(self.root.glob('eventos.ilegivel-*')), [])
        arquivo.write_bytes(corpo + b'{"seq": 3, "ti')
        with self.assertLogs('vlado.conversas', 'WARNING'):
            self.assertEqual(codex_apuracao.ler_eventos(arquivo), bons)
        self.assertEqual(next(self.root.glob('eventos.ilegivel-*')).read_bytes(), b'{"seq": 3, "ti')
        arquivo.write_bytes(b'{"seq": 1\n' + corpo)
        with self.assertRaisesRegex(ValueError, 'linha 1'):
            codex_apuracao.ler_eventos(arquivo)

    def test_saida_zerada_vai_para_danificados_sem_ser_apagada(self):
        saida = self.root / 'saidas' / 'codex_ferramenta_0003.json'
        saida.parent.mkdir()
        saida.write_bytes(b'\x00' * 64)
        with self.assertLogs('vlado.gravacao', 'WARNING'):
            destino = comum.afastar_danificado(saida)
        self.assertFalse(saida.exists())
        self.assertEqual(destino.parent, self.root / 'saidas' / 'danificados')
        self.assertEqual(destino.read_bytes(), b'\x00' * 64)


if __name__ == '__main__':
    unittest.main()
