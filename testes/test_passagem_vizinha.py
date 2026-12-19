"""Linha da página fora da passagem lida (rodada paga de 18/12, PDF de texto nativo com nota de rodapé na linha 41).

O índice corta cada página em passagens de 40 linhas com 4 de sobreposição (1-40, 37-76...). O ler da passagem 1-40 mostra a
página inteira, a linha 41 incluída, mas só as linhas 1 a 40 se citam com a referência dela. A recusa dizia «busque a passagem
que contém essas linhas», sem dizer qual; o ler não aceita linha nem limite e a ação texto não lê PDF: o modelo releu a mesma
passagem, desistiu da citação e a etapa estourou o tempo. Agora a recusa nomeia a passagem que contém as linhas (ou as passagens
para dividir o trecho) e o ler diz as passagens vizinhas da mesma página. Só dados sintéticos; sem modelo e sem rede.
"""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'scripts'), str(Path(__file__).resolve().parent)]
from comum import PARTES, escrever_json, fluxo_esperado, manifesto_prompts  # noqa: E402
from criar_caso import criar_caso  # noqa: E402
from indice_sqlite import cobertura, ler_passagem, pesquisar  # noqa: E402
from nova_rodada import criar_rodada  # noqa: E402
from registros_achados import CitacaoRecusada, conferir_evidencia  # noqa: E402
from selecionar_caso import selecionar  # noqa: E402
import cadastrar_documentos as cadastro  # noqa: E402
from agente_fluxo_fixture import encerrar_gerenciador  # noqa: E402
from codex_apuracao import Conversas, para_o_modelo  # noqa: E402
from comum import ler_json  # noqa: E402
import fluxo_codex  # noqa: E402
import test_codex_integracao as integracao  # noqa: E402

NOTA = 'Nota de rodape sintetica numero 39 sobre o prazo inventado.'


def linha(i):
    return NOTA if i == 41 else f'Paragrafo sintetico de relatorio linha {i} com texto corrido.'


def _pdf(destino, paginas):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    tela = canvas.Canvas(str(destino), pagesize=A4, invariant=1)
    for quantas in paginas:
        tela.setFont('Helvetica', 8)
        for i in range(1, quantas + 1):
            tela.drawString(40, A4[1] - 30 - i * 17, linha(i))
        tela.showPage()
    tela.save()


class PassagemVizinhaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls.temp.name)
        (root / 'prompts').mkdir()
        for nome in PARTES:
            (root / 'prompts' / nome).write_text('# Fixture sintética\n', encoding='utf-8')
        (root / 'prompts/FLUXO_COMPLETO.md').write_bytes(fluxo_esperado(root))
        escrever_json(root / 'prompts/manifesto_prompts.json', manifesto_prompts(root))
        (root / 'AGENTS.md').write_text('Fixture técnica.', encoding='utf-8')
        escrever_json(root / 'configuracao.json', {'caso_ativo': None, 'manifesto_ativo': None,
                      'maximo_documentos_inicial': 20, 'indice_sqlite': True, 'web_na_apuracao': False})
        _pdf(root / 'relatorio.pdf', (45, 12))  # página 1 com 45 linhas (nota na 41); página 2 com uma passagem só
        criar_caso(root, 'nota', 'Caso sintético', [root / 'relatorio.pdf'], 'sinteticos')
        selecionar(root, 'nota')
        criar_rodada(root, 'R001', 'Teste técnico sintético, sem pergunta editorial.', indice=True)
        selecionar(root, None)
        identidade = cobertura(root, 'nota', 'R001')
        cls.indice = {k: identidade[k] for k in ('indice_id', 'banco_sha256')}
        achados = pesquisar(root, 'nota', 'R001', 'paragrafo', limite=50)['resultados']
        pagina1 = sorted((h for h in achados if h['pagina_pdf'] == 1), key=lambda h: h['linha_inicio'])
        cls.primeira, cls.segunda = pagina1
        cls.outra_pagina = next(h for h in achados if h['pagina_pdf'] == 2)
        assert [(h['linha_inicio'], h['linha_fim']) for h in pagina1] == [(1, 40), (37, 45)], pagina1

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def evidencia(self, trecho, inicio, fim, hit):
        return {'id': 'E001', 'documento_id': hit['documento_id'], 'modo': 'indexada', 'original': hit['original'],
                'original_sha256': hit['original_sha256'], 'fonte_textual': hit['fonte_textual'],
                'fonte_sha256': hit['fonte_sha256'], 'indice': {'geracao': 'v1', 'referencia': hit['referencia'], **self.indice},
                'localizador': {'tipo': 'linhas', 'pagina_pdf': hit['pagina_pdf'], 'linha_inicio': inicio, 'linha_fim': fim,
                                'descricao': ''},
                'trecho': trecho, 'atribuicao': 'Fonte sintética', 'contexto': 'Teste.', 'limitacoes': 'Sintético.'}

    def conferir(self, *args):
        return conferir_evidencia(self.root, 'nota', 'R001', self.evidencia(*args))

    def recusa(self, *args):
        with self.assertRaises(CitacaoRecusada) as caught:
            self.conferir(*args)
        mensagem = str(caught.exception)
        self.assertNotIn('rodape', mensagem)  # o texto do documento nunca vai à recusa
        return mensagem

    def test_ler_mostra_a_linha_41_e_diz_a_passagem_vizinha(self):
        lido = ler_passagem(self.root, 'nota', 'R001', self.primeira['referencia'], registrar=False)
        self.assertEqual(lido['unidade_completa'][40]['texto'], NOTA)
        self.assertEqual(lido['passagens_vizinhas'], [{'referencia': self.segunda['referencia'], 'linha_inicio': 37,
                                                       'linha_fim': 45}])
        self.assertIn('Só as linhas 1 a 40', lido['aviso_passagens'])
        de_volta = ler_passagem(self.root, 'nota', 'R001', self.segunda['referencia'], registrar=False)
        self.assertEqual([v['linha_inicio'] for v in de_volta['passagens_vizinhas']], [1])
        sozinha = ler_passagem(self.root, 'nota', 'R001', self.outra_pagina['referencia'], registrar=False)
        self.assertNotIn('passagens_vizinhas', sozinha)  # página de uma passagem: o ler fica como antes
        self.assertNotIn('aviso_passagens', sozinha)

    def test_recusa_da_linha_41_nomeia_a_passagem_que_a_contem(self):
        mensagem = self.recusa(NOTA, 41, 41, self.primeira)
        self.assertTrue(mensagem.startswith('Intervalo fora da passagem indexada: a evidência cita as linhas 41 a 41, e a '
                                            'passagem lida vai da linha 1 à 40.'), mensagem)
        ref = self.segunda['referencia']
        self.assertIn(f'O trecho está nas linhas 41 a 41 da página, fora desta passagem; elas estão na passagem {ref} '
                      f'(linhas 37 a 45): cite a referência {ref} com as linhas 41 a 41', mensagem)
        self.assertNotIn('busque', mensagem)
        # O caminho que a recusa ensina funciona: a mesma evidência pela referência nomeada passa.
        self.assertEqual(self.conferir(NOTA, 41, 41, self.segunda)['evidencia']['trecho'], NOTA)
        # O mesmo quando o modelo declara as linhas da passagem lida (trecho literal fora dela).
        self.assertIn(f'elas estão na passagem {ref}', self.recusa(NOTA, 1, 40, self.primeira))

    def test_trecho_que_atravessa_as_duas_passagens_manda_dividir(self):
        trecho = ' '.join(linha(i) for i in range(35, 42))  # 35 está só na 1-40; 41 está só na 37-45
        mensagem = self.recusa(trecho, 35, 41, self.primeira)
        self.assertIn('fora desta passagem, e nenhuma passagem indexada as contém inteiras: divida o trecho em evidências',
                      mensagem)
        self.assertIn(f'{self.primeira["referencia"]} (linhas 1 a 40); {self.segunda["referencia"]} (linhas 37 a 45).',
                      mensagem)


