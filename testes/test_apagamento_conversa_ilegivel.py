"""Contenção da P71 (a): o apagamento que encontra uma conversa que não se lê é recusado, sem apagar, mover nem registrar nada.

A Mesa lia as conversas com glob e pulava a que não abria: com A e B usando R002, apagar A com a B ilegível levava a R002 da
B; e apagar a apuração deixava a B no disco. Sem ler não se sabe de que apuração a conversa é: recusa em todas.
Dados sintéticos; sem rede."""
import contextlib
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
from agente_fluxo_fixture import aguardar_fim, completar, esperar, PRAZO_DA_PREPARACAO_S, terminou  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
import test_codex_integracao as fixture  # noqa: E402
import apagamento  # noqa: E402
import codex_apuracao  # noqa: E402
import erros  # noqa: E402
import lixeira  # noqa: E402

A, B = 'a' * 32, 'b' * 32


SCANDIR = os.scandir


@contextlib.contextmanager
def ligacao(link, alvo):
    """``link`` is a link to the folder ``alvo``, which may not exist (Windows: a junction, which asks for no privilege)."""
    if os.name == 'nt':
        import _winapi
        existia = alvo.exists()
        alvo.mkdir(exist_ok=True)
        _winapi.CreateJunction(str(alvo), str(link))
        if not existia:
            alvo.rmdir()
    else:
        link.symlink_to(alvo, target_is_directory=True)
    try:
        yield
    finally:
        os.rmdir(link) if os.name == 'nt' else link.unlink()


