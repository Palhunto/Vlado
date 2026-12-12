"""O exemplo cuja remoção não terminou (decisão do Maestro de 04/12/2026; CONTRATO_PRIMEIRO_USO, seções 1 e 3).

Nenhuma rota põe um exemplo na lixeira. O que está lá é o que sobra de uma remoção que não terminou: recusada com parte
dele já separada para apagar, ou cortada por uma parada do servidor. Lá a dona não o abre nem o restaura. Três peças:
o estado ``remocao_pendente`` enquanto ele espera a partida; a remoção confirmada, que vale mesmo quando o apagamento
responde erro (o exemplo não renasce); e o acerto na partida, que devolve o exemplo inteiro para fora da lixeira ou
registra a remoção que a conta não ficou sabendo. Pelo caminho do servidor (o portão e depois a rota), com contas e no
modo local. Só dados sintéticos, sem modelo e sem rede.

Cada teste daqui monta o exemplo (cerca de 16 s no Windows): o módulo fica na suíte lenta. Os testes curtos, sem
montagem, estão em ``test_exemplo_partida_rapido``.
"""
from contextlib import contextmanager, redirect_stdout
import errno
import io
import os
from pathlib import Path
import re
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import acesso  # noqa: E402
import apagamento  # noqa: E402
import autorizacao  # noqa: E402
import cadastrar_documentos as cadastro  # noqa: E402
import exemplo  # noqa: E402
import lixeira  # noqa: E402
import rotas_primeiro_uso as rotas  # noqa: E402
import trava_cadastro  # noqa: E402
from agente_fluxo_fixture import esperar  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
from test_acesso import DuasRedacoes  # noqa: E402
import test_primeiro_uso as base  # noqa: E402 - module import: its TestCases are not collected again here

MODO, pedido = base.MODO, base.pedido
NA_LIXEIRA = 'Este item está na lixeira. Restaure-o em Gerenciar para continuar.'  # the gate's, for a case in the trash
DEVOLVIDO = 'Exemplo {} devolvido da lixeira na partida'
FICA = 'WARNING:vlado.primeiro_uso:Exemplo {} da conta {} segue na lixeira depois da partida ({}): a remoção dele continua pendente.'
ACERTADA = 'Partida: apuração de exemplo com a remoção interrompida acertada.'


def negado(*args, **kwargs):
    raise PermissionError(errno.EACCES, 'Permission denied')


@contextmanager
def a_meio():
    """The deletion that sets aside what the example has under ``casos/``, fails at the next volume, and cannot put
    anything back: the manifest stays in ``renomeando`` and the next start undoes it. What a file in use does on
    Windows. Gives the roots set aside."""
    renomear, separadas = apagamento._renomear, []

    def so_o_volume_dos_casos(root, origem, destino):
        if not origem.startswith('casos/'):
            negado()
        renomear(root, origem, destino)
        separadas.append(origem)
    with patch.object(apagamento, '_renomear', so_o_volume_dos_casos), patch.object(apagamento, '_desfazer', negado):
        yield separadas


@contextmanager
def manifesto_preso():
    """Nothing is set aside, and the manifest of the deletion cannot be removed: it stays, in ``renomeando``."""
    sair = Path.unlink
    pasta = os.sep + apagamento.MANIFESTOS.replace('/', os.sep) + os.sep

    def preso(caminho, *args, **kwargs):
        if pasta in str(caminho) and str(caminho).endswith('.json'):
            negado()
        return sair(caminho, *args, **kwargs)
    with patch.object(apagamento, '_renomear', negado), patch.object(Path, 'unlink', preso):
        yield


def sem_concluir():
    """The deletion passes its point of no return and cannot conclude: catalog, trash and record wait for the start."""
    return patch.object(apagamento, '_concluir_registros', side_effect=OSError(errno.EIO, 'Input/output error'))


LUGAR = r'\w+\.py:\d+'  # where an error was raised, as the log tells it: a script's name and a line, never a path