class RessalvasDaAgulhaTest(unittest.TestCase):
    """R2 e R3 da Agulha na f886a0ed (18/12)."""

    def test_recusa_de_dividir_nomeia_no_maximo_quatro_passagens(self):
        import registros_achados
        passagens = [(f'{i:064x}', 1 + 36 * i, 40 + 36 * i) for i in range(84)]  # 84 passagens; 82 cobrem as linhas 50 a 2966
        frase, referencias = registros_achados._onde_citar((50, 2966), (1, 40), passagens)
        self.assertEqual(referencias, [p[0] for p in passagens[1:5]])
        self.assertIn(f'{passagens[4][0]} (linhas {passagens[4][1]} a {passagens[4][2]}); e mais 78 passagens adiante: um trecho '
                      'tão longo pede evidências menores, cada uma dentro de uma passagem.', frase)
        self.assertNotIn(passagens[5][0], frase)
        self.assertLess(len(frase), 1000)
        # Uma só a mais: no singular (N1 da Agulha na 2c246af2).
        frase, _ = registros_achados._onde_citar((50, 200), (1, 40), passagens)
        self.assertIn('; e mais 1 passagem adiante: um trecho', frase)
        # Até o teto, a lista inteira, como antes.
        frase, referencias = registros_achados._onde_citar((35, 41), (1, 40), passagens[:2])
        self.assertEqual((referencias, 'e mais' in frase), ([passagens[0][0], passagens[1][0]], False))

    def test_a_linha_da_retomada_tem_item_no_monitoramento(self):
        texto = (Path(__file__).resolve().parents[1] / 'deploy/MONITORAMENTO.md').read_text(encoding='utf-8')
        self.assertIn('`Retomada sem as passagens\n  vizinhas das leituras: índice ilegível.`', texto)
        self.assertIn('A retomada não segue com o que a busca deu', texto)


