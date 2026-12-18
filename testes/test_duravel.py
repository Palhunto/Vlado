"""Classes de durabilidade (Working/viga-duravel.md, aprovada pelo Maestro em 03/12): o que grava com fsync, o que não grava, o
ponto de fecho e a leitura de um arquivo corrente que uma queda de energia deixou só com bytes zero."""
import contextlib
import json
import os
import time
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import comum  # noqa: E402
from agente_fluxo_fixture import aguardar_threads  # noqa: E402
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

    def test_artefato_zerado_pela_queda_e_regravado_pela_mesma_entrega(self):
        """N3 (Coruja on 896375d, artefato_zerado.py): the stage's artifact zeroed by a power loss before its closing point.
        The stage is redone, and the same text, delivered again, puts the file back (it was refused as 'divergente'). An
        artifact that differs without being damaged is still refused."""
        fluxo = self.fluxo()
        fluxo.begin('inventario', 1)
        artefato = fluxo.artifact('inventario', 'texto da etapa')
        caminho = self.run / artefato['arquivo']
        zerar(caminho)  # the power loss
        novo = self.fluxo()
        novo.restaurar()
        self.assertNotIn('inventario', novo.accepted)
        novo.begin('inventario', 1)
        self.assertEqual(novo.artifact('inventario', 'texto da etapa'), artefato)
        self.assertEqual(caminho.read_bytes(), 'texto da etapa'.encode('utf-8'))
        self.assertEqual(comum.sha256(caminho), artefato['sha256'])
        caminho.write_bytes(b'outro texto, inteiro')
        with self.assertRaisesRegex(ValueError, 'divergente'):
            novo.artifact('inventario', 'texto da etapa')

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


class CopiaOcupadaTest(unittest.TestCase):
    def test_copia_de_fecho_ocupada_nao_vira_danificado(self):
        """The copy being replaced (Windows) when the file itself is damaged: PermissionError, never Danificado, which
        would make Fluxo.restaurar start the round over from nothing."""
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / 'estado_fluxo.json'
            comum.gravar_fecho(arquivo, b'{"etapa": 3}')
            arquivo.write_bytes(b'\x00' * 16)
            ler = comum._ler_bytes

            def ocupada(caminho):
                if Path(caminho) == comum.copia_de_fecho(arquivo):
                    raise PermissionError(13, 'em troca', str(caminho))
                return ler(caminho)
            with mock.patch.object(comum, '_ler_bytes', ocupada), self.assertRaises(PermissionError) as erro:
                comum.ler_corrente(arquivo)
            self.assertNotIsInstance(erro.exception, comum.Danificado)
            self.assertEqual(comum.ler_corrente(arquivo)[0], {'etapa': 3})  # free again: read from the copy


