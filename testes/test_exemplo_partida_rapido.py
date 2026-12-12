"""O exemplo cuja remoção não terminou (decisão do Maestro de 04/12/2026; CONTRATO_PRIMEIRO_USO, seções 1 e 3), nos
testes curtos: o apagamento confirmado de um caso (``apagamento.caso_confirmado`` e ``exemplo.remocao_confirmada``) e o
que as linhas de ``vlado.primeiro_uso`` dizem de um erro (deploy/MONITORAMENTO.md), entre elas a do exemplo que fica
na lixeira depois da partida, com o motivo (R1 da Coruja na d0b1a026, 12/12/2026).

Os testes curtos, sem montagem do exemplo, ficam aqui, na suíte rápida. Os que montam o exemplo (cerca de 16 s cada no
Windows) estão em ``test_exemplo_partida``, na suíte lenta. Só dados sintéticos, sem modelo e sem rede.
"""
import errno
import inspect
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import acesso  # noqa: E402
import apagamento  # noqa: E402
import cadastrar_documentos as cadastro  # noqa: E402
from comum import escrever_json  # noqa: E402
import exemplo  # noqa: E402
import lixeira  # noqa: E402
import rotas_primeiro_uso as rotas  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]


class CasoConfirmadoTest(unittest.TestCase):
    """``apagamento.caso_confirmado``: by the manifests and the deletion record, with no example on the disk."""

    CASO, OUTRO = 'exemplo_' + 'a' * 32, 'exemplo_' + 'b' * 32

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def item(self, caso, numero, tipo='caso'):
        extra = {'conversa': 'c' * 32} if tipo == 'conversa' else {'rodada': 'R001'} if tipo == 'rodada' else {}
        return {'id': f'{numero:032x}', 'tipo': tipo, 'caso': caso, 'conversa': None, 'rodada': None, **extra}

    RESUMO = {'conversas': [], 'rodadas': [], 'categorias': {}, 'totais': {'arquivos': 0, 'pastas': 0, 'bytes': 0},
              'confirmacao': 'f' * 64}

    def manifesto(self, item, fase):
        origem = {'caso': f'casos/{item["caso"]}', 'conversa': f'conversas/{"c" * 32}',
                  'rodada': f'execucoes/{item["caso"]}/R001'}[item['tipo']]
        apagamento._gravar_manifesto(self.root, {
            'esquema': 1, 'item': item, 'fase': fase, 'quem': 'teste', 'em_utc': '2026-12-04T12:00:00+00:00',
            'raizes': [[origem, f'{origem.split("/")[0]}/{apagamento.QUARENTENA}/{item["id"]}/0']], 'resumo': dict(self.RESUMO)})

    def test_so_o_apagamento_do_caso_inteiro_que_passou_do_ponto_sem_volta(self):
        confirmado = apagamento.caso_confirmado
        self.assertFalse(confirmado(self.root, self.CASO))  # nothing on the disk
        self.manifesto(self.item(self.CASO, 1), 'renomeando')  # it may still go back
        self.manifesto(self.item(self.CASO, 2, 'conversa'), 'removendo')  # a conversation of it, not the case
        self.manifesto(self.item(self.CASO, 3, 'rodada'), 'removendo')
        self.manifesto(self.item(self.OUTRO, 4), 'removendo')  # another case
        (self.root / apagamento.MANIFESTOS / f'{5:032x}.json').write_bytes(b'\x00' * 40)  # one that cannot be read
        (self.root / apagamento.MANIFESTOS / 'solto.txt').write_text('x', encoding='utf-8')
        self.assertFalse(confirmado(self.root, self.CASO))
        self.assertTrue(confirmado(self.root, self.OUTRO))
        self.assertTrue(exemplo.remocao_confirmada(self.root, self.OUTRO))
        self.assertFalse(exemplo.remocao_confirmada(self.root, self.CASO))
        self.manifesto(self.item(self.CASO, 1), 'removendo')  # the point of no return
        self.assertTrue(confirmado(self.root, self.CASO))
        self.assertTrue(exemplo.remocao_confirmada(self.root, self.CASO))

    def test_o_registro_de_apagamentos_responde_depois_que_o_manifesto_sai(self):
        confirmado = apagamento.caso_confirmado
        apagamento._registrar(self.root, self.item(self.CASO, 2, 'rodada'), 'teste', self.RESUMO)  # a round of it only
        self.assertFalse(confirmado(self.root, self.CASO))
        apagamento._registrar(self.root, self.item(self.CASO, 1), 'teste', self.RESUMO)
        self.assertTrue(confirmado(self.root, self.CASO))
        self.assertFalse(confirmado(self.root, self.OUTRO))
        # A real case's id may be used again: the example's helper answers only for an example's id.
        apagamento._registrar(self.root, self.item('alpha', 3), 'teste', self.RESUMO)
        self.assertTrue(confirmado(self.root, 'alpha'))
        self.assertFalse(exemplo.remocao_confirmada(self.root, 'alpha'))
        self.assertFalse(exemplo.remocao_confirmada(self.root, None))

    def test_o_que_nao_se_le_nao_e_resposta(self):
        self.manifesto(self.item(self.CASO, 1), 'removendo')
        with patch.object(apagamento, '_nomes', side_effect=PermissionError(errno.EACCES, 'Permission denied')):
            with self.assertRaises(OSError):
                apagamento.caso_confirmado(self.root, self.CASO)
            self.assertFalse(exemplo.remocao_confirmada(self.root, self.CASO), 'na dúvida nada é registrado')
        (self.root / apagamento.MANIFESTOS / f'{1:032x}.json').unlink()
        with patch.object(apagamento, '_linhas_do_registro', side_effect=PermissionError(errno.EACCES, 'Permission denied')):
            with self.assertRaises(OSError):
                apagamento.caso_confirmado(self.root, self.CASO)
            self.assertFalse(exemplo.remocao_confirmada(self.root, self.CASO))


