"""Os ganchos do livro de registros (P66): a passada na subida do servidor e a ativação na criação da apuração.

A subida: ``interface_pesquisa.servir`` chama ``livro_ativacao.subida`` logo depois de ``apagamento.retomar_na_partida``, com a resposta dela, e
imprime as linhas da partida; o livro nunca impede o servidor de subir. A criação: ``cadastrar_documentos.publicar`` ativa a apuração nova (por
``caso_criado``), seja pela linha de comando, pela fila de envio da Mesa (inclusive quando ela retoma uma publicação cortada) ou pelo exemplo do
primeiro uso. Com a função de apagamento de verdade, sem falsos do livro. Dados sintéticos; sem rede e sem modelo.
"""
import contextlib
import io
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cadastrar_documentos  # noqa: E402
import exemplo  # noqa: E402
import extrair_pdf  # noqa: E402
import fila_extracao  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
import fonte_protegida  # noqa: E402
import interface_pesquisa  # noqa: E402
import livro_ativacao  # noqa: E402
import livro_registros  # noqa: E402
import trava_cadastro  # noqa: E402


class Servidor:
    """O mínimo que ``servir`` usa: serve uma vez e encerra. Sem contas e sem gerenciador de conversas, que a partida
    passa ao acerto do exemplo de primeiro uso (``rotas_primeiro_uso.acertar_exemplos``)."""

    com_contas = False
    conversas = None

    def __init__(self, root, ordem):
        self.root, self.ordem = root, ordem

    def serve_forever(self):
        self.ordem.append('servir')

    def encerrar(self, prazo):
        return True

    def pedir_encerramento(self):
        pass


class SubidaNoServidorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'casos' / 'alpha').mkdir(parents=True)
        livro_registros.esquecer_cache()
        self.addCleanup(livro_registros.esquecer_cache)

    def servir(self, retomado, ordem, **trocas):
        def retomar(root):
            ordem.append('retomar')
            return retomado
        erro = io.StringIO()
        with mock.patch.object(interface_pesquisa.apagamento, 'retomar_na_partida', retomar), \
                mock.patch.object(interface_pesquisa.apagamento, 'avisos_da_subida', return_value=[]), \
                contextlib.ExitStack() as pilha, contextlib.redirect_stderr(erro), contextlib.redirect_stdout(io.StringIO()):
            for nome, valor in trocas.items():
                pilha.enter_context(mock.patch.object(livro_ativacao, nome, valor))
            interface_pesquisa.servir(Servidor(self.root, ordem), prazo=1)
        return erro.getvalue()

    def test_servir_chama_a_subida_do_livro_depois_da_retomada_com_a_resposta_dela_e_imprime_as_linhas(self):
        ordem, retomado = [], {'desfeitos': 0, 'concluidos': 0, 'ilegiveis': 0}

        def subida(root, resposta):
            ordem.append(('subida', root, resposta))
            return ['Partida: linha do livro (teste).']
        saida = self.servir(retomado, ordem, subida=subida)
        self.assertEqual(ordem, ['retomar', ('subida', self.root, retomado), 'servir'])
        self.assertIn('Partida: linha do livro (teste).', saida)

    def test_a_primeira_subida_de_verdade_ativa_a_apuracao_que_ja_existia(self):
        ordem = []
        self.assertEqual(self.servir({'desfeitos': 0, 'concluidos': 0, 'ilegiveis': 0}, ordem), '')
        self.assertEqual(ordem, ['retomar', 'servir'])
        self.assertEqual(livro_ativacao.estado_do_caso(self.root, 'alpha')['estado'], 'ativo')
        self.assertEqual(livro_ativacao.ler_ficha(self.root, 'alpha')[1]['por'], 'primeira_passada')
        self.assertEqual(livro_ativacao.ler_ajustes(self.root)[0], 'ok')
        self.assertFalse(trava_cadastro.em_uso_neste_processo(self.root))

    def test_sem_a_retomada_do_apagamento_a_passada_nao_roda_e_a_partida_diz_que_a_ativacao_esta_pendente(self):
        ordem = []
        saida = self.servir(None, ordem)
        self.assertIn('servir', ordem)
        self.assertEqual(livro_ativacao.estado_do_caso(self.root, 'alpha')['estado'], 'inativo')
        self.assertIn('Partida: ativação do livro de registros pendente: 1 apuração(ões) sem ficha.', saida)

    def test_a_falha_do_livro_na_subida_nao_impede_o_servidor(self):
        ordem = []
        with self.assertLogs('vlado.livro', 'ERROR') as erro:
            saida = self.servir({'desfeitos': 0, 'concluidos': 0, 'ilegiveis': 0}, ordem,
                                passada_da_subida=mock.Mock(side_effect=OSError(28, 'disco cheio')))
        self.assertEqual(ordem, ['retomar', 'servir'])
        self.assertIn('OSError 28', erro.output[0])
        self.assertIn('Partida: ativação do livro de registros pendente: 1 apuração(ões) sem ficha, desde', saida)
        self.assertEqual(livro_ativacao.estado_do_caso(self.root, 'alpha')['estado'], 'inativo')