class Base(unittest.TestCase):
    def setUp(self):
        self.fx = Ambiente()
        self.addCleanup(self.fx.cleanup)
        self.root = self.fx.root.resolve()
        for rodada in ('R001', 'R002', 'R003'):
            pasta = self.root / 'execucoes/alpha' / rodada
            pasta.mkdir(parents=True, exist_ok=True)
            (pasta / 'sintetico.txt').write_text(rodada, encoding='utf-8')
        self.conversa(A, ['R001', 'R002'])
        self.conversa(B, ['R002', 'R003'])
        self.itens = {'rodada': lixeira.adicionar(self.root, 'rodada', 'alpha', 'Rodada', rodada='R003'),
                      'conversa': lixeira.adicionar(self.root, 'conversa', 'alpha', 'Conversa A', conversa=A, rodadas=['R001', 'R002']),
                      'caso': lixeira.adicionar(self.root, 'caso', 'alpha', 'Alpha')}
        self.tokens = {tipo: apagamento.alcance(self.root, item['id'])['confirmacao'] for tipo, item in self.itens.items()}

    def conversa(self, identificador, rodadas, **mudanca):
        caminho = self.root / f'conversas/{identificador}/conversa.json'
        escrever_json(caminho, {'id': identificador, 'caso': 'alpha', 'titulo': 'Sintética', 'rodadas': rodadas, **mudanca})
        return caminho

    def tudo(self):
        """Every file and folder of the data, and what is inside (the cadastro lock's own file apart)."""
        with mock.patch.object(os, 'scandir', SCANDIR):  # seen whole, whatever the test makes fail
            achados = [Path(pasta) / nome for pasta, pastas, arquivos in os.walk(self.root) for nome in pastas + arquivos]
        return {p.relative_to(self.root).as_posix(): p.read_bytes() if p.is_file() and not p.is_symlink() else None
                for p in achados if p.name != '.cadastro.trava'}

    def lendo(self, erro, alvo=None):
        """ler_json that fails with ``erro`` for B's file, as a lock of another program or a bad disk would."""
        alvo, ler = alvo or self.root / f'conversas/{B}/conversa.json', apagamento.ler_json

        def falha(caminho):
            if Path(caminho) == alvo:
                raise erro
            return ler(caminho)
        return mock.patch.object(apagamento, 'ler_json', falha)

    @contextlib.contextmanager
    def com_conteudo(self, conteudo):
        caminho = self.root / f'conversas/{B}/conversa.json'
        bom = caminho.read_bytes()
        caminho.write_bytes(conteudo)
        try:
            yield
        finally:
            caminho.write_bytes(bom)

    def sem_listar(self, erro):
        scandir = os.scandir

        def falha(caminho='.'):
            if Path(caminho) == self.root / 'conversas':
                raise erro
            return scandir(caminho)
        return mock.patch.object(apagamento.os, 'scandir', falha)

    def modos(self):
        """(name, context) of each way of not reading it."""
        yield 'sem permissão', self.lendo(PermissionError(13, 'Permission denied'))
        yield 'erro de disco', self.lendo(OSError(5, 'Input/output error'))
        yield 'pilha', self.lendo(RecursionError())
        yield 'a que está lá e responde não encontrada', self.lendo(FileNotFoundError(2, 'No such file'))
        yield 'a que está lá e responde não é pasta', self.lendo(NotADirectoryError(20, 'Not a directory'))
        for conteudo in (b'{', b'', b'\0' * 80, b'\xff\xfe', b'[]', b'null', b'"texto"', b'3', b'{}', b'{"caso": null}',
                         b'{"caso": 3, "id": "x"}', b'{"caso": "alpha", "id": "%s", "rodadas": 3}' % B.encode(),
                         b'{"caso": "alpha", "id": "%s", "rodadas": [3]}' % B.encode(),
                         b'{"caso": "alpha", "id": "%s", "rodadas": null}' % B.encode(),
                         b'{"caso": "alpha", "id": "%s", "rodadas": ["R002"]}' % A.encode(), b'{"caso": "alpha", "rodadas": ["R002"]}'):
            yield f'conteúdo {conteudo[:60]!r}', self.com_conteudo(conteudo)
        bom = {'id': B, 'caso': 'alpha', 'rodadas': ['R002', 'R003']}
        for rodadas in ('R002', '', {}, {'ids': ['R002']}, {'R002': 1}, ['R002', 2], ['R02'], ['r002'], ['R002 '], ['R002\n'], [''], [['R002']], False):
            yield f'rodadas {rodadas!r}', self.com_conteudo(json.dumps({**bom, 'rodadas': rodadas}).encode())
        yield 'rodadas ausente', self.com_conteudo(json.dumps({'id': B, 'caso': 'alpha'}).encode())
        for caso in ('', 'alpha ', ' alpha', 'alpha\n', 'ALPHA', '-alpha', '../alpha', 3, None, ['alpha']):
            yield f'caso {caso!r}', self.com_conteudo(json.dumps({**bom, 'caso': caso}).encode())
        yield 'a pasta não se lista', self.sem_listar(PermissionError(13, 'Permission denied'))
        yield 'a pasta com erro de disco', self.sem_listar(OSError(5, 'Input/output error'))
        yield 'a pasta que não é pasta', self.sem_listar(NotADirectoryError(20, 'Not a directory'))
        yield 'a pasta que está lá e responde não encontrada', self.sem_listar(FileNotFoundError(2, 'No such file'))