class LinhasDoLogTest(unittest.TestCase):
    """What ``vlado.primeiro_uso`` says of an error in the lines of the example whose removal did not end, and the guide
    of who operates the Mesa, which quotes each of them (deploy/MONITORAMENTO.md): the type, the errno's name when the
    system raised it and the place in the scripts, then the same of what caused it. Never the error's text, which names
    the file, and no traceback, which carries that text."""

    CASO = 'exemplo_' + 'c' * 32
    NO_MODULO = r'PermissionError \(EACCES\) em rotas_primeiro_uso\.py:\d+'
    TITULO = '### O exemplo na partida (`vlado.primeiro_uso`)\n'

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.arquivo = str(self.root / 'casos' / self.CASO / 'manifesto.json')
        guia = (RAIZ / 'deploy' / 'MONITORAMENTO.md').read_text(encoding='utf-8')
        self.assertEqual(guia.count(self.TITULO), 1, 'a parte do exemplo na partida, no guia de quem opera')
        self.guia = guia.split(self.TITULO)[1].split('\n## ')[0]
        (self.procura,) = re.findall(r'grep -E "([^"\n]+)"', self.guia)

    def negar(self, *args, **kwargs):
        """What the system answers for a file in use: the error's text names the file."""
        raise PermissionError(errno.EACCES, 'Permission denied', self.arquivo)

    def frase(self, *args, **kwargs):
        """What the deletion answers: a sentence of its own, raised from the system's error."""
        try:
            self.negar()
        except OSError as exc:
            raise ValueError('Frase do apagamento, com ' + self.arquivo) from exc

    def citada(self, modelo, linha):
        """The guide quotes the line, with the ids as placeholders, and its own search finds the line in the log."""
        modelo = modelo.replace(self.CASO, 'exemplo_<32 hex>').replace(f'conta {rotas.CONTA_LOCAL} ', 'conta <16 hex> ')
        self.assertIn(f'`{modelo}`', self.guia)
        self.assertRegex(linha, self.procura)

    def unica(self, registro, antes, erro, depois):
        """The only line logged: one line (no traceback), without the file the error names, exactly this one, and quoted
        by the guide with the error as a placeholder."""
        (linha,) = registro.output
        for proibido in ('\n', str(self.root), self.root.name, 'manifesto.json', 'Permission denied', 'Frase do apagamento'):
            self.assertNotIn(proibido, linha)
        self.assertRegex(linha, '^' + re.escape(antes + '(') + erro + re.escape(')' + depois) + '$')
        self.citada(antes.split(':', 2)[2] + '(<erro>)' + depois, linha)

    def test_a_falha_diz_o_tipo_o_errno_e_o_lugar_e_nunca_o_texto(self):
        # Raised by the system under two functions of the project: the place is the innermost one.
        # (Told inside the handler, as the routes do: assertRaises keeps the exception without its traceback.)
        with patch.object(apagamento.os, 'scandir', side_effect=self.negar):
            try:
                apagamento.caso_confirmado(self.root, self.CASO)
            except PermissionError as exc:
                texto, dito = str(exc), exemplo.descrever_falha(exc)
                with patch('traceback.walk_tb', side_effect=RuntimeError('falha de teste')):
                    sem_lugar = exemplo.descrever_falha(exc)
            else:
                self.fail('o sistema não recusou a leitura da pasta')
        self.assertIn(self.root.name, texto)  # the text, which names the file, must not reach the log
        achado = re.fullmatch(r'PermissionError \(EACCES\) em apagamento\.py:(\d+)', dito)
        self.assertTrue(achado, dito)
        linhas, primeira = inspect.getsourcelines(apagamento._nomes)
        self.assertIn(int(achado.group(1)), range(primeira, primeira + len(linhas)), 'o quadro de dentro, não o de quem chamou')
        # The place is left out when it cannot be told, and the rest stays.
        self.assertEqual(sem_lugar, 'PermissionError (EACCES)')
        # No errno's name for what is not the system's or has a number without a name; no place for what was raised
        # outside the scripts; never the text.
        for exc, esperado in ((OSError('sem número: ' + self.arquivo), 'OSError'), (ValueError(self.arquivo), 'ValueError'),
                              (OSError(99999, 'desconhecido', self.arquivo), 'OSError'), (KeyError(self.arquivo), 'KeyError')):
            with self.subTest(esperado=esperado):
                try:
                    raise exc
                except Exception as levantada:  # noqa: BLE001
                    self.assertEqual(exemplo.descrever_falha(levantada), esperado)
        self.assertEqual(exemplo.descrever_falha(RuntimeError(self.arquivo)), 'RuntimeError')  # never raised: no traceback at all

    def test_a_falha_diz_tambem_o_que_a_causou(self):
        with self.assertRaises(ValueError) as erro:
            self.frase()
        self.assertEqual(exemplo.descrever_falha(erro.exception), 'ValueError, causada por PermissionError (EACCES)')
        # The first of the chain, which is the system's answer, never the sentences in the middle.
        with self.assertRaises(ValueError) as erro:
            try:
                self.frase()
            except ValueError as meio:
                raise ValueError('outra frase') from meio
        self.assertEqual(exemplo.descrever_falha(erro.exception), 'ValueError, causada por PermissionError (EACCES)')
        # Only what it was raised from: an error met while another was handled is not its cause.
        with self.assertRaises(ValueError) as erro:
            try:
                self.negar()
            except OSError:
                raise ValueError(self.arquivo)
        self.assertEqual(exemplo.descrever_falha(erro.exception), 'ValueError')
        with self.assertRaises(ValueError) as erro:
            try:
                try:
                    raise KeyError('antes')
                except KeyError:
                    self.negar()  # met while the KeyError was handled, and raised from nothing
            except OSError as primeira:
                raise ValueError(self.arquivo) from primeira
        self.assertEqual(exemplo.descrever_falha(erro.exception), 'ValueError, causada por PermissionError (EACCES)')
        # A chain that goes round never holds the log.
        uma, outra = ValueError('uma'), KeyError('outra')
        uma.__cause__, outra.__cause__ = outra, uma
        self.assertTrue(exemplo.descrever_falha(uma).startswith('ValueError, causada por '))

    def test_a_remocao_que_falha_por_erro_do_sistema_nao_leva_o_caminho_ao_log(self):
        antes = f'WARNING:vlado.primeiro_uso:Remoção do exemplo {self.CASO} '
        confirmada = ': fica registrada como removida, e a próxima partida conclui o apagamento.'
        pendente = ': ele espera a próxima partida, que o devolve ou conclui.'
        with patch.object(exemplo, 'apagar_arquivos', side_effect=self.negar), patch.object(rotas, '_anotar_removido') as anotar:
            # Past the point of no return: the removal is recorded, and the route does not raise.
            with patch.object(exemplo, 'remocao_confirmada', return_value=True), \
                    self.assertLogs('vlado.primeiro_uso', 'WARNING') as registro:
                rotas._remover(self.root, rotas.CONTA_LOCAL, False, self.CASO, 'teste')
            self.unica(registro, antes + 'confirmada e não concluída ', self.NO_MODULO, confirmada)
            anotar.assert_called_once_with(self.root, rotas.CONTA_LOCAL, False, self.CASO)
            anotar.reset_mock()
            # Left in the trash: the sentence of the state, and the system's error only in the log.
            with patch.object(exemplo, 'remocao_confirmada', return_value=False), \
                    patch.object(exemplo, 'itens_na_lixeira', return_value=[{'id': 'f' * 32}]), \
                    self.assertLogs('vlado.primeiro_uso', 'WARNING') as registro, self.assertRaises(ValueError) as recusa:
                rotas._remover(self.root, rotas.CONTA_LOCAL, False, self.CASO, 'teste')
            self.assertEqual(str(recusa.exception), rotas.REMOCAO_PENDENTE)
            self.unica(registro, antes + 'não terminou ', self.NO_MODULO, pendente)
            # Refused before anything was moved: the deletion's own error goes on, and this log says nothing.
            with patch.object(exemplo, 'remocao_confirmada', return_value=False), \
                    patch.object(exemplo, 'itens_na_lixeira', return_value=[]), \
                    self.assertNoLogs('vlado.primeiro_uso', 'WARNING'), self.assertRaises(PermissionError):
                rotas._remover(self.root, rotas.CONTA_LOCAL, False, self.CASO, 'teste')
            anotar.assert_not_called()
        # The deletion's sentence: the line tells the system's error that caused it, and neither text.
        da_frase = r'ValueError em rotas_primeiro_uso\.py:\d+, causada por PermissionError \(EACCES\)'
        with patch.object(exemplo, 'apagar_arquivos', side_effect=self.frase), patch.object(rotas, '_anotar_removido'):
            with patch.object(exemplo, 'remocao_confirmada', return_value=True), \
                    self.assertLogs('vlado.primeiro_uso', 'WARNING') as registro:
                rotas._remover(self.root, rotas.CONTA_LOCAL, False, self.CASO, 'teste')
            self.unica(registro, antes + 'confirmada e não concluída ', da_frase, confirmada)
            with patch.object(exemplo, 'remocao_confirmada', return_value=False), \
                    patch.object(exemplo, 'itens_na_lixeira', return_value=[{'id': 'f' * 32}]), \
                    self.assertLogs('vlado.primeiro_uso', 'WARNING') as registro, self.assertRaises(ValueError) as recusa:
                rotas._remover(self.root, rotas.CONTA_LOCAL, False, self.CASO, 'teste')
            self.assertEqual(str(recusa.exception), rotas.REMOCAO_PENDENTE)
            self.unica(registro, antes + 'não terminou ', da_frase, pendente)

    def test_a_partida_que_falha_diz_a_falha_numa_linha_sem_o_caminho(self):
        nada = {'devolvidos': 0, 'removidos': 0}
        with patch.object(rotas, '_acertar_exemplo', side_effect=self.negar), \
                self.assertLogs('vlado.primeiro_uso', 'ERROR') as registro:
            self.assertEqual(rotas.acertar_exemplos(self.root, False), nada)
        self.unica(registro, f'ERROR:vlado.primeiro_uso:Exemplo da conta {rotas.CONTA_LOCAL} não acertado na partida ',
                   self.NO_MODULO, '; a próxima tenta de novo.')
        with patch.object(acesso, 'caminho_bd', return_value=self.root), patch.object(acesso, 'listar', side_effect=self.negar), \
                self.assertLogs('vlado.primeiro_uso', 'ERROR') as registro:
            self.assertEqual(rotas.acertar_exemplos(self.root, True), nada)
        self.unica(registro, 'ERROR:vlado.primeiro_uso:Exemplos não acertados na partida: as contas não foram lidas ',
                   self.NO_MODULO, '.')

    def test_o_guia_cita_tambem_as_linhas_de_quando_a_partida_acerta(self):
        fonte = inspect.getsource(rotas._acertar_exemplo)
        for modelo in ('Exemplo %s devolvido da lixeira na partida: a remoção dele não tinha terminado.',
                       'Exemplo %s apagado de vez sem registro na conta: registrado como removido na partida.'):
            with self.subTest(modelo=modelo):
                self.assertIn(f"log.warning('{modelo}', caso)", fonte)
                self.citada(modelo % self.CASO, modelo % self.CASO)
        partida = 'Partida: apuração de exemplo com a remoção interrompida acertada.'
        self.assertIn(f"print('{partida}', flush=True)", (RAIZ / 'scripts' / 'interface_pesquisa.py').read_text(encoding='utf-8'))
        self.assertIn(f'`{partida}`', self.guia)
        self.assertEqual(len(re.findall(r'^- `', self.guia, re.M)), 7, 'sete linhas, cada uma com o que fazer')