class GastoDepoisDaQuedaTest(unittest.TestCase):
    """R1 of the Coruja on 896375d (her scene, gasto_depois_da_queda.py): five calls of R$ 0,25, the closing point after the
    2nd, the power loss. The conversation comes back from its copy without the last three; their durable records
    (api_uso) bring them back, so the screen, the continuity and the token ceiling read R$ 1,25, not R$ 0,50."""
    PRECO = {'micro_brl': 250_000, 'brl': '0.25', 'faixa': 'normal', 'cambio_brl_por_usd': '5.00'}
    CHAMADA = {'uso': {'entrada': 1000, 'saida': 200}, 'modelo': 'modelo-sintetico', 'turnId': 'turno-sintetico'}

    def setUp(self):
        import codex_apuracao
        self.ca = codex_apuracao
        cena = ConversaFechoTest('test_salvar_nao_faz_fsync_e_o_fecho_copia_conversa_estado_e_historico')
        cena.setUp()
        self.addCleanup(cena.doCleanups)
        self.root, self.id, self.run, self.manager = cena.root, cena.id, cena.run, cena.manager
        meta = self.manager.contexts[self.id]['meta']
        # as a round frozen by this version leaves it (Conversas._preparar_rodada): no record of R001 in the totals yet
        meta.update(rodada='R001', rodadas=['R001'], titulo='Pergunta sintética', etapa='inventario',
                    usos_contados={'R001': 0})
        self.precos = mock.patch.object(codex_apuracao.custo, 'custo_da_chamada', lambda *a, **k: dict(self.PRECO))
        self.precos.start()
        self.addCleanup(self.precos.stop)

    def chamar(self, gerenciador, vezes):
        with mock.patch.object(gerenciador, '_aplicar_limites') as limites:
            for _ in range(vezes):
                gerenciador._uso(self.id, dict(self.CHAMADA))
        return limites

    def abrir_de_novo(self):
        outro = self.ca.Conversas(self.root)
        return outro, outro._get(self.id)

    def test_a_queda_depois_do_fecho_nao_perde_o_gasto_das_chamadas_seguintes(self):
        import continuidade
        import custo
        self.chamar(self.manager, 2)
        self.manager._fechar(self.id)  # the stage accepted: the closing point
        self.manager.contexts[self.id]['meta']['etapa'] = 'plano'
        self.chamar(self.manager, 3)
        conversa = self.root / 'conversas' / self.id / 'conversa.json'
        self.assertEqual(json.loads(conversa.read_text(encoding='utf-8'))['custo_micro_brl'], 1_250_000)
        zerar(conversa)  # the power loss
        outro, ctx = self.abrir_de_novo()
        meta = ctx['meta']
        self.assertEqual(meta['custo_micro_brl'], 1_250_000, 'R$ 1,25 e não R$ 0,50')
        self.assertEqual(meta['custo_por_rodada']['R001']['micro'], 1_250_000)
        self.assertEqual(meta['uso_tokens'], {'entrada': 5000, 'saida': 1000})
        self.assertEqual(meta['usos_contados'], {'R001': 5})
        self.assertEqual(custo.custo_da_rodada(self.run)[0], 1_250_000)  # what the continuity reads: one value
        meta['estado'] = 'concluido'
        self.assertEqual(self.ca.custos_publicos(meta)['R001']['custo_brl'], custo.valor_publico(1_250_000)['custo_brl'])
        self.assertIn('voltou do último ponto salvo', json.dumps([e['dados'] for e in ctx['events']], ensure_ascii=False))
        # the rewritten file has the right totals: a third instance sums nothing again
        _, de_novo = self.abrir_de_novo()
        self.assertEqual((de_novo['meta']['custo_micro_brl'], de_novo['meta']['uso_tokens']), (1_250_000, {'entrada': 5000, 'saida': 1000}))
        # the per-question token ceiling starts from the right total: the next call sees 6000 in, not 3000
        ctx['run'] = self.run
        ctx['uso_numero'] = outro._ultimo_numero(self.run / 'saidas', 'api_uso_N.json')
        limites = self.chamar(outro, 1)
        self.assertEqual(limites.call_args.args[2], {'entrada': 6000, 'saida': 1200})
        self.assertEqual(ctx['meta']['usos_contados'], {'R001': 6})

    def test_arquivo_sem_queda_mas_antigo_tambem_soma_e_conversa_antiga_fica_como_estava(self):
        """The rename the power loss undid (N5: the previous file, whole) is not 'recuperada', and loses calls too. A
        conversation from before this version (no ``usos_contados``) is left as it was: nothing counted twice."""
        self.chamar(self.manager, 2)
        conversa = self.root / 'conversas' / self.id / 'conversa.json'
        antigo = conversa.read_bytes()
        self.chamar(self.manager, 1)
        conversa.write_bytes(antigo)  # the previous file, whole
        _, ctx = self.abrir_de_novo()
        self.assertEqual(ctx['meta']['custo_micro_brl'], 750_000)
        self.assertNotIn('voltou do último ponto salvo', json.dumps([e['dados'] for e in ctx['events']], ensure_ascii=False))
        self.assertEqual(json.loads(conversa.read_text(encoding='utf-8'))['custo_micro_brl'], 750_000, 'gravado de volta')
        legado = json.loads(conversa.read_text(encoding='utf-8'))
        legado.pop('usos_contados')
        legado['custo_micro_brl'] = 1  # whatever an older version left
        conversa.write_text(json.dumps(legado), encoding='utf-8')
        _, ctx = self.abrir_de_novo()
        self.assertEqual(ctx['meta']['custo_micro_brl'], 1)

    def test_conversa_que_nao_grava_nao_perde_o_registro_nem_o_registro_do_mes(self):
        """N6 (Coruja on 896375d): the conversation's save fails inside _uso (disk full, a lock on Windows). The call was
        billed: its durable record is written and the month's ledger receives it all the same; the totals stay in
        memory and reach the file with the next save."""
        conversa = self.root / 'conversas' / self.id / 'conversa.json'
        self.manager._save(self.id)
        with mock.patch.object(self.manager, '_save', side_effect=OSError(28, 'Sem espaço no disco')):
            limites = self.chamar(self.manager, 1)
        self.assertTrue((self.run / 'saidas' / 'api_uso_0001.json').is_file())
        self.assertEqual(limites.call_count, 1)
        self.assertEqual(limites.call_args.args[3]['micro_brl'], 250_000)  # the spend goes to the month's ledger
        avisos = [e['dados'] for e in self.manager.contexts[self.id]['events'] if e['tipo'] == 'aviso']
        self.assertTrue(any('segue registrado' in json.dumps(a, ensure_ascii=False) for a in avisos), avisos)
        self.assertNotIn('custo_micro_brl', json.loads(conversa.read_text(encoding='utf-8')))
        self.chamar(self.manager, 1)  # the next save carries both calls
        self.assertEqual(json.loads(conversa.read_text(encoding='utf-8'))['custo_micro_brl'], 500_000)

    def test_eventos_que_falham_nao_impedem_o_registro_do_mes_nem_os_limites(self):
        """R2 (Coruja on c1b0523, her probe: 0 times with a full disk): the events of the call fail; the month's ledger and
        the limits receive it all the same, and the call goes on."""
        real_evento = self.manager._event

        def evento(identifier, kind, data):
            if kind in ('uso', 'aviso'):
                raise OSError(28, 'Sem espaço no disco')
            return real_evento(identifier, kind, data)

        with mock.patch.object(self.manager, '_event', evento), self.assertLogs('vlado.conversas', 'WARNING'):
            limites = self.chamar(self.manager, 2)
        self.assertEqual([c.args[3]['micro_brl'] for c in limites.call_args_list], [250_000, 250_000])
        self.assertTrue((self.run / 'saidas' / 'api_uso_0002.json').is_file())

    def frear(self, teto, tokens, evento_falha, *, disco_cheio=False):
        """The real _aplicar_limites with a token ceiling per question (the Coruja's probe on b73342c,
        sonda-b73342c/freio_sem_evento.py): (interruptions asked, call that stopped, the month's micro-reais, the records)."""
        custo, limites = self.ca.custo, self.ca.limites
        interrupcoes, no_mes, parou_na = [], [], []
        real_evento, real_somar, real_escrever = self.manager._event, custo._somar, self.ca.escrever_json

        def evento(identifier, kind, data):
            if evento_falha(kind):
                raise OSError(28, 'Sem espaço no disco')
            return real_evento(identifier, kind, data)

        def somar(root, chaves, quando, micro, *a, **k):
            if disco_cheio:
                raise OSError(28, 'Sem espaço no disco')
            resultado = real_somar(root, chaves, quando, micro, *a, **k)
            no_mes.append(micro)
            return resultado

        def escrever(caminho, *a, **k):
            if disco_cheio and Path(caminho).name.startswith('api_uso_'):
                raise OSError(28, 'Sem espaço no disco')
            return real_escrever(caminho, *a, **k)

        with contextlib.ExitStack() as pilha:
            pilha.enter_context(mock.patch.object(self.manager, '_interrupt', interrupcoes.append))
            pilha.enter_context(mock.patch.object(limites, 'ler', lambda root: {'tokens_por_consulta': teto,
                                                                                'tokens_por_dia': None}))
            pilha.enter_context(mock.patch.object(custo, '_somar', somar))
            pilha.enter_context(mock.patch.object(self.manager, '_event', evento))
            pilha.enter_context(mock.patch.object(self.ca, 'escrever_json', escrever))
            if disco_cheio:
                pilha.enter_context(mock.patch.object(limites, 'somar_dia', side_effect=OSError(28, 'Sem espaço')))
            for n, gastos in enumerate(tokens, 1):
                self.manager._uso(self.id, {**self.CHAMADA, 'uso': {'entrada': gastos - 200, 'saida': 200}})
                prazo = time.monotonic() + 5  # the interruption goes out in a thread
                while self.manager.contexts[self.id].get('cancel') and not interrupcoes and time.monotonic() < prazo:
                    time.sleep(0.01)
                if interrupcoes and not parou_na:
                    parou_na.append(n)
        custo._PENDENTES.clear()
        registros = sorted(p.name for p in (self.run / 'saidas').glob('api_uso_*.json'))
        return interrupcoes, (parou_na or [None])[0], sum(no_mes), registros

    def test_o_freio_do_limite_nao_depende_de_evento_gravar(self):
        """R1 (Coruja on b73342c): the cut's event came before the cancel and the interruption, unprotected, and so did the
        warning of unreadable limits. With the events failing the turn went on (3 calls of R$ 0,25, no record, R$ 0,00 in
        the conversation); with the cut's event failing once, it went past the ceiling. Now the brake comes first."""
        meta = self.manager.contexts[self.id]['meta']
        with self.assertLogs('vlado.conversas', 'WARNING'):  # not even the warning of a failed event is written
            interrupcoes, parou_na, mes, registros = self.frear(1000, (1200, 1200, 1200), lambda kind: True)
        self.assertEqual((parou_na, len(interrupcoes)), (1, 1))  # the first call over the ceiling stops the turn
        self.assertTrue(self.manager.contexts[self.id]['cancel'])
        self.assertEqual(mes, 750_000)  # every billed call in the month's ledger, its record and the conversation
        self.assertEqual(registros, ['api_uso_0001.json', 'api_uso_0002.json', 'api_uso_0003.json'])
        self.assertEqual(meta['custo_micro_brl'], 750_000)
        self.assertEqual(self.manager.contexts[self.id]['causa'][0], 'sem_cota')  # the per-question limit

    def test_o_freio_com_o_evento_do_corte_falhando_uma_vez_para_no_teto(self):
        falhou = []

        def uma_vez(kind):
            if kind == 'erro' and not falhou:
                falhou.append(kind)
                return True
            return False

        interrupcoes, parou_na, mes, registros = self.frear(2000, (1200, 1200, 500), uma_vez)
        self.assertEqual((falhou, parou_na, len(interrupcoes)), (['erro'], 2, 1))
        self.assertEqual(len(registros), 3)
        avisos = [e['dados'] for e in self.manager.contexts[self.id]['events'] if e['tipo'] == 'aviso']
        self.assertTrue(any('erro não gravado' in json.dumps(a, ensure_ascii=False) for a in avisos), avisos)

    def test_o_freio_com_o_disco_cheio_para_na_primeira_chamada(self):
        """Nothing writes (events, the month, the day, the call's record, the conversation): the spend cannot be counted,
        so the first call stops the turn, and the totals stay in memory."""
        with mock.patch.object(self.manager, '_save', side_effect=OSError(28, 'Sem espaço no disco')), \
                self.assertLogs('vlado.conversas', 'WARNING'):
            interrupcoes, parou_na, mes, registros = self.frear(10_000, (1200, 1200, 1200), lambda kind: True,
                                                                disco_cheio=True)
        self.assertEqual((parou_na, len(interrupcoes), mes, registros), (1, 1, 0, []))
        self.assertEqual(self.manager.contexts[self.id]['meta']['custo_micro_brl'], 750_000)

    def test_conversa_reaberta_que_nao_grava_fica_interrompida_e_nao_executando(self):
        """R1 (Coruja on c1b0523): reopened after a restart, with calls to sum back, and the save fails. The conversation
        is 'interrompido' (nothing runs any more), not 'executando' until the next restart; the spend is summed."""
        self.chamar(self.manager, 2)
        with mock.patch.object(self.manager, '_save'):  # the third call's record is on the disk, the file is behind
            self.chamar(self.manager, 1)
        outro = self.ca.Conversas(self.root)
        with mock.patch.object(outro, '_save', side_effect=OSError(28, 'Sem espaço no disco')), \
                self.assertLogs('vlado.conversas', 'WARNING'):
            ctx = outro._get(self.id)
        self.assertEqual(ctx['meta']['estado'], 'interrompido')
        self.assertEqual(ctx['meta']['custo_micro_brl'], 750_000)
        outro._save(self.id)
        conversa = self.root / 'conversas' / self.id / 'conversa.json'
        self.assertEqual(json.loads(conversa.read_text(encoding='utf-8'))['estado'], 'interrompido')

    @unittest.skipUnless(os.name == 'nt', 'só o Windows recusa a troca com um leitor aberto')
    def test_com_leitores_em_laco_a_trava_espera_no_maximo_1_s_e_o_gasto_nao_se_perde(self):
        """The Maestro's (a) on 04/12: eight readers of conversa.json in a loop (the measurement made each save wait the 5 s
        and fail). With the manager's lock held the swap waits 1 s at most; the five calls reach their records and the
        month's ledger all the same (N6)."""
        conversa = self.root / 'conversas' / self.id / 'conversa.json'
        self.manager._save(self.id)
        parar = threading.Event()

        def ler():
            while not parar.is_set():
                try:
                    conversa.read_bytes()
                except OSError:
                    pass

        leitores = [threading.Thread(target=ler, daemon=True) for _ in range(8)]
        for leitor in leitores:
            leitor.start()
        esperas = []
        real_trocar = comum._trocar

        def trocar(temp, path, prazo, com_trava=False):
            inicio = time.monotonic()
            try:
                return real_trocar(temp, path, prazo, com_trava)
            finally:
                if Path(path).name == 'conversa.json':
                    esperas.append(time.monotonic() - inicio)

        try:
            with mock.patch.object(comum, '_trocar', trocar):
                limites = self.chamar(self.manager, 5)
        finally:
            parar.set()
            for leitor in leitores:
                leitor.join(5)
        self.assertEqual(len(esperas), 5)
        self.assertLess(max(esperas), comum.PRAZO_COM_TRAVA + 0.3, esperas)
        self.assertEqual(sorted(p.name for p in (self.run / 'saidas').glob('api_uso_*.json')),
                         [f'api_uso_{n:04}.json' for n in range(1, 6)])
        self.assertEqual(sum(c.args[3]['micro_brl'] for c in limites.call_args_list), 1_250_000)
        self.manager._save(self.id)  # the readers gone, the file gets the five
        self.assertEqual(json.loads(conversa.read_text(encoding='utf-8'))['custo_micro_brl'], 1_250_000)

    @unittest.skipUnless(os.name == 'nt', 'só o Windows recusa a troca com um leitor aberto')
    def test_leitor_que_segura_o_arquivo_prende_a_trava_1_s_e_nao_5(self):
        conversa = self.root / 'conversas' / self.id / 'conversa.json'
        self.manager._save(self.id)
        with open(conversa, 'rb'):
            inicio = time.monotonic()
            with self.assertRaises(PermissionError):
                self.manager._save(self.id)
            self.assertLess(time.monotonic() - inicio, comum.PRAZO_COM_TRAVA + 0.5)

    @unittest.skipUnless(os.name == 'nt', 'só o Windows recusa a troca com um leitor aberto')
    def test_espera_longa_com_a_trava_vai_ao_log(self):
        conversa = self.root / 'conversas' / self.id / 'conversa.json'
        self.manager._save(self.id)
        leitor = open(conversa, 'rb')
        threading.Timer(0.4, leitor.close).start()
        with self.assertLogs('vlado.gravacao', 'WARNING') as registro:
            self.manager._save(self.id)
        self.assertTrue(any('trava das conversas' in linha for linha in registro.output), registro.output)

    def test_registro_ilegivel_e_pulado_e_os_outros_somam(self):
        self.chamar(self.manager, 1)
        self.manager._fechar(self.id)
        self.chamar(self.manager, 2)
        (self.run / 'saidas' / 'api_uso_0002.json').write_bytes(b'\x00' * 8)
        zerar(self.root / 'conversas' / self.id / 'conversa.json')
        with self.assertLogs('vlado.conversas', 'WARNING'):
            _, ctx = self.abrir_de_novo()
        self.assertEqual(ctx['meta']['custo_micro_brl'], 500_000)
        self.assertEqual(ctx['meta']['usos_contados'], {'R001': 3})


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

    def test_o_fecho_da_conversa_e_o_do_fluxo_nao_se_cruzam(self):
        """N2 (Coruja on 896375d): the conversation's closing point reads the flow's state, and the flow accepts a stage and
        writes the state and its copy before the conversation writes the copy of what it had read. The copy on the disk
        was the older one; the round's lock makes the flow wait, and the newest copy stays."""
        estado = self.run / 'saidas' / 'codex_fluxo_estado.json'
        leu, seguir = threading.Event(), threading.Event()
        real_fecho = comum.gravar_fecho

        def gravar_fecho(path, conteudo):
            if threading.current_thread() is conversa and Path(path).name == estado.name:
                leu.set()
                seguir.wait(5)
            return real_fecho(path, conteudo)

        fluxo = Fluxo(self.root, self.run, {'id': self.id, 'caso': 'caso_a', 'rodada': 'R001'}, {}, instrucoes={})
        fluxo.accepted['inventario'] = {'arquivo': 'saidas/x.md', 'sha256': '0' * 64}
        with mock.patch.object(comum, 'gravar_fecho', gravar_fecho):
            conversa = threading.Thread(target=self.manager._fechar, args=(self.id,))
            conversa.start()
            self.assertTrue(leu.wait(5))
            etapa = threading.Thread(target=fluxo.checkpoint, kwargs={'fecho': True})
            etapa.start()
            etapa.join(0.5)
            seguir.set()
            conversa.join(5)
            etapa.join(5)
        copia = comum.copia_de_fecho(estado)
        self.assertEqual(copia.read_bytes(), estado.read_bytes())
        self.assertIn('inventario', json.loads(copia.read_text(encoding='utf-8'))['etapas'])

    def test_a_entrega_aceita_vai_ao_servidor_da_api_com_fecho(self):
        """N4 (Coruja on 896375d): the answer to the call that has a stage accepted carries ``fecho``, so the API server
        copies its history at once; any other answer does not."""
        enviados = []
        self.manager.rpc = mock.Mock(send=enviados.append)
        self.manager.contexts[self.id]['tool_lock'] = threading.Lock()
        pedido = {'id': 'x', 'method': 'item/tool/call',
                  'params': {'tool': 'consultar_acervo', 'arguments': {'acao': 'guardar'}}}
        for estado, esperado in (('etapa_validada', True), ('lido', None)):
            with mock.patch.object(self.manager, 'ferramenta', return_value=({'estado': estado}, [])), \
                    mock.patch('codex_apuracao.para_o_modelo', lambda resultado, acao, pipeline, **_: resultado):
                self.manager._request(self.id, pedido)
            self.assertEqual(enviados.pop()['result'].get('fecho'), esperado, estado)

    def test_o_fecho_leva_os_eventos_ao_disco_antes_das_copias(self):
        """N1 (Coruja on 896375d): eventos.jsonl (the reads the resume rebuilds its references from) reaches the disk at
        the conversation's closing point, before the copies; and at the flow's own closing point, before the state's copy
        that says the stage was accepted."""
        eventos = self.root / 'conversas' / self.id / 'eventos.jsonl'
        self.manager._event(self.id, 'fonte', {'referencia': 'sintetica'})
        with Contagem() as c:
            self.manager._fechar(self.id)
        self.assertEqual(c.nomes[0], 'eventos.jsonl')  # the first flush of the closing point
        self.assertEqual(c.nomes.count('eventos.jsonl'), 1)
        fluxo = Fluxo(self.root, self.run, {'id': self.id, 'caso': 'caso_a', 'rodada': 'R001'}, {}, instrucoes={})
        fluxo.begin('inventario', 1)
        ordem = []
        real_sinc, real_fecho = comum.sincronizar, comum.gravar_fecho
        with mock.patch.object(comum, 'sincronizar', lambda p: (ordem.append(('eventos', Path(p).name)), real_sinc(p))[1]), \
                mock.patch.object(comum, 'gravar_fecho', lambda p, c: (ordem.append(('copia', p.name)), real_fecho(p, c))):
            fluxo.checkpoint(fecho=True)
        self.assertEqual(ordem, [('eventos', 'eventos.jsonl'), ('copia', 'codex_fluxo_estado.json')])
        self.assertTrue(eventos.is_file())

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
        self.addCleanup(self.manager.close)  # before the folder goes: it waits for the closing points of the reopened ones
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

    def test_a_danificada_tem_a_data_aproximada_do_indice_e_so_ela(self):
        """The Lume's request (04/12): the damaged conversation's created_at comes from its mark in the case's index,
        marked as approximate; a readable conversation keeps its own date, with no such mark."""
        from datetime import datetime, timezone
        zerar(self.ruim)
        marca = self.root / 'conversas' / '.por_caso' / 'caso_a' / self.ids[1]
        quando = datetime(2026, 11, 20, 14, 30, tzinfo=timezone.utc).timestamp()
        os.utime(marca, (quando, quando))
        with self.assertLogs('vlado.conversas', 'WARNING'):
            conversas = {c['id']: c for c in self.manager.listar('caso_a', None)['conversas']}
        danificada, legivel = conversas[self.ids[1]], conversas[self.ids[0]]
        self.assertEqual((danificada['estado'], danificada['criada_em_utc'], danificada['criada_em_aproximada']),
                         ('danificada', '2026-11-20T14:30:00+00:00', True))
        self.assertEqual(legivel['criada_em_utc'], '2026-12-03T00:00:00+00:00')
        self.assertNotIn('criada_em_aproximada', legivel)
        marca.unlink()  # no mark to read: no date at all, and no mark of approximation
        with self.assertLogs('vlado.conversas', 'WARNING'):
            conversas = {c['id']: c for c in self.manager.listar('caso_a', None)['conversas']}
        self.assertNotIn(self.ids[1], conversas)  # without its index mark it is not known to be of this case

    def test_com_uma_conversa_danificada_so_a_apuracao_inteira_vai_a_lixeira(self):
        """The Maestro's decision on the Tranca's apagamento-fecho (04/12): a damaged conversation without a readable copy
        stops moving a part of its case to the trash (nothing changes), but not the whole case: the damaged one goes with it
        by the case's index."""
        import lixeira
        comum.escrever_json(self.root / 'casos' / 'catalogo.json',
                            {'casos': [{'id': 'caso_a', 'titulo': 'Caso sintético', 'manifesto': 'casos/caso_a/manifesto.json',
                                        'exemplo': False, 'documentos': 0}]})
        (self.root / 'casos' / 'caso_a').mkdir(parents=True)
        zerar(self.ruim)
        with self.assertLogs('vlado.conversas', 'WARNING'):
            self.manager.listar('caso_a', None)  # the damaged one is seen once, as the screen does
        with self.assertRaisesRegex(ValueError, 'danificada e sem ponto salvo'):
            self.manager.gerenciar('excluir', {'tipo': 'conversa', 'caso': 'caso_a', 'conversa': self.ids[0]})
        self.assertEqual(lixeira.ativos(self.root), [])  # nothing changed
        resposta = self.manager.gerenciar('excluir', {'tipo': 'caso', 'caso': 'caso_a'})
        self.assertEqual((resposta['estado'], resposta['item']['tipo'], resposta['item']['caso']), ('excluido', 'caso', 'caso_a'))
        self.assertTrue(lixeira.excluido(self.root, 'caso_a', conversa=self.ids[1]))  # the damaged one goes with the case
        with self.assertRaises(ValueError):  # the case is in the trash: nothing of it is managed any more
            self.manager.gerenciar('excluir', {'tipo': 'conversa', 'caso': 'caso_a', 'conversa': self.ids[0]})

    def test_zerada_com_fecho_volta_do_fecho_e_so_quem_abre_a_regrava(self):
        comum.gravar_fecho(self.ruim, self.ruim.read_bytes())
        zerar(self.ruim)
        antes = self.ruim.read_bytes()
        with self.assertLogs('vlado.gravacao', 'WARNING'):
            self.assertEqual(self.listar()[self.ids[1]], 'interrompido')
        self.assertEqual(self.ruim.read_bytes(), antes)  # A8 of the Tranca: the list only reads
        with self.assertLogs('vlado.gravacao', 'WARNING'):
            self.manager._get(self.ids[1])
        self.assertEqual(json.loads(self.ruim.read_text())['id'], self.ids[1])  # opening writes it back
        self.assertEqual(list(self.ruim.parent.glob('conversa.ilegivel-*')), [])  # zeros carry nothing to keep
        del self.manager.contexts[self.ids[1]]
        self.ruim.write_bytes(b'{"id": "corta')
        with self.assertLogs('vlado.gravacao', 'WARNING'):
            ctx = self.manager._get(self.ids[1])
        self.assertEqual(ctx['meta']['estado'], 'interrompido')
        self.assertTrue(any('queda de energia' in json.dumps(e['dados'], ensure_ascii=False) for e in ctx['events']))
        guardado, = self.ruim.parent.glob('conversa.ilegivel-*')
        self.assertEqual(guardado.read_bytes(), b'{"id": "corta')

    def test_o_fecho_da_conversa_reaberta_esta_entre_as_threads_que_o_gerenciador_espera(self):
        """Sonda on 2ad42ecc (the Maestro's decision, 18/12/2026): reopening a conversation a restart interrupted closes it
        (b3b825d0) in a thread of its own, since the manager's lock is held, and that closing point syncs eventos.jsonl.
        Nothing waited for it, and this class's cleanup removed the folder while it still had the file open (WinError 32
        on Windows). It is among the manager's threads now: aguardar_threads and close() wait for it."""
        sincronizar, sincronizados = comum.sincronizar, []

        def devagar(caminho, *args, **kwargs):  # a slow disk: the closing point keeps the file open a while
            if Path(caminho).name == 'eventos.jsonl':
                with open(caminho, 'rb'):
                    time.sleep(0.5)
                sincronizados.append(Path(caminho).parent.name)
            return sincronizar(caminho, *args, **kwargs)

        with mock.patch.object(comum, 'sincronizar', devagar):
            self.assertEqual(self.manager._get(self.ids[0])['meta']['estado'], 'interrompido')
            aguardar_threads(self.manager)
            self.assertEqual(sincronizados, [self.ids[0]])
            self.assertEqual(self.manager._get(self.ids[1])['meta']['estado'], 'interrompido')
            self.manager.close()
            self.assertEqual(sincronizados, [self.ids[0], self.ids[1]])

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