class CriacaoDaApuracaoTest(unittest.TestCase):
    def setUp(self):
        self.env = Ambiente()
        self.addCleanup(self.env.cleanup)
        self.root = self.env.root
        livro_registros.esquecer_cache()
        self.addCleanup(livro_registros.esquecer_cache)
        origem = Path(tempfile.mkdtemp(prefix='livro_ganchos_'))
        self.addCleanup(shutil.rmtree, origem, True)
        self.arquivo = origem / 'nota.txt'
        self.arquivo.write_text('Texto sintético para o livro de registros.\n', encoding='utf-8')

    def criar(self, caso='nova'):
        return cadastrar_documentos.cadastrar(self.root, caso, [self.arquivo], titulo='Apuração sintética', natureza='sinteticos',
                                              novo=True)

    def primeira_passada(self):
        with trava_cadastro.trava(self.root, operacao='teste'):
            livro_ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual(livro_ativacao.ler_ajustes(self.root)[0], 'ok')

    def test_a_apuracao_criada_nasce_com_o_livro_ativo_e_nada_protegido(self):
        self.primeira_passada()
        self.criar()
        self.assertEqual(livro_ativacao.estado_do_caso(self.root, 'nova')['estado'], 'ativo')
        self.assertEqual(livro_ativacao.ler_ficha(self.root, 'nova')[1]['por'], 'caso_criado')
        self.assertEqual(livro_ativacao.problemas_de(self.root, 'nova', 'origens'), [])
        self.assertEqual(fonte_protegida.protegidos(self.root, 'nova'), frozenset())

    def test_antes_da_primeira_passada_a_apuracao_criada_tambem_nasce_ativa_e_a_passada_nao_a_toca(self):
        self.criar()
        ficha = livro_ativacao.ler_ficha(self.root, 'nova')[1]
        self.primeira_passada()
        self.assertEqual(livro_ativacao.ler_ficha(self.root, 'nova')[1], ficha)
        self.assertEqual(livro_ativacao.estado_do_caso(self.root, 'nova')['estado'], 'ativo')

    def test_mais_documentos_numa_apuracao_que_ja_existe_nao_a_ativam(self):
        with mock.patch.object(cadastrar_documentos, 'ativar_livro_da_apuracao'):
            self.criar()  # criada antes dos ganchos
        outro = self.arquivo.with_name('outra.txt')
        outro.write_text('Outro texto sintético.\n', encoding='utf-8')
        with mock.patch.object(livro_ativacao, 'ativar_caso', wraps=livro_ativacao.ativar_caso) as ativar:
            recibo = cadastrar_documentos.cadastrar(self.root, 'nova', [outro], natureza='sinteticos')
        self.assertEqual(recibo['novos'], 1)
        ativar.assert_not_called()
        self.assertEqual(livro_ativacao.ler_ficha(self.root, 'nova')[0], 'ausente')

    def test_a_ativacao_que_falha_na_criacao_nao_desfaz_a_apuracao_e_vai_ao_log_sem_o_id(self):
        """Antes da primeira passada a apuração fica inativa, como antes do livro (e a passada a ativa); depois dela, fechada: todos os documentos
        protegidos até o operador, de propósito (item 4 da proposta aprovada)."""
        negado = PermissionError(13, 'negado', 'casos/nova/livro')
        with mock.patch.object(livro_ativacao, 'ativar_caso', side_effect=negado), self.assertLogs('vlado.livro', 'ERROR') as erro:
            recibo = self.criar()
        self.assertEqual(recibo['novos'], 1)
        self.assertTrue((self.root / 'casos' / 'nova' / 'manifesto.json').is_file())
        self.assertIn('a apuração foi criada sem o livro ativo (PermissionError 13)', erro.output[0])
        self.assertNotIn('nova', erro.output[0])
        self.assertEqual(livro_ativacao.estado_do_caso(self.root, 'nova')['estado'], 'inativo')
        self.primeira_passada()
        self.assertEqual(livro_ativacao.estado_do_caso(self.root, 'nova')['estado'], 'ativo')
        with mock.patch.object(livro_ativacao, 'ativar_caso', side_effect=negado), self.assertLogs('vlado.livro', 'ERROR'):
            self.criar('outra')
        self.assertEqual(livro_ativacao.estado_do_caso(self.root, 'outra')['estado'], 'nao_ativado')
        self.assertEqual(fonte_protegida.protegidos(self.root, 'outra'), frozenset({'D001'}))

    def test_a_fila_que_retoma_uma_publicacao_cortada_ativa_a_apuracao_nova_que_ficou_sem_ficha(self):
        """A queda entre a publicação e a ficha: a fila retoma o lote já publicado e completa a ativação, uma vez só."""
        plano = cadastrar_documentos.planejar(self.root, 'nova', [self.arquivo], titulo='Apuração sintética', natureza='sinteticos',
                                              novo=True, fontes_web=cadastrar_documentos.fontes_web_mod.definir_modo())
        with mock.patch.object(cadastrar_documentos, 'ativar_livro_da_apuracao'):
            cadastrar_documentos.executar_plano(self.root, plano)  # publicada; a queda veio antes da ficha
        self.assertEqual(livro_ativacao.ler_ficha(self.root, 'nova')[0], 'ausente')
        for _ in range(2):
            with trava_cadastro.trava(self.root, operacao='teste'):
                recibo = fila_extracao.publicar_lote(self.root, plano, None, {})
            self.assertEqual(recibo['caso_id'], 'nova')
            self.assertEqual(livro_ativacao.estado_do_caso(self.root, 'nova')['estado'], 'ativo')
        self.assertEqual(livro_ativacao.ler_ficha(self.root, 'nova')[1]['por'], 'caso_criado')


class ExemploDoPrimeiroUsoTest(unittest.TestCase):
    def test_o_exemplo_nasce_com_o_livro_ativo_e_nenhum_documento_protegido(self):
        """Item 5 da proposta aprovada: o exemplo nasce pelo publicar e é ativado como qualquer apuração nova; o pacote não traz origens."""
        env = Ambiente()
        self.addCleanup(env.cleanup)
        livro_registros.esquecer_cache()
        self.addCleanup(livro_registros.esquecer_cache)
        caso = exemplo.montar(env.root, 'conta-sintetica', mapear=extrair_pdf.mapa_pdf)['caso']
        self.assertEqual(livro_ativacao.estado_do_caso(env.root, caso)['estado'], 'ativo')
        self.assertEqual(livro_ativacao.ler_ficha(env.root, caso)[1]['por'], 'caso_criado')
        self.assertEqual(livro_ativacao.problemas_de(env.root, caso, 'origens'), [])
        self.assertEqual(fonte_protegida.protegidos(env.root, caso), frozenset())


if __name__ == '__main__':
    unittest.main()