class FicaNaLixeiraTest(unittest.TestCase):
    """R1 of the Coruja on d0b1a026 (12/12/2026): the example that the start does not take back out of the trash gets
    one line in ``vlado.primeiro_uso`` at every start, with the reason by kind, and the guide of who operates the Mesa
    explains each reason. Before, it stayed ``remocao_pendente`` at every start with nothing in the log: the person read
    that the removal settles at the next start, restarted, and nothing changed.

    The scene is made by hand, with no set-up of the example: its folder with the mark, the item in the trash, and the
    register of accounts answered by the test (one account, which has this example)."""

    CASO = 'exemplo_' + 'e' * 32
    CONTA = 'a' * 16
    NADA = {'devolvidos': 0, 'removidos': 0}
    FICA = 'WARNING:vlado.primeiro_uso:Exemplo {} da conta {} segue na lixeira depois da partida ({}): a remoção dele continua pendente.'
    DEVOLVIDO = 'WARNING:vlado.primeiro_uso:Exemplo {} devolvido da lixeira na partida: a remoção dele não tinha terminado.'

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.marca = self.root / 'casos' / self.CASO / exemplo.MARCA
        self.marcar(self.CONTA)
        (self.marca.parent / 'sintetico.txt').write_text('sintético', encoding='utf-8')
        self.item = lixeira.adicionar(self.root, 'caso', self.CASO, 'Exemplo')
        self.posse = {'origem': acesso.ORIGEM_EXEMPLO, 'criado_por': self.CONTA}
        registro = {'caminho_bd': lambda root: self.root, 'listar': lambda root: [{'id': self.CONTA}],
                    'exemplos_da_conta': lambda root, conta: [self.CASO] if conta == self.CONTA else [],
                    'posse': lambda root, caso: self.posse}
        for nome, resposta in registro.items():
            troca = patch.object(acesso, nome, resposta)
            troca.start()
            self.addCleanup(troca.stop)
        guia = (RAIZ / 'deploy' / 'MONITORAMENTO.md').read_text(encoding='utf-8')
        self.guia = guia.split(LinhasDoLogTest.TITULO)[1].split('\n## ')[0]
        (self.procura,) = re.findall(r'grep -E "([^"\n]+)"', self.guia)

    def marcar(self, conta, esquema=1):
        escrever_json(self.marca, {'esquema': esquema, 'conta': conta, 'versao_pacote': 'sintética', 'pacote_sha256': '0' * 64})

    def na_lixeira(self):
        return [i['id'] for i in lixeira.ativos(self.root) if i['caso'] == self.CASO]

    @staticmethod
    def com_erro(modelo, erro):
        """The reason that carries an error, as a regular expression: the sentence to the letter, and ``erro`` (one too)."""
        return re.escape(modelo.format('@')).replace('@', erro)

    def fica(self, motivo, conta=None, com_contas=True, **argumentos):
        """The start takes nothing back, and says so in one line with ``motivo`` (a regular expression): the only line,
        with no path in it, found by the guide's own search; the example goes on in the trash and ``remocao_pendente``."""
        conta = conta or self.CONTA
        antes = self.na_lixeira()
        with self.assertLogs('vlado.primeiro_uso', 'WARNING') as registro:
            self.assertEqual(rotas.acertar_exemplos(self.root, com_contas, **argumentos), self.NADA)
        (linha,) = registro.output
        self.assertRegex(linha, '^' + re.escape(self.FICA.format(self.CASO, conta, '@')).replace('@', motivo) + '$')
        for proibido in ('\n', str(self.root), self.root.name, exemplo.MARCA, 'Permission denied'):
            self.assertNotIn(proibido, linha)
        self.assertRegex(linha, self.procura)
        self.assertEqual(self.na_lixeira(), antes)
        self.assertIsNotNone(exemplo.remocao_pendente(self.root, conta, com_contas))
        return linha

    def test_controle_o_exemplo_inteiro_volta_e_nenhuma_linha_diz_que_ficou(self):
        with self.assertLogs('vlado.primeiro_uso', 'WARNING') as registro:
            self.assertEqual(rotas.acertar_exemplos(self.root, True), {'devolvidos': 1, 'removidos': 0})
        self.assertEqual(registro.output, [self.DEVOLVIDO.format(self.CASO)])
        self.assertEqual(self.na_lixeira(), [])
        with self.assertNoLogs('vlado.primeiro_uso', 'WARNING'):  # out of the trash, the next start has nothing to say
            self.assertEqual(rotas.acertar_exemplos(self.root, True), self.NADA)

    def test_a_marca_ilegivel_ganha_a_linha_em_toda_partida_uma_por_exemplo(self):
        # What the Coruja measured: zero lines, at every start.
        lixeira.adicionar(self.root, 'caso', self.CASO, 'Exemplo')  # each removal that did not end left its own item
        for conteudo in (b'{', b'', b'[]', b'\xff\xfe'):
            self.marca.write_bytes(conteudo)
            with self.subTest(conteudo=conteudo):
                for _ in range(2):
                    self.fica(re.escape(exemplo.FICA_MARCA_ILEGIVEL))
        self.marcar(self.CONTA, esquema=2)  # a mark this version does not know is not the server's mark
        self.fica(re.escape(exemplo.FICA_MARCA_ILEGIVEL))

    def test_a_marca_que_nao_esta_la_e_a_de_outra_conta(self):
        guardada = self.marca.with_suffix('.fora')
        self.marca.rename(guardada)
        self.fica(re.escape(exemplo.FICA_SEM_MARCA))
        guardada.rename(self.marca)
        self.marcar('b' * 16)
        self.fica(re.escape(exemplo.FICA_MARCA_DE_OUTRA))

    def test_a_marca_que_o_sistema_nao_deixa_ler_vem_pelo_tipo_e_pelo_errno_sem_o_caminho(self):
        ler = exemplo.ler_json

        def negar(caminho):
            if Path(caminho) == self.marca:
                raise PermissionError(errno.EACCES, 'Permission denied', str(self.marca))
            return ler(caminho)
        with patch.object(exemplo, 'ler_json', negar):
            self.fica(self.com_erro(exemplo.FICA_MARCA_NAO_LIDA, r'PermissionError \(EACCES\) em exemplo\.py:\d+'))

    def test_o_apagamento_por_acertar_e_o_registro_que_nao_confirma(self):
        with patch.object(apagamento, 'pendente', return_value=True):
            self.fica(re.escape(exemplo.FICA_POR_APAGAMENTO))
        self.posse = None  # the register gave the example to the account and no longer has it, in the same start
        self.fica(re.escape(exemplo.FICA_SEM_CONFIRMAR))

    def test_a_devolucao_que_falha_diz_a_falha_pelo_tipo_e_pelo_lugar(self):
        def cheio(root, identificador):
            raise OSError(errno.ENOSPC, 'No space left on device', str(self.root / 'lixeira' / 'registro.json'))
        with patch.object(lixeira, 'restaurar', cheio):
            linha = self.fica(self.com_erro(exemplo.FICA_POR_FALHA, r'OSError \(ENOSPC\) em exemplo\.py:\d+'))
        self.assertNotIn('No space left', linha)
        # The cadastro lock held by another operation: the start does not hang on it, and the line names the kind the guide names.
        ocupada = self.com_erro(exemplo.FICA_POR_FALHA, r'TravaOcupada em trava_cadastro\.py:\d+')
        conferidas = []  # a check that fails in the other thread leaves this empty
        with cadastro._trava(self.root):
            outra = threading.Thread(target=lambda: conferidas.append(self.fica(ocupada, espera=0.1)), daemon=True)
            outra.start()
            outra.join(15)
            self.assertFalse(outra.is_alive(), 'o acerto ficou esperando a trava de cadastro')
        self.assertEqual(len(conferidas), 1)
        self.assertIn('`TravaOcupada`', self.guia)

    def test_no_modo_local_a_linha_traz_a_conta_local(self):
        escrever_json(self.root / 'casos' / 'catalogo.json', {'casos': [{'id': self.CASO, 'exemplo': True}]})
        self.marcar(rotas.CONTA_LOCAL)
        with patch.object(apagamento, 'pendente', return_value=True):
            self.fica(re.escape(exemplo.FICA_POR_APAGAMENTO), conta=rotas.CONTA_LOCAL, com_contas=False)

    def test_o_guia_cita_a_linha_e_explica_cada_motivo(self):
        fonte = inspect.getsource(rotas._acertar_exemplo)
        modelo = self.FICA.split(':', 2)[2]
        self.assertIn("log.warning('" + modelo.format('%s', '%s', '%s') + "',", fonte)
        self.assertIn('`' + modelo.format('exemplo_<32 hex>', '<16 hex>', '<motivo>') + '`', self.guia)
        motivos = {nome: valor for nome, valor in vars(exemplo).items() if nome.startswith('FICA_')}
        self.assertEqual(len(motivos), 7, 'cada motivo novo entra aqui e no guia')
        for nome, motivo in motivos.items():
            with self.subTest(motivo=nome):
                self.assertIn('`' + motivo.format('<erro>') + '`', self.guia)
                self.assertNotIn('\n', motivo)
        self.assertNotIn('nenhuma das duas vier', self.guia)  # the guide sent to lines of a deletion that were not there