class ThreadsDoGerenciadorTest(unittest.TestCase):
    """R1 of the Tranca on 7b8be9b1 (the Maestro's decision, 18/12/2026): a thread enters the manager's list
    (Conversas._nova_thread) only once it has started. In the list before its start, a close() that read the list in
    between raised RuntimeError ("cannot join thread before it is started") and stopped halfway; and a start that failed
    (no memory for one more thread) left in the list a thread that no close() could join. Only the thread of this test's
    own target is held or refused: any other thread started meanwhile starts as always."""

    def setUp(self):
        import codex_apuracao
        self.codex_apuracao = codex_apuracao
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.manager = Conversas(Path(pasta.name))
        self.addCleanup(self.manager.close)

    def classe(self, alvo, comecar):
        """A Thread whose start, for ``alvo`` alone, runs ``comecar()`` first."""
        real = threading.Thread

        class Thread(real):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.da_prova = kwargs.get('target') is alvo  # _nova_thread passes it by name

            def start(self):
                if self.da_prova:
                    comecar()
                super().start()
        return Thread

    def test_close_no_meio_do_inicio_de_uma_thread_nova_espera_sem_levantar(self):
        comecando, segue = threading.Event(), threading.Event()

        def alvo():
            pass

        def segurar():  # the window: the thread is being started, and close() reads the list now
            comecando.set()
            segue.wait(10)

        def iniciar():
            with mock.patch.object(self.codex_apuracao.threading, 'Thread', self.classe(alvo, segurar)):
                self.manager._nova_thread(alvo)

        quem_inicia = threading.Thread(target=iniciar, daemon=True)
        quem_inicia.start()
        self.assertTrue(comecando.wait(10))
        try:
            self.manager.close()
        finally:
            segue.set()
            quem_inicia.join(10)
        self.assertFalse(quem_inicia.is_alive())
        self.assertTrue(self.manager.workers)
        self.assertTrue(all(t.ident is not None for t in self.manager.workers))  # every one in the list has started

    def test_a_thread_que_nao_chega_a_comecar_nao_fica_na_lista(self):
        def alvo():
            pass

        def sem_memoria():
            raise RuntimeError("can't start new thread")

        with mock.patch.object(self.codex_apuracao.threading, 'Thread', self.classe(alvo, sem_memoria)):
            with self.assertRaises(RuntimeError):
                self.manager._nova_thread(alvo)
        self.assertEqual(self.manager.workers, [])
        self.manager.close()  # nothing in the list that it cannot join