def linhas_do_log(registro, padrao, nivel='WARNING'):
    """The lines of ``vlado.primeiro_uso`` that are exactly ``padrao`` (a regular expression): one line each, so with no
    traceback under it. The error comes as its type and the place that raised it, then the same of what caused it
    (``exemplo.descrever_falha``)."""
    return [linha for linha in registro.output if re.fullmatch(nivel + r':vlado\.primeiro_uso:' + padrao, linha)]


def na_lixeira(root, caso):
    """The trash items of a whole case that are not restored."""
    return [i for i in lixeira.ativos(root) if i['tipo'] == 'caso' and i['caso'] == caso]


def por_na_lixeira(root, caso):
    """What a removal cut between its two steps leaves: the example in the trash and no deletion begun."""
    with cadastro._trava(root):
        return lixeira.adicionar(root, 'caso', caso, 'Exemplo')


def partida(teste, root, **argumentos):
    """The server's own start (``servir``) on ``root``, in a thread, stopped in order once it said that the example was
    settled. Gives the warnings of the first use's log."""
    from interface_pesquisa import Servidor, servir
    with patch('interface_pesquisa.diagnostico', return_value={'extracao_pdf': {'disponivel': False}}):  # 8 s on Windows
        server = Servidor(('127.0.0.1', 0), root, **argumentos)
    teste.addCleanup(server.server_close)
    saida = io.StringIO()
    with redirect_stdout(saida), teste.assertLogs('vlado.primeiro_uso', 'WARNING') as registro:
        linha = threading.Thread(target=servir, args=(server, 5), daemon=True)
        linha.start()
        try:
            esperar(lambda: ACERTADA in saida.getvalue() or not linha.is_alive(), 60, 'A partida não acertou o exemplo.')
        finally:
            server.pedir_encerramento()
            linha.join(60)
    teste.assertFalse(linha.is_alive(), 'a Mesa não encerrou')
    trava_cadastro.recuperar(root)  # the stop closed the cadastro lock of this folder until the next start
    teste.assertIn(ACERTADA, saida.getvalue())
    return registro.output