class RecusaTest(Base):
    def test_controle_com_tudo_legivel_a_rodada_da_outra_conversa_e_preservada(self):
        alcance = apagamento.alcance(self.root, self.itens['conversa']['id'])
        self.assertEqual((alcance['rodadas'], alcance['rodadas_preservadas']), (['R001'], ['R002']))
        apagamento.apagar(self.root, self.itens['conversa']['id'], self.tokens['conversa'], quem='admin')
        self.assertTrue((self.root / 'execucoes/alpha/R002/sintetico.txt').exists())
        self.assertFalse((self.root / 'execucoes/alpha/R001').exists())

    def test_a_conversa_que_nao_se_le_recusa_o_alcance_e_o_apagamento_nos_tres_tipos(self):
        for nome, modo in self.modos():
            with modo:
                for tipo, item in self.itens.items():
                    with self.subTest(modo=nome, tipo=tipo):
                        antes = self.tudo()
                        with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                            with self.assertRaises(apagamento.ConversaIlegivel) as recusa:
                                apagamento.alcance(self.root, item['id'])
                            with self.assertRaises(apagamento.ConversaIlegivel):
                                apagamento.apagar(self.root, item['id'], self.tokens[tipo], quem='admin')
                        self.assertEqual(self.tudo(), antes, 'nada apagado, movido nem registrado')
                        self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'conversa_ilegivel')
                        self.assertNotIn(B, str(recusa.exception), 'a conversa pode ser de outra redação')
                        self.assertTrue(any(B in linha or 'a pasta conversas' in linha for linha in aviso.output), 'o operador sabe qual')

    def assert_recusa_nos_tres_tipos(self):
        for tipo, item in self.itens.items():
            with self.subTest(tipo=tipo):
                antes = self.tudo()
                with self.assertLogs('vlado.apagamento', 'WARNING'):
                    with self.assertRaises(apagamento.ConversaIlegivel):
                        apagamento.alcance(self.root, item['id'])
                    with self.assertRaises(apagamento.ConversaIlegivel):
                        apagamento.apagar(self.root, item['id'], self.tokens[tipo], quem='admin')
                self.assertEqual(self.tudo(), antes, 'nada apagado, movido nem registrado')

    def test_a_pasta_da_conversa_que_e_ligacao_sem_conversa_recusa(self):
        pasta, guardada = self.root / f'conversas/{B}', self.root / 'guardada'
        pasta.rename(guardada)
        with self.subTest('sem destino'), ligacao(pasta, self.root / 'nada'):
            self.assert_recusa_nos_tres_tipos()
        (self.root / 'oca').mkdir()
        with self.subTest('o destino não tem a conversa'), ligacao(pasta, self.root / 'oca'):
            self.assert_recusa_nos_tres_tipos()
        with self.subTest('controle: lida pela ligação'), ligacao(pasta, guardada):
            self.assertEqual(apagamento.alcance(self.root, self.itens['conversa']['id'])['rodadas_preservadas'], ['R002'])

    def test_a_pasta_conversas_que_e_ligacao_sem_destino_recusa(self):
        conversas, guardada = self.root / 'conversas', self.root / 'guardada'
        conversas.rename(guardada)
        with ligacao(conversas, self.root / 'nada'):
            self.assert_recusa_nos_tres_tipos()
        with self.subTest('controle: lida pela ligação'), ligacao(conversas, guardada):
            self.assertEqual(apagamento.alcance(self.root, self.itens['conversa']['id'])['rodadas_preservadas'], ['R002'])

    def test_as_formas_legitimas_nao_recusam(self):
        for rodadas in ([], ['R001'], ['R001', 'R002'], ['R999'], ['R1000'], ['R100000']):
            for caso in ('alpha', 'a', '0-caso_1', 'a' * 64):
                with self.subTest(rodadas=rodadas, caso=caso):
                    self.conversa('c' * 32, rodadas, caso=caso)
                    esperadas = [A, B, 'c' * 32] if caso == 'alpha' else [A, B]
                    self.assertEqual(apagamento.alcance(self.root, self.itens['caso']['id'])['conversas'], esperadas)

    def test_depois_de_resolvida_o_apagamento_segue_como_antes(self):
        with self.com_conteudo(b'{'), self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaises(apagamento.ConversaIlegivel):
            apagamento.apagar(self.root, self.itens['caso']['id'], self.tokens['caso'], quem='admin')
        apagamento.apagar(self.root, self.itens['caso']['id'], self.tokens['caso'], quem='admin')
        self.assertFalse((self.root / f'conversas/{B}').exists(), 'a conversa B também saiu')
        self.assertFalse((self.root / 'execucoes/alpha').exists())

    def test_a_ilegivel_de_outra_apuracao_tambem_recusa_porque_nao_se_sabe_de_qual_e(self):
        caminho = self.conversa('c' * 32, ['R001'], caso='beta')
        apagamento.alcance(self.root, self.itens['caso']['id'])  # control: readable and of another case, it does not refuse
        caminho.write_bytes(b'{')
        with self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaises(apagamento.ConversaIlegivel):
            apagamento.alcance(self.root, self.itens['caso']['id'])

    def test_a_legivel_de_outra_apuracao_com_o_id_trocado_nao_recusa(self):
        self.conversa('c' * 32, ['R001'], caso='beta', id='d' * 32)
        self.assertEqual(apagamento.alcance(self.root, self.itens['caso']['id'])['confirmacao'], self.tokens['caso'])

    def test_o_que_nao_e_conversa_na_pasta_nao_recusa(self):
        (self.root / 'conversas/solto.txt').write_text('x', encoding='utf-8')
        (self.root / 'conversas/vazia').mkdir()
        (self.root / 'conversas' / apagamento.QUARENTENA).mkdir()
        self.assertEqual(apagamento.alcance(self.root, self.itens['caso']['id'])['confirmacao'], self.tokens['caso'])

    def test_sem_a_pasta_de_conversas_nao_recusa(self):
        (self.root / 'conversas').rename(self.root / 'guardada')
        self.assertEqual(apagamento.alcance(self.root, self.itens['caso']['id'])['conversas'], [])

    def test_a_conversa_que_e_link_sem_destino_recusa(self):
        caminho = self.root / f'conversas/{B}/conversa.json'
        with self.com_conteudo(b'{}'):
            caminho.unlink()
            try:
                os.symlink(self.root / 'nada', caminho)
            except OSError:
                caminho.write_bytes(b'{}')
                self.skipTest('Links simbólicos indisponíveis neste ambiente.')
            with self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaises(apagamento.ConversaIlegivel):
                apagamento.alcance(self.root, self.itens['caso']['id'])
            caminho.unlink()

    def test_permissao_negada_de_verdade(self):
        if os.name == 'nt' or os.geteuid() == 0:
            self.skipTest('Permissões POSIX, sem ser root.')
        for alvo in (self.root / f'conversas/{B}/conversa.json', self.root / f'conversas/{B}', self.root / 'conversas'):
            with self.subTest(alvo=alvo.name):
                modo = alvo.stat().st_mode
                alvo.chmod(0)
                try:
                    with self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaises(apagamento.ConversaIlegivel):
                        apagamento.apagar(self.root, self.itens['conversa']['id'], self.tokens['conversa'], quem='admin')
                finally:
                    alvo.chmod(modo)
                self.assertTrue((self.root / 'execucoes/alpha/R002/sintetico.txt').exists())

    def test_o_codigo_tem_ingles(self):
        self.assertIn('    conversa_ilegivel: "', (TESTES.parent / 'interface/i18n_en.js').read_text(encoding='utf-8'))