class TrocaEPermissoesTest(unittest.TestCase):
    """(d) of viga-duravel, and the Prumo's datum: on Windows a reader that holds the destination open blocks the replacement;
    the writer retries until a deadline (the fsync before the loop) and, when it runs out, the old file is whole and the error
    is clear."""

    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self._pasta.cleanup)
        self.pasta = Path(self._pasta.name)
        self.alvo = self.pasta / 'conversa.json'
        comum.gravar_atomico(self.alvo, b'{"n": 0}')

    def test_dois_leitores_em_laco_e_o_escritor_grava_todas(self):
        fim, erros, leituras = threading.Event(), [], [0]

        def ler():
            while not fim.is_set():
                try:
                    with open(self.alvo, 'rb') as stream:  # holds the file open as the screen's requests do
                        json.loads(stream.read())
                    leituras[0] += 1
                except PermissionError:
                    pass  # the reader's own retry is the leitura-em-troca's (Prumo); here the writer is the point
                except Exception as exc:  # noqa: BLE001 - counted, then asserted
                    erros.append(repr(exc))
        leitores = [threading.Thread(target=ler) for _ in range(2)]
        for leitor in leitores:
            leitor.start()
        try:
            for n in range(1, 31):
                comum.gravar_atomico(self.alvo, json.dumps({'n': n, 'texto': 'x' * 2000}).encode())
        finally:
            fim.set()
            for leitor in leitores:
                leitor.join()
        self.assertEqual(erros, [])
        self.assertEqual(json.loads(self.alvo.read_bytes())['n'], 30)
        self.assertGreater(leituras[0], 30)
        self.assertEqual(list(self.pasta.glob('tmp*')), [])

    def test_o_fsync_vem_antes_do_laco_de_troca(self):
        ordem, trocar = [], os.replace

        def troca(origem, destino):
            ordem.append('troca')
            trocar(origem, destino)
        with mock.patch.object(comum, '_fsync_arquivo', lambda d: ordem.append('fsync')),                 mock.patch.object(comum.os, 'replace', troca):
            comum.gravar_atomico(self.alvo, b'{"n": 1}')
        self.assertEqual(ordem[:2], ['fsync', 'troca'])

    @unittest.skipUnless(os.name == 'nt', 'só o Windows recusa a troca de um arquivo aberto')
    def test_esgotado_o_prazo_o_velho_fica_inteiro_e_o_erro_e_claro(self):
        with open(self.alvo, 'rb'):  # held for the whole deadline
            with self.assertLogs('vlado.gravacao', 'WARNING'), \
                    self.assertRaisesRegex(PermissionError, r'não foi substituído em 0\.3 s.*versão anterior está inteira'):
                comum.gravar_atomico(self.alvo, b'{"n": 9}', prazo=0.3)
        self.assertEqual(json.loads(self.alvo.read_bytes()), {'n': 0})
        self.assertEqual(list(self.pasta.glob('tmp*')), [])

    def test_somente_leitura_e_recusado_e_o_velho_fica(self):
        os.chmod(self.alvo, 0o444)
        self.addCleanup(os.chmod, self.alvo, 0o644)
        with self.assertRaisesRegex(PermissionError, 'somente leitura'):
            comum.gravar_atomico(self.alvo, b'{"n": 9}')
        self.assertEqual(json.loads(self.alvo.read_bytes()), {'n': 0})
        self.assertEqual(list(self.pasta.glob('tmp*')), [])

    @unittest.skipIf(os.name == 'nt', 'modos POSIX')
    def test_modo_pelo_umask_e_a_regravacao_mantem_o_modo(self):
        anterior = os.umask(0o027)
        try:
            comum.gravar_atomico(self.pasta / 'novo.json', b'{}')
        finally:
            os.umask(anterior)
        self.assertEqual((self.pasta / 'novo.json').stat().st_mode & 0o777, 0o640)
        os.chmod(self.alvo, 0o604)
        comum.gravar_atomico(self.alvo, b'{"n": 1}')
        self.assertEqual(self.alvo.stat().st_mode & 0o777, 0o604)

    @unittest.skipIf(os.name == 'nt', 'dono POSIX')
    def test_sem_permissao_de_manter_o_dono_avisa_e_grava(self):
        estado = os.stat(self.alvo)
        falso = os.stat_result((estado.st_mode, estado.st_ino, estado.st_dev, estado.st_nlink, estado.st_uid + 1,
                                estado.st_gid, estado.st_size, estado.st_atime, estado.st_mtime, estado.st_ctime))
        comum.AVISOS_SEM_FSYNC.discard('dono')
        with mock.patch.object(comum.os, 'fchown', side_effect=PermissionError(1, 'EPERM')), \
                self.assertLogs('vlado.gravacao', 'WARNING'):
            descritor = os.open(self.pasta / 'outro', os.O_WRONLY | os.O_CREAT)
            try:
                comum._herdar_dono(descritor, falso)
            finally:
                os.close(descritor)

    def ligar(self, link, destino):
        try:
            os.symlink(destino, link)
        except (OSError, NotImplementedError) as exc:  # Windows without the privilege of creating links
            self.skipTest(f'sem link simbólico aqui: {exc}')

    def test_link_no_ultimo_componente_e_recusado_dentro_ou_fora_e_pasta_com_link_no_meio_segue(self):
        """A7 of the Tranca (the Maestro's decision): never followed nor replaced, wherever it points."""
        dados, fora = self.pasta / 'dados', self.pasta / 'fora'
        (dados / 'ajustes').mkdir(parents=True)
        fora.mkdir()
        (dados / 'config_real.json').write_bytes(b'{"v": 0}')
        (fora / 'alheio.json').write_bytes(b'{"v": 0}')
        self.ligar(dados / 'ajustes' / 'config.json', dados / 'config_real.json')
        self.ligar(dados / 'ajustes' / 'segredo.json', fora / 'alheio.json')
        for link in ('config.json', 'segredo.json'):
            with self.subTest(link=link), self.assertRaisesRegex(PermissionError, 'link simbólico'):
                comum.gravar_atomico(dados / 'ajustes' / link, b'{"v": 1}')
            self.assertTrue(os.path.islink(dados / 'ajustes' / link))
        self.assertEqual((dados / 'config_real.json').read_bytes(), b'{"v": 0}')
        self.assertEqual((fora / 'alheio.json').read_bytes(), b'{"v": 0}')
        self.assertEqual(list((dados / 'ajustes').glob('tmp*')), [])
        self.ligar(self.pasta / 'atalho', dados / 'ajustes')  # a folder link in the middle: as the system resolves it
        comum.gravar_atomico(self.pasta / 'atalho' / 'novo.json', b'{"v": 2}')
        self.assertEqual((dados / 'ajustes' / 'novo.json').read_bytes(), b'{"v": 2}')

    def test_link_e_recusado_sem_precisar_criar_um(self):
        """Windows here cannot create links without a privilege: the refusal itself, by what os.path.islink says."""
        alvo = self.pasta / 'conversa.json'
        with mock.patch.object(comum.os.path, 'islink', lambda p: Path(p) == alvo):
            with self.assertRaisesRegex(PermissionError, 'link simbólico'):
                comum.gravar_atomico(alvo, b'{"n": 9}')
        self.assertEqual(json.loads(alvo.read_bytes()), {'n': 0})
        self.assertEqual(list(self.pasta.glob('tmp*')), [])

