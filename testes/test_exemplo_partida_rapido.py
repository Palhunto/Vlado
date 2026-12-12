"""O exemplo cuja remoção não terminou (decisão do Maestro de 04/12/2026; CONTRATO_PRIMEIRO_USO, seções 1 e 3), nos
testes curtos: o apagamento confirmado de um caso (``apagamento.caso_confirmado`` e ``exemplo.remocao_confirmada``) e o
que as linhas de ``vlado.primeiro_uso`` dizem de um erro (deploy/MONITORAMENTO.md).

Os testes curtos, sem montagem do exemplo, ficam aqui, na suíte rápida. Os que montam o exemplo (cerca de 16 s cada no
Windows) estão em ``test_exemplo_partida``, na suíte lenta. Só dados sintéticos, sem modelo e sem rede.
"""
import errno
import inspect
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import acesso  # noqa: E402
import apagamento  # noqa: E402
import exemplo  # noqa: E402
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
        self.assertEqual(len(re.findall(r'^- `', self.guia, re.M)), 6, 'seis linhas, cada uma com o que fazer')


if __name__ == '__main__':
    unittest.main()
