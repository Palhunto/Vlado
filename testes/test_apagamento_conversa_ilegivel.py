"""Contenção da P71 (a): o apagamento que encontra uma conversa que não se lê é recusado, sem apagar, mover nem registrar nada.

A Mesa lia as conversas com glob e pulava a que não abria: com A e B usando R002, apagar A com a B ilegível levava a R002 da
B; e apagar a apuração deixava a B no disco. Sem ler não se sabe de que apuração a conversa é: recusa em todas.
A exceção (``FechoTest``): a conversa danificada por uma queda, de que a cópia de fecho ou o índice por apuração dizem a
apuração. Dados sintéticos; sem rede."""
import builtins
import contextlib
import errno
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
from agente_fluxo_fixture import aguardar_fim, completar, encerrar_gerenciador, esperar, esperar_primeiro_turno  # noqa: E402
from comum import copia_de_fecho, escrever_json, ler_json  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
import test_codex_integracao as fixture  # noqa: E402
import apagamento  # noqa: E402
import backup  # noqa: E402
import codex_apuracao  # noqa: E402
import erros  # noqa: E402
import lixeira  # noqa: E402

A, B = 'a' * 32, 'b' * 32
SEM_CONFERIR = ('WARNING:vlado.apagamento:Apagamento ou restauração recusados: não deu para conferir se há um apagamento pela '
                'metade ({}). Nada foi feito.')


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


@contextlib.contextmanager
def sem_permissao(alvo):
    """``alvo`` as POSIX gives it with mode 0 to who is not root, simulated at the calls of the system (EACCES): a folder
    cannot be listed, and nothing inside it can be seen or opened, though the folder itself is seen; a file is seen and
    cannot be opened. For where the real permission is not to be had (Windows, root). Only reading and looking up."""
    alvo = Path(alvo)
    pasta = alvo.is_dir()

    def negado(caminho, a_propria):
        try:
            caminho = Path(os.fspath(caminho))
        except TypeError:  # a descriptor
            return False
        return (alvo in caminho.parents) if pasta and not a_propria else (caminho == alvo or pasta and alvo in caminho.parents)

    def negando(real, a_propria, falso=False):
        def troca(caminho, *args, **kwargs):
            if negado(caminho, a_propria):
                if falso:
                    return False
                raise PermissionError(errno.EACCES, 'Permission denied', str(caminho))
            return real(caminho, *args, **kwargs)
        return troca
    with contextlib.ExitStack() as pilha:
        if pasta:
            for nome in ('scandir', 'listdir'):  # the folder itself is not listed
                pilha.enter_context(mock.patch.object(os, nome, negando(getattr(os, nome), True)))
            for nome in ('stat', 'lstat'):  # and what is inside is not seen
                pilha.enter_context(mock.patch.object(os, nome, negando(getattr(os, nome), False)))
            for nome in ('exists', 'lexists', 'isdir', 'isfile'):  # these answer False to any error
                pilha.enter_context(mock.patch.object(os.path, nome, negando(getattr(os.path, nome), False, falso=True)))
        for modulo in (builtins, io, os):  # a file is opened by none of them: the target itself, or one inside it
            pilha.enter_context(mock.patch.object(modulo, 'open', negando(modulo.open, not pasta)))
        yield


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

    def sem_permissao_para(self):
        """What the system may refuse: B's file, B's folder, and the whole conversas/."""
        return self.root / f'conversas/{B}/conversa.json', self.root / f'conversas/{B}', self.root / 'conversas'

    def recusa_sem_permissao(self, alvo):
        """The deletion of the conversation A while the system refuses ``alvo``. B's file or B's folder: a conversation
        that is not read (``ConversaIlegivel``, and the log says which). The whole conversas/: refused before that, by
        the check of the deletions left halfway, which looks at conversas/.apagando and comes first because a new
        manifest would overwrite the one the next start needs. Its sentence is the true one there (a failure to read the
        server's files, nothing done, try again, tell whoever operates): no conversation is to be recovered or moved out.
        Whoever operates finds one line for it in the log, by the kind of the error and with no path."""
        with self.assertLogs('vlado.apagamento', 'WARNING') as registro, self.assertRaises(ValueError) as recusa:
            apagamento.apagar(self.root, self.itens['conversa']['id'], self.tokens['conversa'], quem='admin')
        if alvo.name == 'conversas':
            self.assertNotIsInstance(recusa.exception, apagamento.ConversaIlegivel)
            self.assertEqual(str(recusa.exception), apagamento.LEITURA_FALHOU)
            self.linha_sem_conferir(registro.output)
        else:
            self.assertIsInstance(recusa.exception, apagamento.ConversaIlegivel)

    def linha_sem_conferir(self, saida, erro='PermissionError (EACCES)'):
        """The line of the check that could not be made: once, and nothing in the log says where the data is."""
        self.assertEqual(saida.count(SEM_CONFERIR.format(erro)), 1, saida)
        for linha in saida:
            for proibido in (str(self.root), self.root.name, 'Permission denied', A, B):
                self.assertNotIn(proibido, linha)

    def test_permissao_negada_de_verdade(self):
        if os.name == 'nt' or os.geteuid() == 0:
            self.skipTest('Permissões POSIX, sem ser root.')
        for alvo in self.sem_permissao_para():
            with self.subTest(alvo=alvo.name):
                antes = self.tudo()
                modo = alvo.stat().st_mode
                alvo.chmod(0)
                try:
                    self.recusa_sem_permissao(alvo)
                finally:
                    alvo.chmod(modo)
                self.assertEqual(self.tudo(), antes)

    def test_permissao_negada_simulada(self):
        # The same three, where the real permission is not to be had: this is the one that runs on Windows and as root.
        for alvo in self.sem_permissao_para():
            with self.subTest(alvo=alvo.name):
                antes = self.tudo()
                with sem_permissao(alvo):
                    self.recusa_sem_permissao(alvo)
                self.assertEqual(self.tudo(), antes)

    def test_a_restauracao_recusada_por_nao_conferir_deixa_a_mesma_linha_e_a_lista_nao(self):
        antes = self.tudo()
        with sem_permissao(self.root / 'conversas'):
            with self.assertLogs('vlado.apagamento', 'WARNING') as registro, self.assertRaises(ValueError) as recusa:
                lixeira.restaurar(self.root, self.itens['caso']['id'])
            self.assertEqual(str(recusa.exception), apagamento.LEITURA_FALHOU)
            self.assertEqual(registro.output, [SEM_CONFERIR.format('PermissionError (EACCES)')], 'uma linha, e só ela')
            # What the lists ask at every reading says "pending" and writes nothing: the line is of the request refused.
            with self.assertNoLogs('vlado.apagamento', 'WARNING'):
                self.assertTrue(apagamento.pendente(self.root, self.itens['conversa']))
                self.assertTrue(apagamento.marcar_pendentes(self.root, [self.itens['conversa']])[0]['apagamento_pendente'])
        self.assertEqual(self.tudo(), antes)
        self.assertTrue(lixeira.restaurar(self.root, self.itens['caso']['id'])['restaurado_em_utc'], 'com a pasta de volta, restaura')

    def test_o_guia_de_quem_opera_explica_a_linha_e_a_recusa(self):
        # R1 of the Coruja on 8efb1eb4: the guide had neither the line nor the refusal's sentence.
        guia = ' '.join((TESTES.parent / 'deploy/MONITORAMENTO.md').read_text(encoding='utf-8').split())
        (item,) = [parte for parte in guia.split(' - **') if parte.startswith('Recusa por não conseguir conferir')]
        linha = SEM_CONFERIR.split(':', 2)[2].format('PermissionError (EACCES)')
        for frase in ('`' + linha + '`', '"' + apagamento.LEITURA_FALHOU + '"', 'grep "não deu para conferir"',
                      '**Nada foi apagado, movido nem restaurado**', '**O que conferir:**', 'a permissão e o dono',
                      'o disco e o volume montado', 'não traz caminho nem id', 'uma por pedido'):
            self.assertEqual(item.count(frase), 1, frase)
        self.assertIn('não deu para conferir', linha)  # what the guide's search looks for is in the line

    def test_a_linha_diz_o_tipo_do_erro_e_o_errno_quando_ha_e_nunca_o_texto_dele(self):
        erros_e_linhas = ((OSError(errno.EIO, 'Input/output error', str(self.root / 'conversas')), 'OSError (EIO)'),
                          (OSError('sem número, em ' + str(self.root)), 'OSError'),
                          (KeyError(A), 'KeyError'), (ValueError(f'conversas/{B}'), 'ValueError'), (TypeError(B), 'TypeError'))
        for erro, linha in erros_e_linhas:
            with self.subTest(linha=linha), mock.patch.object(apagamento, '_interrompidos', side_effect=erro):
                with self.assertLogs('vlado.apagamento', 'WARNING') as registro, self.assertRaises(ValueError) as recusa:
                    apagamento.conferir_sem_pendencia(self.root, self.itens['conversa'])
                self.assertEqual(str(recusa.exception), apagamento.LEITURA_FALHOU)
                self.assertEqual(len(registro.output), 1)
                self.linha_sem_conferir(registro.output, linha)

    def test_o_codigo_tem_ingles(self):
        self.assertIn('    conversa_ilegivel: "', (TESTES.parent / 'interface/i18n_en.js').read_text(encoding='utf-8'))