class ModoPedidoTest(unittest.TestCase):
    """A1 of the Tranca (barra): the keys' file is never, not even while it is written, more open than 0600."""

    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self._pasta.cleanup)
        self.pasta = Path(self._pasta.name)

    def test_o_temporario_nasce_com_o_modo_pedido_e_o_modo_vem_antes_do_conteudo(self):
        criados, outros, aplicados, abrir, aplicar = [], [], [], os.open, comum._aplicar_modo

        def abrir_espiando(caminho, flags, modo=0o777, *a, **k):
            # Only the temporary file inside the folder: on Linux the folder itself (/tmp/tmpXXXX) is opened too, for its
            # fsync, and its name also starts with tmp.
            if Path(caminho).parent == self.pasta and Path(caminho).name.startswith('tmp'):
                criados.append(modo)
            else:
                outros.append(Path(caminho))
            return abrir(caminho, flags, modo, *a, **k)

        def aplicar_espiando(descritor, modo, anterior):
            aplicados.append((modo, os.fstat(descritor).st_size))  # still empty when the mode is set
            aplicar(descritor, modo, anterior)
        # The folder's fsync on, as on Linux, on every system: Windows has none, and there a failing open of a folder is ignored.
        with mock.patch.object(comum.os, 'open', abrir_espiando), mock.patch.object(comum, '_aplicar_modo', aplicar_espiando), \
                mock.patch.object(comum, 'SINCRONIZA_PASTA', True):
            comum.gravar_atomico(self.pasta / 'chaves.json', b'{"k": "sintetica"}', modo=0o600)
            comum.gravar_atomico(self.pasta / 'chaves.json', b'{"k": "outra"}', modo=0o600)
            comum.gravar_atomico(self.pasta / 'comum.json', b'{}')
        self.assertEqual(criados, [0o600, 0o600, 0o666])
        self.assertEqual(outros, [self.pasta] * 3)  # the Linux case happened here: the folder opened once per write
        self.assertEqual(aplicados, [(0o600, 0), (0o600, 0), (None, 0)])

    def test_segredos_e_o_estado_do_backup_pedem_0600(self):
        import backup
        import segredos
        with mock.patch.object(segredos, '_atomico', wraps=segredos._atomico) as espiao:
            segredos._gravar(self.pasta, {'sintetico': True}, self.pasta / 'segredos' / 'chaves.json')
        self.assertEqual(espiao.call_args.kwargs.get('modo'), 0o600)
        with mock.patch.object(comum, 'gravar_atomico', wraps=comum.gravar_atomico) as espiao:
            backup._gravar_estado({'trabalho': self.pasta}, ultimo='sintetico')
        self.assertEqual(espiao.call_args.kwargs.get('modo'), 0o600)

    @unittest.skipIf(os.name == 'nt', 'modos POSIX')
    def test_com_umask_022_nada_aparece_mais_aberto_que_0600(self):
        vistos, fsync = [], comum._fsync_arquivo

        def olhar(descritor):
            vistos.append(os.fstat(descritor).st_mode & 0o777)
            fsync(descritor)
        anterior = os.umask(0o022)
        try:
            with mock.patch.object(comum, '_fsync_arquivo', olhar):
                comum.gravar_atomico(self.pasta / 'chaves.json', b'{"k": 1}', modo=0o600)
                os.chmod(self.pasta / 'chaves.json', 0o644)  # a rewrite asked 0600 closes it again, before the content
                comum.gravar_atomico(self.pasta / 'chaves.json', b'{"k": 2}', modo=0o600)
        finally:
            os.umask(anterior)
        self.assertEqual(vistos, [0o600, 0o600])
        self.assertEqual((self.pasta / 'chaves.json').stat().st_mode & 0o777, 0o600)