class NaConversaTest(unittest.TestCase):
    """O modelo só lê e cita as referências da conversa (hash de caso, rodada e passagem do índice), nunca as do índice: a
    vizinha que o ler diz e a passagem que a recusa nomeia têm de vir nessa forma e ser legíveis sem nova busca."""
    setUp = integracao.CodexIntegrationTest.setUp
    start = integracao.CodexIntegrationTest.start
    tool = integracao.CodexIntegrationTest.tool

    def test_vizinha_e_recusa_com_a_referencia_da_conversa_e_na_retomada(self):
        pasta = self.root / 'recebidos_nota'
        pasta.mkdir()
        (pasta / 'relatorio_longo.txt').write_text('\n'.join(linha(i) for i in range(1, 46)) + '\n', encoding='utf-8')
        cadastro.cadastrar(self.root, 'alpha', [pasta / 'relatorio_longo.txt'], natureza='sinteticos')
        documento = next(d['id'] for d in ler_json(self.root / 'casos/alpha/manifesto.json')['documentos']
                         if d['arquivo'].endswith('relatorio_longo.txt'))
        identificador = self.start()
        ctx = self.manager.contexts[identificador]
        caso, rodada = ctx['meta']['caso'], ctx['meta']['rodada']
        primeira = next(h for h in self.tool(identificador, 'buscar', consulta='paragrafo', documentos=[documento])['resultados']
                        if h['linha_inicio'] == 1)
        lido = self.tool(identificador, 'ler', referencia=primeira['referencia'])
        [vizinha] = lido['passagens_vizinhas']
        self.assertEqual((vizinha['linha_inicio'], vizinha['linha_fim']), (37, 45))
        self.assertEqual(vizinha['referencia'], fluxo_codex.referencia_da_conversa(caso, rodada, vizinha['referencia_sqlite']))
        # Citada sem ler, a recusa da evidência dá a chamada que a lê (teste pago de 19/12/2026: uma revisão terminou
        # incompleta com evidências de passagens vizinhas que nenhum ler abriu).
        with self.assertRaises(ValueError) as recusa:
            ctx['pipeline'].evidence({'referencia': vizinha['referencia']}, 'E001', 'A evidência 1 do achado A001')
        self.assertEqual(str(recusa.exception), 'A evidência 1 do achado A001 cita uma passagem desta rodada que não foi lida: '
                         f'leia com {{"acao": "ler", "referencia": "{vizinha["referencia"]}"}} antes de citar.')
        # Lê-se sem buscar de novo (antes: «Busque a passagem nesta rodada antes de ler/citar»).
        segunda = self.tool(identificador, 'ler', referencia=vizinha['referencia'])
        self.assertEqual(segunda['passagem']['linha_inicio'], 37)
        self.assertEqual(segunda['unidade_completa'][40]['texto'], NOTA)
        # A recusa que vai ao modelo nomeia a mesma referência da conversa, e não a do índice.
        hit = {**primeira, 'referencia': primeira['referencia_sqlite']}
        identidade = cobertura(self.root, caso, rodada)
        evidencia = {'id': 'E001', 'documento_id': hit['documento_id'], 'modo': 'indexada', 'original': hit['original'],
                     'original_sha256': hit['original_sha256'], 'fonte_textual': hit['fonte_textual'],
                     'fonte_sha256': hit['fonte_sha256'],
                     'indice': {'geracao': 'v1', 'referencia': hit['referencia'], 'indice_id': identidade['indice_id'],
                                'banco_sha256': identidade['banco_sha256']},
                     'localizador': {'tipo': 'linhas', 'pagina_pdf': None, 'linha_inicio': 41, 'linha_fim': 41, 'descricao': ''},
                     'trecho': NOTA, 'atribuicao': 'Fonte sintética', 'contexto': 'Teste.', 'limitacoes': 'Sintético.'}
        with self.assertRaises(CitacaoRecusada) as caught:
            conferir_evidencia(self.root, caso, rodada, evidencia)
        mensagem = fluxo_codex.recusa_para_a_conversa(caught.exception, caso, rodada)
        self.assertIn(f'elas estão na passagem {vizinha["referencia"]} (linhas 37 a 45)', mensagem)
        self.assertNotIn(vizinha['referencia_sqlite'], mensagem)
        # inicio/limite no ler: o contrato fica (sem recusa), e o resultado diz que não valem (pedido do Maestro, 18/12).
        self.assertNotIn('aviso_intervalo', lido)
        for extra in ({'inicio': 41}, {'limite': 1}, {'inicio': 41, 'limite': 5}):
            with self.subTest(**extra):
                com = self.tool(identificador, 'ler', referencia=primeira['referencia'], **extra)
                self.assertEqual(com['aviso_intervalo'], 'ler devolve a passagem inteira; inicio/limite não valem aqui; '
                                                         'para as linhas seguintes use passagens_vizinhas')
                self.assertEqual((com['passagem']['linha_inicio'], com['passagem']['linha_fim']), (1, 40))
                self.assertIn('aviso_intervalo', para_o_modelo(com, 'ler', mock.Mock(enxuto=lambda: True)))
        # R1 da Agulha: o ler confere o índice uma vez só (um pedido() em volta de ler_passagem e passagens_das_unidades).
        # Arquivos com mais de 2 s (a folga do hash guardado no pedido), para o hash poder ser guardado.
        import os
        import time
        import comum
        velho = time.time() - 60
        for arquivo in (self.root / 'execucoes').rglob('*'):
            if arquivo.is_file():
                os.utime(arquivo, (velho, velho))
        contados, original = [], comum._hash_do_arquivo

        def contar(caminho):
            if Path(caminho).name == 'apuracao.sqlite':
                contados.append(caminho)
            return original(caminho)
        with mock.patch.object(comum, '_hash_do_arquivo', contar):
            self.tool(identificador, 'ler', referencia=primeira['referencia'])
        self.assertEqual(len(contados), 1, 'o banco do índice é conferido uma vez por ler')
        # Na retomada (outro processo), a vizinha segue legível.
        ctx['busy'] = False
        encerrar_gerenciador(self.manager)
        novo = Conversas(self.root, integracao.FakeServer)
        self.addCleanup(encerrar_gerenciador, novo)
        novo.eventos(identificador)
        novo._reconstruir(identificador)
        self.assertEqual(novo.contexts[identificador]['passages'].get(vizinha['referencia']), vizinha['referencia_sqlite'])


if __name__ == '__main__':
    unittest.main()