class UmaLinhaPorPedidoTest(unittest.TestCase):
    """N1 of the Coruja on 8efb1eb4 (12/12/2026): the example's removal asks twice whether a deletion was left halfway,
    in the deletion and in the restore of what the deletion refused. With the reading failing, the request left the same
    line twice in ``vlado.apagamento``. One request, one line for each kind of error.

    The scene is made by hand: the example's folder with its mark, and nothing in the trash."""

    CASO = 'exemplo_' + 'd' * 32
    LINHA = ('WARNING:vlado.apagamento:Apagamento ou restauração recusados: não deu para conferir se há um apagamento pela '
             'metade ({}). Nada foi feito.')

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        pasta = self.root / 'casos' / self.CASO
        escrever_json(pasta / exemplo.MARCA, {'esquema': 1, 'conta': 'a' * 16, 'versao_pacote': 'sintética',
                                               'pacote_sha256': '0' * 64})
        (pasta / 'sintetico.txt').write_text('sintético', encoding='utf-8')

    def negado(self, numero=errno.EACCES):
        return PermissionError(numero, 'Permission denied', str(self.root / 'conversas')) if numero == errno.EACCES \
            else OSError(numero, 'Input/output error', str(self.root / 'conversas'))

    def remover(self, conferencia):
        """The removal with the check of the deletions left halfway failing as ``conferencia`` says: the refusal it
        raises, the lines of the log, and how many times the check was asked."""
        with patch.object(apagamento, '_interrompidos', side_effect=conferencia) as perguntas, \
                self.assertLogs('vlado.apagamento', 'WARNING') as registro, self.assertRaises(ValueError) as recusa:
            exemplo.apagar_arquivos(self.root, self.CASO, quem='teste')
        for linha in registro.output:
            for proibido in (str(self.root), self.root.name, self.CASO, 'Permission denied', 'Input/output'):
                self.assertNotIn(proibido, linha)
        return str(recusa.exception), registro.output, perguntas.call_count

    def test_a_remocao_do_exemplo_recusada_por_nao_conferir_escreve_a_linha_uma_vez(self):
        recusa, linhas, perguntas = self.remover(lambda root, *a, **k: (_ for _ in ()).throw(self.negado()))
        self.assertEqual(recusa, apagamento.LEITURA_FALHOU)
        # The window's consult asks first (and says nothing), then the deletion, then the restore of what it refused.
        self.assertEqual(perguntas, 3)
        self.assertEqual(linhas, [self.LINHA.format('PermissionError (EACCES)')])
        # The restore was refused too: the example waits in the trash for the next start, as before.
        self.assertEqual([i['caso'] for i in lixeira.ativos(self.root)], [self.CASO])

    def test_dois_erros_diferentes_no_mesmo_pedido_sao_duas_linhas(self):
        recusa, linhas, perguntas = self.remover([self.negado(), self.negado(), self.negado(errno.EIO)])
        self.assertEqual((recusa, perguntas), (apagamento.LEITURA_FALHOU, 3))
        self.assertEqual(linhas, [self.LINHA.format('PermissionError (EACCES)'), self.LINHA.format('OSError (EIO)')])

    def test_a_devolucao_que_nao_confere_depois_de_outra_recusa_escreve_a_linha(self):
        with patch.object(apagamento, 'apagar', side_effect=ValueError('Há uma execução em andamento.')):
            recusa, linhas, perguntas = self.remover(lambda root, *a, **k: (_ for _ in ()).throw(self.negado()))
        self.assertEqual((recusa, perguntas), ('Há uma execução em andamento.', 2))  # the consult, and the restore
        self.assertEqual(linhas, [self.LINHA.format('PermissionError (EACCES)')])

    def test_o_pedido_seguinte_escreve_de_novo_e_nada_fica_guardado(self):
        item = {'id': 'f' * 32, 'tipo': 'caso', 'caso': self.CASO}
        self.remover(lambda root, *a, **k: (_ for _ in ()).throw(self.negado()))
        for _ in range(2):  # outside the removal each asking is a request of its own: the trash's restore, the deletion
            with patch.object(apagamento, '_interrompidos', side_effect=self.negado()), \
                    self.assertLogs('vlado.apagamento', 'WARNING') as registro, self.assertRaises(ValueError):
                apagamento.conferir_sem_pendencia(self.root, item)
            self.assertEqual(registro.output, [self.LINHA.format('PermissionError (EACCES)')])

    def test_a_linha_dita_num_pedido_nao_cala_o_pedido_de_outra_thread(self):
        item, vistas = {'id': 'f' * 32, 'tipo': 'caso', 'caso': self.CASO}, []

        def outro_pedido():
            try:
                apagamento.conferir_sem_pendencia(self.root, item)
            except ValueError as recusa:
                vistas.append(str(recusa))
        with patch.object(apagamento, '_interrompidos', side_effect=lambda root, *a, **k: (_ for _ in ()).throw(self.negado())):
            with apagamento.um_pedido(), self.assertLogs('vlado.apagamento', 'WARNING') as registro:
                for _ in range(2):
                    with self.assertRaises(ValueError):
                        apagamento.conferir_sem_pendencia(self.root, item)
                outra = threading.Thread(target=outro_pedido)
                outra.start()
                outra.join()
        self.assertEqual(vistas, [apagamento.LEITURA_FALHOU])
        # Two askings of this request, one line; the other thread's request, its own line.
        self.assertEqual(registro.output, [self.LINHA.format('PermissionError (EACCES)')] * 2)


if __name__ == '__main__':
    unittest.main()