class RodadaApagadaTest(unittest.TestCase):
    """A3 of the Tranca: a late write (tool, call record, query) never creates again a round deleted for good."""

    def setUp(self):
        import shutil
        self.rmtree = shutil.rmtree
        self._pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self._pasta.cleanup)
        self.root = Path(self._pasta.name)
        self.run = self.root / 'execucoes' / 'caso_a' / 'R001'
        (self.run / 'saidas').mkdir(parents=True)

    def test_rodada_apagada_antes_nada_e_recriado(self):
        self.rmtree(self.root / 'execucoes' / 'caso_a')
        for exclusivo in (True, False):
            with self.subTest(exclusivo=exclusivo), self.assertRaises(comum.RodadaAusente):
                comum.escrever_json(self.run / 'saidas' / 'consultas_sqlite' / 'x.json', {'trecho': 'sintético'},
                                    exclusivo=exclusivo, raiz=self.run)
        self.assertFalse((self.root / 'execucoes' / 'caso_a').exists())

    def test_rodada_apagada_no_meio_nada_e_recriado(self):
        """Deleted between the check and the folders: one level at a time, never the parents."""
        criar, apagou = Path.mkdir, []

        def criar_e_apagar(pasta, *a, **k):
            if not apagou:
                apagou.append(True)
                self.rmtree(self.run)  # the deletion lands right now
            return criar(pasta, *a, **k)
        with mock.patch.object(Path, 'mkdir', criar_e_apagar), self.assertRaises(comum.RodadaAusente):
            comum.escrever_json(self.run / 'saidas' / 'consultas_sqlite' / 'x.json', {}, exclusivo=True, raiz=self.run)
        self.assertFalse(self.run.exists())

    def test_rodada_que_existe_ganha_so_as_pastas_de_baixo(self):
        comum.escrever_json(self.run / 'saidas' / 'consultas_sqlite' / 'x.json', {}, exclusivo=True, raiz=self.run)
        self.assertTrue((self.run / 'saidas' / 'consultas_sqlite' / 'x.json').is_file())
        with self.assertRaises(ValueError):
            comum.escrever_json(self.root / 'fora.json', {}, raiz=self.run)

    def test_o_registro_da_chamada_de_uma_rodada_apagada_e_descartado_com_log(self):
        manager = Conversas(self.root)
        identificador = 'c' * 32
        (self.root / 'conversas' / identificador).mkdir(parents=True)
        manager.contexts[identificador] = {'meta': {'id': identificador, 'caso': 'caso_a', 'estado': 'executando'},
                                           'events': [], 'busy': True, 'run': self.run}
        self.rmtree(self.root / 'execucoes')
        with mock.patch.object(manager, '_aplicar_limites'), self.assertLogs('vlado.conversas', 'WARNING') as registro:
            manager._uso(identificador, {'uso': {'entrada': 10, 'saida': 2}, 'recusaSemCusto': 'teste'})
        self.assertIn('não existe mais', '\n'.join(registro.output))
        self.assertFalse((self.root / 'execucoes').exists())
        self.assertEqual(manager.contexts[identificador]['meta']['uso_tokens'], {'entrada': 10, 'saida': 2})

    def test_a_consulta_de_uma_rodada_apagada_nao_a_recria(self):
        import indice_sqlite
        self.rmtree(self.run)
        with self.assertRaises(FileNotFoundError):
            indice_sqlite._salvar_log(self.run, {'consulta': 'sintética', 'resultados': []})
        self.assertFalse(self.run.exists())


if __name__ == '__main__':
    unittest.main()