class PartidaTest(Base):
    """A partida espera na dúvida (P83 (b)): nem a conversa nem o manifesto que não se leem a fazem concluir um apagamento."""

    def setUp(self):
        super().setUp()
        sem_espera = mock.patch('apagamento.ESPERA_S', 0)  # the manifest that does not read is read again, with a wait
        sem_espera.start()
        self.addCleanup(sem_espera.stop)

    def cair_com_o_manifesto_quebrado(self, tipo, queda=2):
        """The deletion falls at the ``queda``-th root it would move (the ones before it are in the quarantine, the others in
        their places), and the manifest is broken. What the manifest said of the roots is kept for ``devolver``."""
        real, vezes = os.rename, []

        class Queda(BaseException):
            pass

        def cai_na_vez(origem, destino):
            vezes.append(1)
            if len(vezes) == queda:
                raise Queda
            return real(origem, destino)
        with mock.patch('apagamento.os.rename', side_effect=cai_na_vez), self.assertRaises(Queda):
            apagamento.apagar(self.root, self.itens[tipo]['id'], self.tokens[tipo], quem='admin')
        manifesto = self.root / apagamento.MANIFESTOS / f"{self.itens[tipo]['id']}.json"
        self.raizes = [tuple(par) for par in ler_json(manifesto)['raizes']]  # (where it was, where it goes) of each root
        manifesto.write_bytes(b'{')
        return manifesto

    def devolver(self, manifesto):
        """Back by hand: each root that went returns to where the manifest said it was, and the manifest leaves.

        By the manifest, and not by a fixed place for each volume: the roots go in the order of their names, and the case
        that has the card of the book of records (``casos/.livro/<caso>.json``) has it before its own folder. The way back
        that supposed the case's folder first renamed the card over the folder that was in its place (WinError 183).
        Returns the places of the roots it put back, in the order they had gone."""
        manifesto.unlink()
        voltaram = []
        for origem, parte in self.raizes:
            if (self.root / parte).exists():
                (self.root / parte).rename(self.root / origem)
                voltaram.append(origem)
            with contextlib.suppress(OSError):
                (self.root / parte).parent.rmdir()
        return voltaram

    def sem_quarentena(self):
        """``tudo`` without the folders of the quarantine and of the manifests, which a deletion creates and leaves empty."""
        return {nome: conteudo for nome, conteudo in self.tudo().items() if apagamento.QUARENTENA not in nome.split('/')}

    def test_a_partida_com_manifesto_e_conversa_ilegiveis_nao_conclui(self):
        for tipo in ('caso', 'conversa'):
            inteiro = self.sem_quarentena()
            manifesto = self.cair_com_o_manifesto_quebrado(tipo)
            for nome, modo in self.modos():
                with modo, self.subTest(tipo=tipo, modo=nome):
                    antes = self.tudo()
                    for _ in range(2):
                        with self.assertLogs('vlado.apagamento', 'WARNING'):
                            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'esperam': 1})
                        self.assertEqual(self.tudo(), antes)
                    self.assertIn(self.itens[tipo]['id'], [i['id'] for i in lixeira.ativos(self.root)])
                    self.assertTrue(apagamento.pendente(self.root, self.itens[tipo]))
            # Back by hand, for the next kind. The fall was at the second root: only the first one had gone.
            self.assertEqual(self.devolver(manifesto), [self.raizes[0][0]])
            self.assertEqual(self.sem_quarentena(), inteiro)

    def test_a_queda_depois_da_pasta_da_apuracao_tambem_espera(self):
        # The card of the book of records goes before the case's folder (``casos/.livro`` comes first in the order of the
        # names): the fall at the second root leaves the folder in its place. This one falls at the third, with the folder
        # itself in the quarantine, which is where a deletion concluded by mistake loses the most.
        inteiro = self.sem_quarentena()
        manifesto = self.cair_com_o_manifesto_quebrado('caso', queda=3)
        self.assertFalse((self.root / 'casos/alpha').exists())
        for nome, modo in (('conversa legível', contextlib.nullcontext()), ('conversa ilegível', self.com_conteudo(b'{'))):
            with modo, self.subTest(modo=nome):
                antes = self.tudo()
                with self.assertLogs('vlado.apagamento', 'WARNING'):
                    self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'esperam': 1})
                self.assertEqual(self.tudo(), antes)
                self.assertIn(self.itens['caso']['id'], [i['id'] for i in lixeira.ativos(self.root)])
        self.assertEqual(self.devolver(manifesto), ['casos/.livro/alpha.json', 'casos/alpha'])
        self.assertEqual(self.sem_quarentena(), inteiro)

    def test_com_a_conversa_legivel_o_manifesto_ilegivel_tambem_espera(self):
        # P83 (b). Antes: ilegiveis 1, a raiz que estava no lugar apagada e o item fora da lixeira.
        self.cair_com_o_manifesto_quebrado('caso')
        antes = self.tudo()
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'esperam': 1})
        self.assertEqual(self.tudo(), antes)

    def test_o_item_que_espera_nao_segura_o_outro_na_mesma_partida(self):
        manifesto = self.cair_com_o_manifesto_quebrado('caso')
        outros = {'0' * 32: 'R901', 'f' * 32: 'R902'}  # before and after it, in the order they are read
        for nome, rodada in outros.items():  # a manifest only counts with the roots of its own item: a round, and its folder
            escrever_json(self.root / apagamento.MANIFESTOS / f'{nome}.json', {
                'item': {'id': nome, 'tipo': 'rodada', 'caso': 'beta', 'rodada': rodada}, 'fase': 'renomeando',
                'raizes': [[f'execucoes/beta/{rodada}', f'execucoes/{apagamento.QUARENTENA}/{nome}/0']]})
            (self.root / f'execucoes/{apagamento.QUARENTENA}/{nome}/0').mkdir(parents=True)
        with self.com_conteudo(b'{'), self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 2)
        self.assertTrue(manifesto.exists())
        for rodada in outros.values():
            self.assertTrue((self.root / f'execucoes/beta/{rodada}').is_dir())

    def test_o_manifesto_ilegivel_de_item_que_ja_saiu_da_lixeira_tambem_espera(self):
        # P83 (b). Antes: ilegiveis 1, e a quarentena e o manifesto removidos.
        self.cair_com_o_manifesto_quebrado('caso')
        lixeira.salvar(self.root, [i for i in lixeira.registros(self.root) if i['id'] != self.itens['caso']['id']])
        antes = self.tudo()
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual({k: v for k, v in apagamento.retomar(self.root).items() if v}, {'por_ler': 1, 'esperam': 1})
        self.assertEqual(self.tudo(), antes)