class ExemploNaPartidaTest(DuasRedacoes):
    def setUp(self):
        super().setUp()
        Ambiente(self.root)  # prompts, configuration and a real case 'alpha' in the same root
        self.leitora = self.pessoa('Leitora A', 'leitora.a', 'leitor', self.a, casos=['caso_a'])

    def chamar(self, login, operacao, dados):
        principal = self.principal(login)
        autorizacao.conferir(self.root, MODO, principal, operacao, dados)
        return base.executar(self.root, MODO, principal, operacao, dados, com_contas=True)

    def rota(self, login, operacao, dados):
        """The route with no gate before it: what it answers by itself."""
        return rotas.executar(self.root, MODO, self.principal(login), operacao, dados, com_contas=True)

    def estado(self, login='leitora.a'):
        return self.chamar(login, 'primeiro-uso-estado', {})['exemplo']

    def criar(self):
        pronto = self.chamar('leitora.a', 'exemplo-criar', {'requisicao_id': pedido()})['exemplo']
        self.assertEqual(pronto['estado'], 'pronto', pronto)
        return pronto

    def remover(self, caso):
        return self.chamar('leitora.a', 'exemplo-remover', {'caso': caso, 'requisicao_id': pedido()})

    def acertar(self, **argumentos):
        return rotas.acertar_exemplos(self.root, True, **argumentos)

    def fica(self, caso, motivo):
        """The start takes nothing back, and says so in one line for the example, with the reason (R1 of the Coruja on
        d0b1a026): the only line of the log; its owner goes on reading ``remocao_pendente``."""
        with self.assertLogs('vlado.primeiro_uso', 'WARNING') as registro:
            self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 0})
        self.assertEqual(registro.output, [FICA.format(caso, self.leitora, motivo)])
        self.assertEqual(self.estado(), {'estado': 'remocao_pendente'})

    def test_a_remocao_que_fica_a_meio_espera_a_partida_e_a_partida_devolve_o_exemplo(self):
        pronto = self.criar()
        caso = pronto['caso']
        with a_meio() as separadas, self.assertLogs('vlado', 'WARNING') as registro:
            with self.assertRaises(ValueError) as recusa:
                self.remover(caso)
        self.assertEqual(str(recusa.exception), rotas.REMOCAO_PENDENTE)
        self.assertIn(f'casos/{caso}', separadas)
        self.assertFalse((self.root / 'casos' / caso).exists(), 'a pasta do exemplo ficou separada para apagar')
        # The log tells the system's error under the deletion's sentence, by type and errno, in one line.
        self.assertTrue(linhas_do_log(registro, rf'Remoção do exemplo {caso} não terminou \(ValueError em {LUGAR}, causada por '
                                                rf'PermissionError \(EACCES\) em {LUGAR}\): ele espera a próxima partida, que o '
                                                r'devolve ou conclui\.'), registro.output)
        (item,) = na_lixeira(self.root, caso)
        # The state says so, with what holds it: neither pronto (every click would answer the trash's sentence) nor
        # ausente (the page would set another example up by itself).
        pendente = {'estado': 'remocao_pendente', 'apagamento_seguram': [{'item': item['id'], 'fase': 'renomeando'}]}
        self.assertEqual(self.estado(), pendente)
        self.assertEqual(self.estado('rep.a'), {'estado': 'ausente'})  # nobody else's state hears of it
        self.assertEqual(self.chamar('leitora.a', 'exemplo-criar', {'requisicao_id': pedido()})['exemplo'], pendente)
        with self.assertRaises(ValueError) as recusa:
            self.chamar('leitora.a', 'exemplo-recriar', {'requisicao_id': pedido()})
        self.assertEqual(str(recusa.exception), rotas.REMOCAO_PENDENTE)
        with self.assertRaises(ValueError) as recusa:  # the gate answers before the route: the case is in the trash
            self.remover(caso)
        self.assertEqual(str(recusa.exception), NA_LIXEIRA)
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.leitora), [caso], 'nenhum exemplo novo ao lado do antigo')
        self.assertEqual(len(na_lixeira(self.root, caso)), 1, 'nenhum item novo na lixeira')
        self.assertEqual(exemplo.estado_da_conta(self.root, self.leitora)['montando'], None)
        # Before the deletions are settled the start has nothing to give back: the example waits.
        self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 0})
        self.assertEqual(self.estado(), pendente)
        # The start: the deletion is undone (the example whole in the trash), then the example leaves the trash.
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assertEqual(self.estado(), {'estado': 'remocao_pendente'})  # nothing holds it now; it still waits for the start
        with self.assertLogs('vlado.primeiro_uso', 'WARNING') as registro:
            self.assertEqual(self.acertar(), {'devolvidos': 1, 'removidos': 0})
        self.assertIn(DEVOLVIDO.format(caso), registro.output[0])
        self.assertEqual(na_lixeira(self.root, caso), [])
        self.assertEqual(self.estado(), pronto, 'como antes do clique')
        self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 0})
        self.assertEqual(self.remover(caso)['exemplo'], {'estado': 'removido'})  # and Remover works
        self.assertFalse((self.root / 'casos' / caso).exists())

    def test_o_manifesto_que_nao_sai_deixa_a_remocao_pendente_com_o_exemplo_no_lugar(self):
        pronto = self.criar()
        caso = pronto['caso']
        with manifesto_preso(), self.assertLogs('vlado', 'WARNING') as registro:
            with self.assertRaises(ValueError) as recusa:
                self.remover(caso)
        self.assertEqual(str(recusa.exception), rotas.REMOCAO_PENDENTE)
        # The deletion answers a sentence of its own for the manifest that does not leave (apagamento, 16cc8d3c): the log
        # tells the system's error under it, as in the removal that stays halfway (above).
        self.assertTrue(linhas_do_log(registro, rf'Remoção do exemplo {caso} não terminou \(ValueError em {LUGAR}, causada por '
                                                rf'PermissionError \(EACCES\) em {LUGAR}\): ele espera a próxima partida, que o '
                                                r'devolve ou conclui\.'), registro.output)
        self.assertTrue((self.root / 'casos' / caso / exemplo.MARCA).is_file(), 'nada foi separado')
        (item,) = na_lixeira(self.root, caso)
        pendente = {'estado': 'remocao_pendente', 'apagamento_seguram': [{'item': item['id'], 'fase': 'renomeando'}]}
        self.assertEqual(self.estado(), pendente)
        # The route by itself (the gate would answer first for a case in the trash): the same refusal, and nothing new.
        for operacao, dados in (('exemplo-remover', {'caso': caso}), ('exemplo-recriar', {})):
            with self.subTest(operacao=operacao), self.assertRaises(ValueError) as recusa:
                self.rota('leitora.a', operacao, {**dados, 'requisicao_id': pedido()})
            self.assertEqual(str(recusa.exception), rotas.REMOCAO_PENDENTE)
        with self.assertRaises(autorizacao.Recusa):  # whose example it is comes first: another case is refused as ever
            self.rota('leitora.a', 'exemplo-remover', {'caso': 'alpha', 'requisicao_id': pedido()})
        self.assertEqual(len(na_lixeira(self.root, caso)), 1)
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        with self.assertLogs('vlado.primeiro_uso', 'WARNING'):
            self.assertEqual(self.acertar(), {'devolvidos': 1, 'removidos': 0})
        self.assertEqual(self.estado(), pronto)

    def test_a_remocao_confirmada_vale_mesmo_sem_concluir_e_o_exemplo_nao_renasce(self):
        caso = self.criar()['caso']
        with sem_concluir(), self.assertLogs('vlado', 'WARNING') as registro:
            resposta = self.remover(caso)  # no error: the example will not come back
        self.assertEqual(resposta['exemplo'], {'estado': 'removido'})
        self.assertTrue(linhas_do_log(registro, rf'Remoção do exemplo {caso} confirmada e não concluída \(ValueError em {LUGAR}, '
                                                rf'causada por OSError \(EIO\) em {LUGAR}\): fica registrada como removida, e a '
                                                r'próxima partida conclui o apagamento\.'), registro.output)
        self.assertFalse((self.root / 'casos' / caso).exists())
        self.assertIsNotNone(acesso.posse(self.root, caso)['apagada_em'])
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.leitora), [])
        self.assertEqual(self.estado(), {'estado': 'removido'})  # not ausente: with it the page sets the example up again
        self.assertEqual(apagamento.retomar(self.root)['concluidos'], 1)
        self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 0})
        self.assertEqual(self.estado(), {'estado': 'removido'})
        self.assertEqual(na_lixeira(self.root, caso), [])

    def test_o_recriar_segue_quando_a_remocao_do_anterior_foi_confirmada(self):
        caso = self.criar()['caso']
        with sem_concluir(), self.assertLogs('vlado', 'WARNING'):
            novo = self.chamar('leitora.a', 'exemplo-recriar', {'requisicao_id': pedido()})['exemplo']
        self.assertEqual(novo['estado'], 'pronto')
        self.assertNotEqual(novo['caso'], caso)
        self.assertIsNotNone(acesso.posse(self.root, caso)['apagada_em'])
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.leitora), [novo['caso']])
        self.assertEqual(apagamento.retomar(self.root)['concluidos'], 1)  # the old one concludes; the new one is untouched
        self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 0})
        self.assertEqual(self.estado()['caso'], novo['caso'])

    def test_a_partida_registra_a_remocao_confirmada_que_a_conta_nao_ficou_sabendo(self):
        """The deletion passed its point of no return and the removal was never recorded (the server stopped before it,
        or what the deletion left could not be read then): the start concludes the deletion and tells the account."""
        caso = self.criar()['caso']
        with sem_concluir(), self.assertLogs('vlado', 'WARNING'), self.assertRaises(ValueError) as recusa:
            exemplo.apagar_arquivos(self.root, caso, quem='teste')  # the deletion alone: nothing of the route's record
        self.assertEqual(str(recusa.exception), apagamento.CONFIRMADO_SEM_CONCLUIR)
        (item,) = na_lixeira(self.root, caso)
        self.assertEqual(self.estado(), {'estado': 'remocao_pendente',
                                         'apagamento_seguram': [{'item': item['id'], 'fase': 'removendo'}]})
        self.assertEqual(apagamento.retomar(self.root)['concluidos'], 1)
        self.assertEqual(self.estado(), {'estado': 'ausente'}, 'sem o acerto, a tela montaria o exemplo de novo')
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.leitora), [caso])
        # With something in the example's place (files put back by hand) the start records nothing.
        (self.root / 'casos' / caso).mkdir()
        self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 0})
        (self.root / 'casos' / caso).rmdir()
        with self.assertLogs('vlado.primeiro_uso', 'WARNING') as registro:
            self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 1})
        self.assertEqual(registro.output, [f'WARNING:vlado.primeiro_uso:Exemplo {caso} apagado de vez sem registro na conta: '
                                           'registrado como removido na partida.'])
        self.assertEqual(self.estado(), {'estado': 'removido'})
        self.assertIsNotNone(acesso.posse(self.root, caso)['apagada_em'])
        self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 0})
        self.assertEqual(self.estado('rep.a'), {'estado': 'ausente'})

    def test_a_partida_so_devolve_o_exemplo_inteiro_de_quem_ainda_o_tem(self):
        pronto = self.criar()
        caso = pronto['caso']
        # An example whose folder is not there, with no deletion of it confirmed, is not the start's to decide (no sweep
        # of orphans): it stays registered, and nothing is recorded.
        pasta = self.root / 'casos' / caso
        pasta.rename(self.root / 'fora')
        self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 0})
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.leitora), [caso])
        (self.root / 'fora').rename(pasta)
        por_na_lixeira(self.root, caso)
        por_na_lixeira(self.root, caso)  # each removal that did not end left its own item
        real = por_na_lixeira(self.root, 'alpha')  # a real case in the trash is its people's to restore, never the start's
        self.assertEqual(self.estado(), {'estado': 'remocao_pendente'})
        # The one a set-up was making is the set-up's to discard.
        exemplo.anotar(self.root, self.leitora, montando=caso)
        self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 0})
        exemplo.anotar(self.root, self.leitora, montando=None)
        # Without its mark in its place it is not whole, and neither with a mark that does not read (what the Coruja
        # measured, with the real register of accounts): one line for the example, which has two items in the trash.
        marca = self.root / 'casos' / caso / exemplo.MARCA
        marca.rename(marca.with_suffix('.fora'))
        self.fica(caso, exemplo.FICA_SEM_MARCA)
        marca.write_bytes(b'{')
        self.fica(caso, exemplo.FICA_MARCA_ILEGIVEL)
        marca.unlink()
        marca.with_suffix('.fora').rename(marca)
        # With a deletion of it still to settle it waits.
        with patch.object(apagamento, 'pendente', return_value=True):
            self.fica(caso, exemplo.FICA_POR_APAGAMENTO)
        # With the cadastro lock busy (another operation, another process) it waits too, and the start does not hang on
        # it: each item gives up after the wait it was told, never the 20 s of an operation.
        resposta = {}
        with cadastro._trava(self.root):
            outra = threading.Thread(target=lambda: resposta.update(self.acertar(espera=0.1)), daemon=True)
            outra.start()
            outra.join(15)
            self.assertFalse(outra.is_alive(), 'o acerto ficou esperando a trava de cadastro')
        self.assertEqual(resposta, {'devolvidos': 0, 'removidos': 0})
        self.assertEqual(rotas.acertar_exemplos.__defaults__, (None, 2.0), 'na partida, 2 s pela trava de cadastro por item')
        # It never stops the start: what fails is logged, each account apart, and the next start tries again.
        with patch.object(exemplo, 'itens_na_lixeira', side_effect=RuntimeError('falha de teste')), \
                self.assertLogs('vlado.primeiro_uso', 'ERROR') as registro:
            self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 0})
        self.assertEqual(linhas_do_log(registro, r'Exemplo da conta \w+ não acertado na partida \(RuntimeError em '
                                                 r'rotas_primeiro_uso\.py:\d+\); a próxima tenta de novo\.', 'ERROR'),
                         registro.output)
        self.assertTrue(registro.output)
        with patch.object(acesso, 'listar', side_effect=OSError(errno.EIO, 'Input/output error')), \
                self.assertLogs('vlado.primeiro_uso', 'ERROR') as registro:
            self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 0})
        self.assertEqual(linhas_do_log(registro, r'Exemplos não acertados na partida: as contas não foram lidas \(OSError '
                                                 r'\(EIO\) em rotas_primeiro_uso\.py:\d+\)\.', 'ERROR'), registro.output)
        self.assertEqual(len(registro.output), 1)
        self.assertEqual(len(na_lixeira(self.root, caso)), 2)
        # By the server's start itself, with accounts: both items leave the trash, and the real case stays there.
        registro = partida(self, self.root, modo=MODO)
        self.assertEqual(len([linha for linha in registro if DEVOLVIDO.format(caso) in linha]), 1)
        self.assertEqual([i['id'] for i in lixeira.ativos(self.root)], [real['id']])
        self.assertEqual(self.estado(), pronto)
        # The example the register no longer gives to the account (deleted with it, or already recorded as removed) stays.
        por_na_lixeira(self.root, caso)
        acesso.marcar_caso_apagado(self.root, caso)
        self.assertEqual(self.acertar(), {'devolvidos': 0, 'removidos': 0})
        self.assertEqual(len(na_lixeira(self.root, caso)), 1)
        self.assertEqual(self.estado(), {'estado': 'ausente'})