class FechoTest(Base):
    """O apagamento lê a conversa danificada pelo que a Mesa guarda à parte dela (J1 da Coruja na 896375d). Depois de uma queda
    de energia com perguntas em curso, cada conversa zerada recusava o apagamento de qualquer apuração até alguém abri-la; e,
    com a que não tem cópia de fecho, para sempre. A cópia de fecho, ou o índice por apuração, dizem de qual apuração ela é:
    a de outra apuração não impede nada (a), a da mesma sai com a apuração inteira (b) e ainda recusa a conversa e a rodada
    (c, P71 (a)); sem cópia que diga, vale o índice (d). Leitura pura: nada é regravado."""
    C = 'c' * 32
    # What the Mesa itself reads from the closing copy (codex_apuracao.ler_conversa): what is not JSON, or does not say its id.
    DANOS = (b'', b'\0' * 80, b' \n', b'{', b'{"id": "', b'\xff\xfe', b'[]', b'null', b'"texto"', b'3', b'{}', b'{"caso": null}',
             b'{"caso": 3, "id": "x"}')

    def fecho(self, identificador, caso='alpha', rodadas=(), **mudanca):
        """The closing copy, as the Mesa writes it: the whole conversa.json of the last closing point."""
        copia = copia_de_fecho(self.root / f'conversas/{identificador}/conversa.json')
        escrever_json(copia, {'id': identificador, 'caso': caso, 'titulo': 'Sintética', 'rodadas': list(rodadas), **mudanca})
        return copia

    def marca(self, identificador, caso='alpha'):
        """The mark the Mesa makes in the index by case when the conversation is created: an empty file."""
        marca = self.root / 'conversas' / apagamento.INDICE_POR_CASO / caso / identificador
        marca.parent.mkdir(parents=True, exist_ok=True)
        marca.touch()
        return marca

    def danificar(self, identificador, conteudo=b'\0' * 80):
        (self.root / f'conversas/{identificador}/conversa.json').write_bytes(conteudo)

    def da(self, identificador):
        """The files of one conversation, and its marks: what a pure reading leaves as it was."""
        return {nome: conteudo for nome, conteudo in self.tudo().items() if identificador in nome}

    def assert_recusa_como_antes(self, tipos=('rodada', 'conversa', 'caso')):
        for tipo in tipos:
            with self.subTest(tipo=tipo):
                antes = self.tudo()
                with self.assertLogs('vlado.apagamento', 'WARNING'):
                    with self.assertRaises(apagamento.ConversaIlegivel) as recusa:
                        apagamento.alcance(self.root, self.itens[tipo]['id'])
                    with self.assertRaises(apagamento.ConversaIlegivel):
                        apagamento.apagar(self.root, self.itens[tipo]['id'], self.tokens[tipo], quem='admin')
                self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'conversa_ilegivel')
                self.assertEqual(recusa.exception.conversas, [], 'de quem é não se sabe: nenhum id para a tela')
                self.assertEqual(self.tudo(), antes, 'nada apagado, movido nem regravado')

    def test_a_danificada_de_outra_apuracao_pela_copia_de_fecho_nao_recusa_mais(self):
        self.conversa(self.C, ['R001'], caso='beta')
        self.fecho(self.C, 'beta', ['R001'])
        for dano in self.DANOS:
            self.danificar(self.C, dano)
            antes = self.tudo()
            for tipo, item in self.itens.items():
                with self.subTest(dano=dano[:24], tipo=tipo), self.assertNoLogs('vlado.apagamento', 'WARNING'):
                    self.assertEqual(apagamento.alcance(self.root, item['id'])['confirmacao'], self.tokens[tipo])
            self.assertEqual(self.tudo(), antes, 'leitura pura: nada regravado nem renomeado')
        # ...and the deletion goes on as with every conversation readable: what another one uses is preserved
        da_outra = self.da(self.C)
        apagamento.apagar(self.root, self.itens['conversa']['id'], self.tokens['conversa'], quem='admin')
        self.assertFalse((self.root / 'execucoes/alpha/R001').exists())
        self.assertTrue((self.root / 'execucoes/alpha/R002/sintetico.txt').exists())
        self.assertEqual(self.da(self.C), da_outra, 'a danificada da outra apuração fica como estava')

    def test_sem_copia_de_fecho_o_indice_por_apuracao_diz_de_qual_e(self):
        self.conversa(self.C, ['R001'], caso='beta')
        marca = self.marca(self.C, 'beta')
        (marca.parent.parent / '.completo').touch()  # the Mesa's own mark in that folder: not a case
        for dano in self.DANOS:
            self.danificar(self.C, dano)
            antes = self.tudo()
            for tipo, item in self.itens.items():
                with self.subTest(dano=dano[:24], tipo=tipo), self.assertNoLogs('vlado.apagamento', 'WARNING'):
                    self.assertEqual(apagamento.alcance(self.root, item['id'])['confirmacao'], self.tokens[tipo])
            self.assertEqual(self.tudo(), antes)
        marca.unlink()  # nobody says whose it is: refused as before, by the same sentence
        self.assert_recusa_como_antes()

    def sai_com_a_apuracao(self, fonte):
        self.fecho(B, rodadas=['R003']) if fonte == 'fecho' else self.marca(B)
        self.danificar(B)
        alcance = apagamento.alcance(self.root, self.itens['caso']['id'])
        self.assertEqual(alcance['conversas'], [A, B])
        self.assertIn(f'conversas/{B}', alcance['raizes'])
        self.assertEqual(alcance['_danificadas'], {B: fonte})
        self.assertNotIn('_danificadas', apagamento.alcance_publico(self.root, self.itens['caso']['id']))
        with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
            apagamento.apagar(self.root, self.itens['caso']['id'], alcance['confirmacao'], quem='admin')
        self.assertEqual([linha.split(':', 2)[2].strip() for linha in aviso.output], [
            f"Apagamento definitivo {self.itens['caso']['id']}: a conversa {B} não se lia e saiu com a apuração inteira (é dela "
            f'pelo {fonte}).'])
        for resto in ('casos/alpha', 'execucoes/alpha', f'conversas/{A}', f'conversas/{B}'):
            self.assertFalse((self.root / resto).exists(), resto)
        registro = json.loads((self.root / apagamento.REGISTRO_APAGAMENTOS).read_text(encoding='utf-8').splitlines()[-1])
        self.assertEqual(registro['conversas'], [A, B], 'o registro do apagamento diz as duas')

    def test_a_danificada_da_mesma_apuracao_sai_com_a_apuracao_inteira_pela_copia_de_fecho(self):
        self.sai_com_a_apuracao('fecho')

    def test_a_danificada_da_mesma_apuracao_sai_com_a_apuracao_inteira_pelo_indice(self):
        self.sai_com_a_apuracao('índice')

    def test_a_danificada_da_mesma_apuracao_ainda_recusa_a_conversa_e_a_rodada(self):
        """P71 (a): quais rodadas ela usa está no arquivo que não se lê. A cópia pode estar um ponto atrás: aqui ela diz só
        R003, e a conversa usa também a R002, que sairia com a conversa A se a lista da cópia valesse."""
        copia = self.fecho(B, rodadas=['R003'])
        for fonte in ('fecho', 'índice'):
            if fonte == 'índice':
                copia.unlink()
                self.marca(B)
            for dano in (b'', b'\0' * 80, b'{'):
                self.danificar(B, dano)
                for tipo in ('conversa', 'rodada'):
                    with self.subTest(fonte=fonte, dano=dano[:8], tipo=tipo):
                        antes = self.tudo()
                        with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                            with self.assertRaises(apagamento.ConversaIlegivel) as recusa:
                                apagamento.alcance(self.root, self.itens[tipo]['id'])
                            with self.assertRaises(apagamento.ConversaIlegivel):
                                apagamento.apagar(self.root, self.itens[tipo]['id'], self.tokens[tipo], quem='admin')
                        self.assertEqual(str(recusa.exception), apagamento.POR_RECUPERAR)
                        self.assertEqual(erros.codigo_de(str(recusa.exception)), ('conversa_por_recuperar', {}))
                        self.assertEqual(self.tudo(), antes, 'nada apagado, movido nem regravado')
                        self.assertTrue((self.root / 'execucoes/alpha/R002/sintetico.txt').exists())
                        self.assertNotIn(B, str(recusa.exception), 'a frase não diz qual é')
                        self.assertEqual(recusa.exception.conversas, [B], 'o id vai à parte, para a tela')
                        self.assertIn(f'conversas/{B} (pelo {fonte}) não se lê (é desta apuração, e as rodadas que usa não se '
                                      'sabem)', '\n'.join(aviso.output))

    def test_a_recusa_nomeia_no_registro_ate_tres_e_conta_o_resto(self):
        outras = [letra * 32 for letra in 'cdef']
        for conversa in outras:
            self.conversa(conversa, [])
            self.fecho(conversa)
            self.danificar(conversa)
        with self.assertLogs('vlado.apagamento', 'WARNING') as aviso, self.assertRaises(apagamento.ConversaIlegivel) as recusa:
            apagamento.alcance(self.root, self.itens['rodada']['id'])
        self.assertEqual(recusa.exception.conversas, outras[:apagamento.NOMEADOS], 'para a tela, as mesmas que o registro nomeia')
        linha, = aviso.output
        self.assertIn(', '.join(f'conversas/{c} (pelo fecho)' for c in outras[:apagamento.NOMEADOS]) + ' e mais 1 não se lê', linha)
        self.assertNotIn(outras[-1], linha)

    def test_pela_mesa_a_recusa_leva_os_ids_das_conversas_desta_apuracao_e_nenhum_caminho(self):
        """Pedido da Lume sobre a 2340b95, decidido pelo Maestro: a tela diz qual conversa abrir. A resposta 400 das duas rotas
        leva ``conversas``, os ids das conversas DESTA apuração que não se leem (até ``NOMEADOS``). A de outra apuração não
        entra, e nada na resposta traz caminho nem de onde se soube (cópia ou índice): isso segue só no registro do servidor."""
        import http.client
        from interface_pesquisa import Servidor
        desta = [letra * 32 for letra in 'cdef']
        for conversa in desta:
            self.conversa(conversa, [])
            self.fecho(conversa)
            self.danificar(conversa)
        outra = '9' * 32
        self.conversa(outra, [], caso='beta')
        self.fecho(outra, 'beta')
        self.danificar(outra)
        servidor = Servidor(('127.0.0.1', 0), self.root)
        thread = threading.Thread(target=servidor.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (servidor.shutdown(), servidor.server_close(), thread.join(3)))

        def post(operacao, dados):
            con = http.client.HTTPConnection('127.0.0.1', servidor.server_port, timeout=60)
            try:
                con.request('POST', '/api/' + operacao, json.dumps(dados),
                            {'Content-Type': 'application/json', 'Origin': servidor.origin, 'X-Session-Token': servidor.token})
                resposta = con.getresponse()
                return resposta.status, json.loads(resposta.read() or b'{}')
            finally:
                con.close()
        item = self.itens['rodada']
        pedidos = (('lixeira-alcance', {'item': item['id']}),
                   ('lixeira-apagar', {'item': item['id'], 'confirmacao': self.tokens['rodada'], 'nome': item['titulo']}))
        for operacao, dados in pedidos:
            with self.subTest(operacao=operacao):
                antes = self.tudo()
                with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                    status, recusa = post(operacao, dados)
                self.assertEqual((status, recusa.get('codigo'), recusa.get('erro')),
                                 (400, 'conversa_por_recuperar', apagamento.POR_RECUPERAR))
                self.assertEqual(recusa['conversas'], desta[:apagamento.NOMEADOS])
                self.assertEqual(set(recusa), {'estado', 'erro', 'codigo', 'conversas'})
                texto = json.dumps(recusa, ensure_ascii=False)
                for proibido in (outra, desta[-1], 'conversas/', str(self.root), self.root.as_posix(), self.root.name, 'fecho',
                                 'índice', apagamento.INDICE_POR_CASO):
                    self.assertNotIn(proibido, texto)
                # the server's log goes on as it was: the path, and how each one was told
                self.assertIn(', '.join(f'conversas/{c} (pelo fecho)' for c in desta[:apagamento.NOMEADOS]) + ' e mais 1 não se lê',
                              '\n'.join(aviso.output))
                self.assertEqual(self.tudo(), antes, 'nada apagado, movido nem regravado')
        # The one nobody can say whose it is: the refusal of before, and no id in the answer (it may be of another newsroom)
        self.conversa('8' * 32, [], caso='beta')
        self.danificar('8' * 32)
        for operacao, dados in pedidos:
            with self.subTest(operacao=operacao, de_quem='ninguém sabe'):
                with self.assertLogs('vlado.apagamento', 'WARNING'):
                    status, recusa = post(operacao, dados)
                self.assertEqual((status, recusa.get('codigo')), (400, 'conversa_ilegivel'))
                self.assertEqual(set(recusa), {'estado', 'erro', 'codigo'})
                self.assertNotIn('8' * 32, json.dumps(recusa, ensure_ascii=False))

    def test_a_que_nao_se_consegue_ler_recusa_como_antes_mesmo_com_copia_e_indice(self):
        """Não ler (arquivo em uso, disco) não é dano: o arquivo pode abrir daqui a pouco, e a recusa manda tentar de novo."""
        self.conversa(self.C, ['R001'], caso='beta')
        for conversa, caso in ((B, 'alpha'), (self.C, 'beta')):
            self.fecho(conversa, caso)
            self.marca(conversa, caso)
        self.tokens = {tipo: apagamento.alcance(self.root, item['id'])['confirmacao'] for tipo, item in self.itens.items()}
        for conversa in (B, self.C):
            for erro in (PermissionError(13, 'Permission denied'), OSError(5, 'Input/output error'),
                         FileNotFoundError(2, 'No such file'), NotADirectoryError(20, 'Not a directory')):
                with self.subTest(conversa=conversa[0], erro=type(erro).__name__):
                    with self.lendo(erro, self.root / f'conversas/{conversa}/conversa.json'):
                        self.assert_recusa_como_antes()

    def test_o_arquivo_que_a_mesa_tem_por_bom_nao_e_lido_da_copia(self):
        """Com o próprio id, a Mesa abre o arquivo como está e nunca lê a cópia: abrir não recupera nada. Rodadas ou apuração
        fora do formato não são o que uma queda deixa, e a recusa é a de antes."""
        self.conversa(self.C, ['R001'], caso='beta')
        for conversa, caso in ((B, 'alpha'), (self.C, 'beta')):
            self.fecho(conversa, caso)
            self.marca(conversa, caso)
            caminho = self.root / f'conversas/{conversa}/conversa.json'
            bom = caminho.read_bytes()
            for mudanca in ({'rodadas': 3}, {'rodadas': ['r002']}, {'rodadas': None}, {'rodadas': 'R002'}, {'caso': 'ALPHA'},
                            {'caso': 3}, {'caso': None}):
                with self.subTest(conversa=conversa[0], mudanca=mudanca):
                    escrever_json(caminho, {'id': conversa, 'caso': caso, 'titulo': 'Sintética', 'rodadas': ['R002'], **mudanca})
                    self.assert_recusa_como_antes(('rodada', 'conversa', 'caso') if 'rodadas' in mudanca else ('caso',))
            with self.subTest(conversa=conversa[0], mudanca='sem rodadas'):
                escrever_json(caminho, {'id': conversa, 'caso': caso})
                self.assert_recusa_como_antes(('caso',))
            caminho.write_bytes(bom)

    def test_a_copia_que_nao_diz_de_quem_e_nao_vale_e_o_indice_responde(self):
        self.conversa(self.C, ['R001'], caso='beta')
        self.danificar(self.C)
        copia = copia_de_fecho(self.root / f'conversas/{self.C}/conversa.json')
        ruins = [b'', b'\0' * 40, b'{', b'\xff\xfe', b'[]', b'null', b'3', b'{}'] + [json.dumps(c).encode() for c in (
            {'id': A, 'caso': 'beta', 'rodadas': []}, {'id': self.C}, {'id': self.C, 'caso': 'BETA!'}, {'id': self.C, 'caso': 3},
            {'id': self.C, 'caso': None}, {'id': self.C, 'caso': ['beta']}, {'caso': 'beta'}, [self.C, 'beta'])]
        for conteudo in ruins:
            copia.write_bytes(conteudo)
            with self.subTest('sem índice', copia=conteudo[:48]):
                self.assert_recusa_como_antes(('caso',) if conteudo != ruins[0] else ('rodada', 'conversa', 'caso'))
        self.marca(self.C, 'beta')
        for conteudo in ruins:
            copia.write_bytes(conteudo)
            with self.subTest('com índice', copia=conteudo[:48]), self.assertNoLogs('vlado.apagamento', 'WARNING'):
                self.assertEqual(apagamento.alcance(self.root, self.itens['caso']['id'])['confirmacao'], self.tokens['caso'])
        # ...and the copy that cannot be read at all (in use, a bad disk): the index answers too
        escrever_json(copia, {'id': self.C, 'caso': 'alpha', 'rodadas': []})
        for erro in (PermissionError(13, 'Permission denied'), OSError(5, 'Input/output error'), RecursionError()):
            with self.subTest(erro=type(erro).__name__), self.lendo(erro, copia):
                self.assertEqual(apagamento.alcance(self.root, self.itens['caso']['id'])['confirmacao'], self.tokens['caso'])

    def test_a_copia_de_fecho_vale_antes_do_indice(self):
        """Como na Mesa, que lê a conversa da cópia e não olha o índice: a apuração é a que a cópia diz."""
        self.conversa(self.C, [], caso='beta')
        self.danificar(self.C)
        copia = self.fecho(self.C, 'beta')
        self.marca(self.C, 'alpha')
        self.assertEqual(apagamento.alcance(self.root, self.itens['conversa']['id'])['confirmacao'], self.tokens['conversa'])
        escrever_json(copia, {'id': self.C, 'caso': 'alpha', 'rodadas': []})
        (self.root / 'conversas' / apagamento.INDICE_POR_CASO / 'alpha' / self.C).unlink()
        self.marca(self.C, 'beta')
        with self.assertLogs('vlado.apagamento', 'WARNING') as aviso, self.assertRaises(apagamento.ConversaIlegivel) as recusa:
            apagamento.alcance(self.root, self.itens['conversa']['id'])
        self.assertEqual(str(recusa.exception), apagamento.POR_RECUPERAR)
        self.assertIn(f'conversas/{self.C} (pelo fecho)', '\n'.join(aviso.output))

    def test_o_indice_que_diz_duas_apuracoes_ou_nao_se_ve_nao_diz_nada(self):
        self.conversa(self.C, ['R001'], caso='beta')
        self.danificar(self.C)
        marca, outra = self.marca(self.C, 'beta'), self.marca(self.C, 'gama')
        indice = (self.root / 'conversas' / apagamento.INDICE_POR_CASO).resolve()
        with self.subTest('duas apurações'):
            self.assert_recusa_como_antes()
        outra.unlink()
        self.assertEqual(apagamento.alcance(self.root, self.itens['caso']['id'])['confirmacao'], self.tokens['caso'])  # control
        with self.subTest('uma pasta com o nome da conversa não é marca'):
            marca.unlink()
            marca.mkdir()
            self.assert_recusa_como_antes()
            marca.rmdir()
            marca.touch()
        with self.subTest('a marca em pasta que não tem nome de apuração'):
            marca.unlink()
            fora = indice / 'BETA!' / self.C
            fora.parent.mkdir()
            fora.touch()
            self.assert_recusa_como_antes()
            fora.unlink()
            fora.parent.rmdir()
            marca.touch()
        scandir, lstat = os.scandir, os.lstat

        def sem_listar(caminho='.'):
            if Path(caminho) == indice:
                raise PermissionError(13, 'Permission denied')
            return scandir(caminho)

        def sem_ver(caminho, *a, **k):
            if Path(caminho) == indice / 'beta' / self.C:
                raise PermissionError(13, 'Permission denied')
            return lstat(caminho, *a, **k)
        for nome, remendo in (('o índice que não se lista', mock.patch.object(apagamento.os, 'scandir', sem_listar)),
                              ('a marca que não se vê', mock.patch.object(apagamento.os, 'lstat', sem_ver))):
            for tipo, item in self.itens.items():
                with self.subTest(nome, tipo=tipo), self.assertLogs('vlado.apagamento', 'WARNING'):
                    with remendo, self.assertRaises(apagamento.ConversaIlegivel) as recusa:
                        apagamento.alcance(self.root, item['id'])
                    self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'conversa_ilegivel')
        self.assertEqual(apagamento.alcance(self.root, self.itens['caso']['id'])['confirmacao'], self.tokens['caso'])  # control

    def test_a_pasta_que_nao_tem_nome_de_conversa_nao_e_lida_da_copia(self):
        pasta = self.root / 'conversas/solta'
        pasta.mkdir()
        (pasta / 'conversa.json').write_bytes(b'')
        escrever_json(pasta / 'conversa.fecho.json', {'id': 'solta', 'caso': 'beta', 'rodadas': []})
        self.marca('solta', 'beta')
        self.assert_recusa_como_antes()

    def test_os_nomes_sao_os_da_mesa_e_a_recusa_nova_tem_codigo_e_ingles(self):
        self.assertEqual(apagamento.INDICE_POR_CASO, codex_apuracao.INDICE_POR_CASO)
        self.assertEqual(copia_de_fecho(Path('conversas/x/conversa.json')).name, 'conversa.fecho.json')
        self.assertEqual(erros.codigo_de(apagamento.POR_RECUPERAR), ('conversa_por_recuperar', {}))
        ingles = (TESTES.parent / 'interface/i18n_en.js').read_text(encoding='utf-8')
        self.assertEqual(ingles.count('    conversa_por_recuperar: "Nothing was deleted: a conversation in this investigation '), 1)
        # each refusal its own code: the old sentence is not taken for the new one, nor the other way round
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            antiga = str(apagamento.ConversaIlegivel('conversas/x', 'sintético'))
        self.assertEqual(erros.codigo_de(antiga)[0], 'conversa_ilegivel')
        self.assertNotEqual(antiga, apagamento.POR_RECUPERAR)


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
            esperar_primeiro_turno(self.manager, chat)
            completar(self.manager, chat)
            self.manager.rpc.ready.clear()
            self.start(conversa=chat, pergunta='Complemento técnico sintético.')
            esperar_primeiro_turno(self.manager, chat, lambda ctx: len(ctx['meta']['rodadas']) == 2 and ctx['meta'].get('turn_id'))
            self.manager.cancelar(chat)
            aguardar_fim(self.manager, chat)
        self.assertEqual({len(json.loads(g)['rodadas']) for g in gravadas}, {0, 1, 2}, 'todas as fases foram gravadas')
        item = lixeira.adicionar(self.root, 'caso', 'alpha', 'Alpha')
        caminho = self.root / f'conversas/{chat}/conversa.json'
        for conteudo in sorted(set(gravadas)):
            caminho.write_bytes(conteudo)
            self.assertEqual(apagamento.alcance(self.root, item['id'])['conversas'], [chat])

    def nova_mesa(self):
        """The Mesa started again, with nothing in memory: what follows a power loss."""
        mesa = codex_apuracao.Conversas(self.root, fixture.FakeServer)
        self.addCleanup(encerrar_gerenciador, mesa)
        return mesa

    def test_a_zerada_que_a_mesa_gravou_e_dita_pela_copia_e_pela_marca_dela_e_abrir_a_recupera(self):
        """Com a Mesa de verdade: a cópia de fecho e a marca do índice são as que ela grava. A recusa promete que abrir a
        conversa a recupera, e é o que acontece. Sem a cópia, vale a marca feita quando a conversa foi criada, e essa ninguém
        recupera abrindo: sai com a apuração inteira, ou pelo roteiro de quem opera."""
        chat = self.start()
        completar(self.manager, chat)
        caminho = self.root / f'conversas/{chat}/conversa.json'
        copia, marca = copia_de_fecho(caminho), self.root / 'conversas' / apagamento.INDICE_POR_CASO / 'alpha' / chat
        esperar(lambda: copia.is_file() and copia.read_bytes() == caminho.read_bytes(),
                mensagem='A cópia de fecho do fim da execução não chegou.')
        self.assertTrue(marca.is_file(), 'a Mesa marca a conversa no índice ao criá-la')
        rodada = self.root / 'execucoes/alpha/R900'
        rodada.mkdir(parents=True)
        (rodada / 'sintetico.txt').write_text('R900', encoding='utf-8')
        solta = lixeira.adicionar(self.root, 'rodada', 'alpha', 'Rodada', rodada='R900')
        de_beta = lixeira.adicionar(self.root, 'caso', 'beta', 'Beta')
        self.assertEqual(apagamento.alcance(self.root, solta['id'])['rodadas'], ['R900'])  # control: everything reads
        zerada = b'\0' * caminho.stat().st_size
        caminho.write_bytes(zerada)  # what a power loss leaves of a file written without fsync

        def recusada(fonte):
            with self.assertLogs('vlado.apagamento', 'WARNING') as aviso, self.assertRaises(apagamento.ConversaIlegivel) as recusa:
                apagamento.alcance(self.root, solta['id'])
            self.assertEqual(str(recusa.exception), apagamento.POR_RECUPERAR)
            self.assertIn(f'conversas/{chat} (pelo {fonte})', '\n'.join(aviso.output))
            # (a): for another case it stops nothing
            self.assertEqual(apagamento.alcance(self.root, de_beta['id'])['conversas'], [])
        recusada('fecho')
        self.assertEqual(caminho.read_bytes(), zerada, 'leitura pura: a conversa segue como a queda a deixou')
        self.nova_mesa().eventos(chat)  # someone opens it: the Mesa writes it back from the closing copy
        self.assertEqual(ler_json(caminho)['id'], chat)
        self.assertEqual(apagamento.alcance(self.root, solta['id'])['rodadas'], ['R900'], 'o que a recusa prometeu')
        caminho.write_bytes(b'')  # another power loss, and this time there is no closing copy
        copia.unlink()
        recusada('índice')
        with self.assertRaisesRegex(ValueError, 'não tem um ponto salvo'):
            self.nova_mesa().eventos(chat)  # nobody recovers this one by opening it
        inteira = lixeira.adicionar(self.root, 'caso', 'alpha', 'Alpha')
        alcance = apagamento.alcance(self.root, inteira['id'])
        self.assertEqual((alcance['conversas'], alcance['_danificadas']), ([chat], {chat: 'índice'}))
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            apagamento.apagar(self.root, inteira['id'], alcance['confirmacao'], quem='admin')
        self.assertFalse(caminho.parent.exists(), 'a conversa saiu com a apuração')
        self.assertFalse(marca.parent.exists(), 'a marca do índice sai com a apuração inteira, e a pasta com o nome dela')

    CONTA = '0123456789abcdef'  # synthetic

    def secao_do_guia(self):
        """The section of deploy/BACKUP.md for the conversation a power loss left with no way back, in one line."""
        guia = ' '.join((TESTES.parent / 'deploy/BACKUP.md').read_text(encoding='utf-8').split())
        _, achou, resto = guia.partition('## Conversa danificada por uma queda e sem ponto salvo: como tirá-la do caminho ')
        self.assertTrue(achou, 'a seção do guia')
        return resto.split(' ## ')[0]

    def conversa_fechada(self):
        """A conversation the Mesa made, with one round, at rest: ``(id, conversa.json, its closing copy, the round)``."""
        chat = self.start()
        completar(self.manager, chat)
        caminho = self.root / f'conversas/{chat}/conversa.json'
        copia = copia_de_fecho(caminho)
        esperar(lambda: copia.is_file() and copia.read_bytes() == caminho.read_bytes(),
                mensagem='A cópia de fecho do fim da execução não chegou.')
        rodada, = ler_json(caminho)['rodadas']
        return chat, caminho, copia, rodada

    def mover_para_fora(self, chat):
        """Step 4 of the guide: the whole folder out of the data folders, moved and never deleted."""
        fora = Path(tempfile.mkdtemp(prefix='vlado-fora-'))
        self.addCleanup(shutil.rmtree, fora, True)
        movida = fora / f'conversa-danificada-{chat}'
        shutil.move(str(self.root / 'conversas' / chat), str(movida))
        return movida

    def test_o_roteiro_do_guia_tira_do_caminho_a_danificada_sem_copia_de_fecho(self):
        """deploy/BACKUP.md: o que o guia diz que se lê enquanto a pasta da conversa está em conversas/, com as frases da
        Mesa, e o que ele manda fazer (mover a pasta inteira para fora, sem apagar, e deixar a marca do índice). Depois, a
        lixeira, o apagamento definitivo e a exportação voltam; as análises dela ficam avulsas; e a pasta movida não sai
        com o apagamento da apuração."""
        secao = self.secao_do_guia()
        chat, caminho, copia, rodada = self.conversa_fechada()
        marca = self.root / 'conversas' / apagamento.INDICE_POR_CASO / 'alpha' / chat
        solta = self.root / 'execucoes/alpha/R900'
        solta.mkdir(parents=True)
        (solta / 'sintetico.txt').write_text('R900', encoding='utf-8')
        da_solta = lixeira.adicionar(self.root, 'rodada', 'alpha', 'Rodada', rodada='R900')
        de_beta = lixeira.adicionar(self.root, 'caso', 'beta', 'Beta')
        caminho.write_bytes(b'\0' * caminho.stat().st_size)  # the power loss...
        copia.unlink()  # ...and no closing copy: the case of the guide
        mesa = self.nova_mesa()

        # How it is recognized: each sentence the guide quotes is the one the Mesa says
        with self.assertLogs('vlado.conversas', 'WARNING') as registro:
            listada, = mesa.listar('alpha')['conversas']
            self.assertEqual(mesa.listar('alpha', dono=self.CONTA)['conversas'], [], 'um convidado não a vê')
        self.assertEqual((listada['id'], listada['estado'], listada['titulo'], listada['rodadas']), (chat, 'danificada', None, []))
        self.assertIn(f'Conversa {chat} ilegível na lista', '\n'.join(registro.output))
        self.assertIn('`Conversa <id> ilegível na lista`', secao)
        with self.assertRaises(ValueError) as recusa:
            mesa.eventos(chat)
        self.assertIn(f'"{recusa.exception}"', secao)
        # a part of the case does not go to the trash; the whole case does, and that is the test of the way with no script
        for dados in ({'tipo': 'rodada', 'caso': 'alpha', 'rodada': rodada}, {'tipo': 'conversa', 'caso': 'alpha', 'conversa': chat}):
            with self.subTest(lixeira=dados['tipo']):
                with self.assertRaises(ValueError) as recusa:
                    mesa.gerenciar('excluir', dados)
                self.assertIn(f'"{recusa.exception}"', secao)
        with self.assertLogs('vlado.apagamento', 'WARNING') as registro, self.assertRaises(apagamento.ConversaIlegivel) as recusa:
            apagamento.alcance(self.root, da_solta['id'])
        self.assertEqual(str(recusa.exception), apagamento.POR_RECUPERAR)
        self.assertIn('"' + apagamento.POR_RECUPERAR.split(' (')[0] + '..."', secao)
        self.assertIn(f'Apagamento definitivo recusado: conversas/{chat}', '\n'.join(registro.output))
        self.assertIn('`Apagamento definitivo recusado: conversas/<id>`', secao)
        self.assertEqual(apagamento.alcance(self.root, de_beta['id'])['conversas'], [], 'o das outras apurações segue normal')
        with self.assertRaisesRegex(ValueError, 'Conversa ilegível'):
            codex_apuracao.itens_da_conta(self.root, self.CONTA, ['alpha'])
        self.assertEqual(backup._valida(caminho, caminho), 'JSON ilegível')
        tipo, = {tipo for padrao, tipo in backup._AVISOS_POR_TIPO if padrao.fullmatch(f'conversas/{chat}/conversa.json: JSON ilegível')}
        self.assertIn(f'"{tipo}"', secao)

        # Without the mark in the index nobody says whose it is: in no list, and every deletion of every case is refused
        marca.unlink()
        with self.assertLogs('vlado.conversas', 'WARNING'):
            self.assertEqual(mesa.listar('alpha')['conversas'], [])
        with self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaises(apagamento.ConversaIlegivel) as recusa:
            apagamento.alcance(self.root, de_beta['id'])
        self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'conversa_ilegivel')
        self.assertIn('"' + str(recusa.exception).split(', e sem')[0] + '..."', secao)
        marca.touch()

        # Steps 4 to 6: the folder out, the mark where it is, the Mesa up
        movida = self.mover_para_fora(chat)
        self.assertEqual(sorted(p.name for p in movida.iterdir()), ['conversa.json', 'eventos.jsonl', 'workspace'])
        self.assertTrue(marca.is_file())
        mesa = self.nova_mesa()
        self.assertEqual(mesa.listar('alpha')['conversas'], [])
        self.assertEqual(codex_apuracao.itens_da_conta(self.root, self.CONTA, ['alpha']), [])
        self.assertEqual(apagamento.alcance(self.root, da_solta['id'])['rodadas'], ['R900'])
        # its analyses stay in the case, loose, and the newsroom keeps or deletes them through the Mesa
        avulsa = mesa.gerenciar('excluir', {'tipo': 'rodada', 'caso': 'alpha', 'rodada': rodada})['item']
        alcance = apagamento.alcance(self.root, avulsa['id'])
        apagamento.apagar(self.root, avulsa['id'], alcance['confirmacao'], quem='admin')
        self.assertFalse((self.root / f'execucoes/alpha/{rodada}').exists())
        # the moved folder is out of the Mesa's reach: the deletion of the whole case does not take it
        inteira = mesa.gerenciar('excluir', {'tipo': 'caso', 'caso': 'alpha'})['item']
        alcance = apagamento.alcance(self.root, inteira['id'])
        self.assertEqual((alcance['conversas'], alcance['_danificadas']), ([], {}))
        apagamento.apagar(self.root, inteira['id'], alcance['confirmacao'], quem='admin')
        self.assertFalse((self.root / 'casos/alpha').exists())
        self.assertTrue((movida / 'eventos.jsonl').is_file(), 'apagar também a pasta movida é de quem opera, à mão')
        for frase in ('**Mover, e nunca apagar.**', '**Não mexa na marca do índice**', 'análises avulsas', copia.name,
                      '**apague também a pasta movida, à mão**', f'`conversas/{apagamento.INDICE_POR_CASO}/<apuração>/<id>`'):
            self.assertIn(frase, secao)
        # every support folder of conversas/ the section names is the Mesa's index, each time it names one
        self.assertEqual(set(re.findall(r'`conversas/(\.[^/`]*)/', secao)), {apagamento.INDICE_POR_CASO})

    def test_o_roteiro_do_guia_quando_a_danificada_ja_estava_na_lixeira(self):
        """O item da conversa continua na lixeira. Com a pasta fora, a Mesa o apaga com as rodadas que ele registrou quando
        foi para a lixeira; a pasta movida fica para quem opera."""
        secao = self.secao_do_guia()
        chat, caminho, copia, rodada = self.conversa_fechada()
        item = self.manager.gerenciar('excluir', {'tipo': 'conversa', 'caso': 'alpha', 'conversa': chat})['item']
        self.assertEqual(item['rodadas'], [rodada])
        caminho.write_bytes(b'')
        copia.unlink()
        with self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaises(apagamento.ConversaIlegivel) as recusa:
            apagamento.alcance(self.root, item['id'])
        self.assertEqual(str(recusa.exception), apagamento.POR_RECUPERAR)
        movida = self.mover_para_fora(chat)
        self.assertEqual([i['id'] for i in lixeira.ativos(self.root)], [item['id']], 'o item continua na lixeira')
        alcance = apagamento.alcance(self.root, item['id'])
        self.assertEqual((alcance['conversas'], alcance['rodadas']), ([chat], [rodada]))
        apagamento.apagar(self.root, item['id'], alcance['confirmacao'], quem='admin')
        self.assertEqual(lixeira.ativos(self.root), [])
        self.assertFalse((self.root / f'execucoes/alpha/{rodada}').exists(), 'as rodadas que o item registrou saem')
        self.assertTrue((movida / 'eventos.jsonl').is_file(), 'a pasta movida, não')
        self.assertIn('**Se a conversa estava na lixeira, o item dela continua lá.**', secao)

    def danificar_sem_copia(self, caminho, copia):
        """The case of the guide: the power loss, and no closing copy. Gives the Mesa started again after it."""
        caminho.write_bytes(b'\0' * caminho.stat().st_size)
        copia.unlink()
        return self.nova_mesa()

    def test_o_guia_dispensa_o_roteiro_quando_a_apuracao_inteira_sai_e_leva_a_danificada(self):
        """Decisão do Maestro (04/12) sobre o achado do fecho: a apuração inteira vai à lixeira mesmo com a conversa danificada
        e sem cópia (54d799e8 da Viga, do lado da lixeira), e o apagamento definitivo a leva junto, pelo índice. Só a parte da
        apuração (conversa, rodada) segue recusada, na lixeira e no apagamento. É o que o guia diz antes do roteiro: quem vai
        apagar a apuração inteira não precisa dele."""
        secao = self.secao_do_guia()
        chat, caminho, copia, rodada = self.conversa_fechada()
        marca = self.root / 'conversas' / apagamento.INDICE_POR_CASO / 'alpha' / chat
        mesa = self.danificar_sem_copia(caminho, copia)
        for dados in ({'tipo': 'rodada', 'caso': 'alpha', 'rodada': rodada}, {'tipo': 'conversa', 'caso': 'alpha', 'conversa': chat}):
            with self.subTest(lixeira=dados['tipo']), self.assertRaisesRegex(ValueError, 'danificada e sem ponto salvo'):
                mesa.gerenciar('excluir', dados)
        self.assertEqual(lixeira.ativos(self.root), [], 'a parte é recusada, e nada mudou')
        inteira = mesa.gerenciar('excluir', {'tipo': 'caso', 'caso': 'alpha'})['item']  # the whole case goes
        self.assertTrue(lixeira.excluido(self.root, 'alpha', conversa=chat), 'e a danificada vai com ela')
        alcance = apagamento.alcance(self.root, inteira['id'])
        self.assertEqual((alcance['conversas'], alcance['_danificadas']), ([chat], {chat: 'índice'}))
        with self.assertLogs('vlado.apagamento', 'WARNING') as registro:
            apagamento.apagar(self.root, inteira['id'], alcance['confirmacao'], quem='admin', gerenciador=mesa)
        self.assertIn(f'Apagamento definitivo {inteira["id"]}: a conversa {chat} não se lia e saiu com a apuração inteira',
                      '\n'.join(registro.output))
        self.assertIn('`Apagamento definitivo <item>: a conversa <id> não se lia e saiu com a apuração inteira`', secao)
        for sobra in (caminho.parent, self.root / 'casos/alpha', self.root / 'execucoes/alpha'):
            self.assertFalse(sobra.exists(), sobra.name)
        self.assertEqual(lixeira.ativos(self.root), [])
        self.assertFalse(marca.parent.exists(), 'a marca do índice sai com a apuração inteira, e a pasta com o nome dela')
        for frase in ('**A apuração inteira vai**', '**O da apuração inteira não é recusado, e leva a conversa danificada junto.**',
                      '**Se a redação vai apagar a apuração inteira, este roteiro não é preciso**', 'O roteiro é para a apuração que '
                      'fica, e para a conversa sem marca.'):
            self.assertIn(frase, secao)

    def test_a_danificada_que_ja_estava_na_lixeira_tambem_sai_com_a_apuracao_inteira(self):
        """O item da própria conversa segue recusado (as rodadas dela estão no arquivo que não se lê); a apuração inteira
        vai à lixeira, e o apagamento leva a conversa, as rodadas e o item que ela já tinha na lixeira."""
        chat, caminho, copia, rodada = self.conversa_fechada()
        item = self.manager.gerenciar('excluir', {'tipo': 'conversa', 'caso': 'alpha', 'conversa': chat})['item']
        mesa = self.danificar_sem_copia(caminho, copia)
        with self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaises(apagamento.ConversaIlegivel) as recusa:
            apagamento.alcance(self.root, item['id'])
        self.assertEqual((str(recusa.exception), recusa.exception.conversas), (apagamento.POR_RECUPERAR, [chat]))
        inteira = mesa.gerenciar('excluir', {'tipo': 'caso', 'caso': 'alpha'})['item']
        alcance = apagamento.alcance(self.root, inteira['id'])
        self.assertEqual((alcance['conversas'], alcance['_danificadas'], alcance['registros']['lixeira']),
                         ([chat], {chat: 'índice'}, 2))
        with self.assertLogs('vlado.apagamento', 'WARNING'):
            apagamento.apagar(self.root, inteira['id'], alcance['confirmacao'], quem='admin', gerenciador=mesa)
        self.assertEqual(lixeira.ativos(self.root), [], 'o item da conversa sai com o da apuração')
        for sobra in (caminho.parent, self.root / 'casos/alpha', self.root / f'execucoes/alpha/{rodada}'):
            self.assertFalse(sobra.exists(), sobra.name)


if __name__ == '__main__':
    unittest.main()