class ConversaDaMesaTest(unittest.TestCase):
    """What the Mesa itself writes is never refused: on creation, with the first round, cancelled and with a second round."""
    start = fixture.CodexIntegrationTest.start
    setUp = fixture.CodexIntegrationTest.setUp

    def test_a_conversa_que_a_mesa_grava_nao_recusa(self):
        gravadas, gravar = [], codex_apuracao._atomico

        def anotar(caminho, dados, **opcoes):  # opcoes: the durability class (viga-duravel)
            if Path(caminho).name == 'conversa.json':
                gravadas.append(dados)
            return gravar(caminho, dados, **opcoes)
        with mock.patch.object(codex_apuracao, '_atomico', anotar):
            chat = self.start()
            esperar(lambda: self.manager.contexts[chat]['meta'].get('turn_id') or terminou(self.manager.contexts[chat]['meta']), PRAZO_DA_PREPARACAO_S)
            completar(self.manager, chat)
            self.manager.rpc.ready.clear()
            self.start(conversa=chat, pergunta='Complemento técnico sintético.')
            esperar(lambda: (len(self.manager.contexts[chat]['meta']['rodadas']) == 2 and self.manager.contexts[chat]['meta'].get('turn_id'))
                    or terminou(self.manager.contexts[chat]['meta']), PRAZO_DA_PREPARACAO_S)
            self.manager.cancelar(chat)
            aguardar_fim(self.manager, chat)
        self.assertEqual({len(json.loads(g)['rodadas']) for g in gravadas}, {0, 1, 2}, 'todas as fases foram gravadas')
        item = lixeira.adicionar(self.root, 'caso', 'alpha', 'Alpha')
        caminho = self.root / f'conversas/{chat}/conversa.json'
        for conteudo in sorted(set(gravadas)):
            caminho.write_bytes(conteudo)
            self.assertEqual(apagamento.alcance(self.root, item['id'])['conversas'], [chat])


if __name__ == '__main__':
    unittest.main()