class ExemploLocalNaPartidaTest(unittest.TestCase):
    PRINCIPAL = {'papel': 'dono', 'conta': None, 'casos': None}

    def setUp(self):
        env = Ambiente()
        self.addCleanup(env.cleanup)
        self.root = env.root

    def chamar(self, operacao, dados):
        return base.executar(self.root, 'local', self.PRINCIPAL, operacao, dados, com_contas=False)

    def estado(self):
        return self.chamar('primeiro-uso-estado', {})['exemplo']

    def test_no_modo_local_o_exemplo_da_instalacao_espera_a_partida_e_volta(self):
        pronto = self.chamar('exemplo-criar', {'requisicao_id': pedido()})['exemplo']
        caso = pronto['caso']
        por_na_lixeira(self.root, caso)
        self.assertEqual(self.estado(), {'estado': 'remocao_pendente'})
        self.assertEqual(self.chamar('exemplo-criar', {'requisicao_id': pedido()})['exemplo'], {'estado': 'remocao_pendente'})
        for operacao, dados in (('exemplo-remover', {'caso': caso}), ('exemplo-recriar', {})):
            with self.subTest(operacao=operacao), self.assertRaises(ValueError) as recusa:
                self.chamar(operacao, {**dados, 'requisicao_id': pedido()})
            self.assertEqual(str(recusa.exception), rotas.REMOCAO_PENDENTE)
        self.assertEqual(sorted(p.name for p in (self.root / 'casos').glob('exemplo_*')), [caso], 'nenhum exemplo novo')
        with self.assertLogs('vlado.primeiro_uso', 'WARNING'):
            self.assertEqual(rotas.acertar_exemplos(self.root, False), {'devolvidos': 1, 'removidos': 0})
        self.assertEqual(self.estado(), pronto)
        # Set aside and not put back: there is no mark to read in its place, and the catalog still says whose it is.
        with a_meio() as separadas, self.assertLogs('vlado', 'WARNING'), self.assertRaises(ValueError) as recusa:
            self.chamar('exemplo-remover', {'caso': caso, 'requisicao_id': pedido()})
        self.assertEqual(str(recusa.exception), rotas.REMOCAO_PENDENTE)
        self.assertIn(f'casos/{caso}', separadas)
        (item,) = na_lixeira(self.root, caso)
        self.assertEqual(self.estado(), {'estado': 'remocao_pendente',
                                         'apagamento_seguram': [{'item': item['id'], 'fase': 'renomeando'}]})
        # One start of the server settles both, in this order: the deletion is undone, then the example leaves the trash.
        partida(self, self.root)
        self.assertEqual(na_lixeira(self.root, caso), [])
        self.assertEqual(self.estado(), pronto)
        # The confirmed removal is the account's last word at once here too (in the state: local mode has no register),
        # and what the start still has to conclude does not hide the example set up after it.
        with sem_concluir(), self.assertLogs('vlado', 'WARNING'):
            novo = self.chamar('exemplo-recriar', {'requisicao_id': pedido()})['exemplo']
        self.assertEqual(novo['estado'], 'pronto', novo)
        self.assertNotEqual(novo['caso'], caso)
        self.assertEqual(len(na_lixeira(self.root, caso)), 1, 'o anterior ainda espera a partida concluir')
        with sem_concluir(), self.assertLogs('vlado', 'WARNING'):
            self.assertEqual(self.chamar('exemplo-remover', {'caso': novo['caso'], 'requisicao_id': pedido()})['exemplo'],
                             {'estado': 'removido'})
        self.assertEqual(apagamento.retomar(self.root)['concluidos'], 2)
        self.assertEqual(rotas.acertar_exemplos(self.root, False), {'devolvidos': 0, 'removidos': 0})
        self.assertEqual(self.estado(), {'estado': 'removido'})
        self.assertEqual(lixeira.ativos(self.root), [])

    def test_no_modo_local_so_conta_o_exemplo_que_o_catalogo_e_a_marca_dizem_ser_da_instalacao(self):
        caso = self.chamar('exemplo-criar', {'requisicao_id': pedido()})['exemplo']['caso']
        por_na_lixeira(self.root, 'alpha')  # a real case in the trash says nothing of the example
        self.assertEqual(self.estado()['estado'], 'pronto')
        falso = 'exemplo_' + 'd' * 32  # an example's id and a copied mark, but not in the catalog as an example
        (self.root / 'casos' / falso).mkdir()
        (self.root / 'casos' / falso / exemplo.MARCA).write_bytes((self.root / 'casos' / caso / exemplo.MARCA).read_bytes())
        por_na_lixeira(self.root, falso)
        self.assertEqual(exemplo.itens_na_lixeira(self.root, rotas.CONTA_LOCAL, False), [])
        self.assertEqual(self.estado()['estado'], 'pronto')
        # The example of another account (the mark names it): not the installation's.
        item = por_na_lixeira(self.root, caso)
        self.assertEqual([i['id'] for i in exemplo.itens_na_lixeira(self.root, rotas.CONTA_LOCAL, False)], [item['id']])
        self.assertEqual(exemplo.itens_na_lixeira(self.root, 'a' * 16, False), [])
        marca = self.root / 'casos' / caso / exemplo.MARCA
        marca.rename(marca.with_suffix('.fora'))  # in its place with no mark to read: not whole, and it does not count
        self.assertEqual(exemplo.itens_na_lixeira(self.root, rotas.CONTA_LOCAL, False), [])
        marca.with_suffix('.fora').rename(marca)
        # A trash that cannot be read never breaks the reading of the state (the page's first request).
        with patch.object(lixeira, 'ativos', side_effect=ValueError('falha de teste')):
            self.assertEqual(exemplo.itens_na_lixeira(self.root, rotas.CONTA_LOCAL, False), [])
            self.assertEqual(self.estado()['estado'], 'pronto')
        self.assertEqual(rotas.acertar_exemplos(self.root, True), {'devolvidos': 0, 'removidos': 0})  # no accounts here
        self.assertEqual(len(na_lixeira(self.root, caso)), 1)
        # The start takes back the installation's example only: the real case and the false example stay in the trash.
        with self.assertLogs('vlado.primeiro_uso', 'WARNING'):
            self.assertEqual(rotas.acertar_exemplos(self.root, False), {'devolvidos': 1, 'removidos': 0})
        self.assertEqual(sorted(i['caso'] for i in lixeira.ativos(self.root)), ['alpha', falso])
        self.assertEqual(self.estado()['estado'], 'pronto')


if __name__ == '__main__':
    unittest.main()
