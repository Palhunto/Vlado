"""Travas da conversa, camada a (item 13): a arquitetura, que já existe, vira teste de regressão.

A proteção real é o que o agente não consegue fazer. Pela Regra de Dois, o modelo lê conteúdo não confiável e dados
sensíveis, então nunca recebe a terceira propriedade, comunicar para fora:
- uma só ferramenta, de leitura do corpus congelado, mais guardar; nenhuma de web, e-mail, webhook ou shell;
- o servidor tira caso e rodada da sessão, nunca dos argumentos do modelo;
- a CSP só aceita imagem do próprio site (a resposta é exibida com links e imagens inertes).
Sem modelo e sem rede.
"""
import inspect
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import codex_apuracao  # noqa: E402
import interface_pesquisa  # noqa: E402
from codex_apuracao import ACTIVE  # noqa: E402
from agente_fluxo_fixture import esperar, PRAZO_DA_PREPARACAO_S  # noqa: E402
import test_codex_integracao as base  # noqa: E402

ACOES = {'cobertura', 'buscar', 'ler', 'texto', 'imagem', 'guardar'}
PARA_FORA = re.compile(r'web|http|url|e-?mail|webhook|shell|exec|fetch|navega|enviar|send', re.I)


class FerramentasTest(unittest.TestCase):
    def test_uma_so_ferramenta_de_leitura_e_guardar(self):
        self.assertEqual([t['name'] for t in codex_apuracao.TOOLS], ['consultar_acervo'])
        esquema = codex_apuracao.TOOLS[0]['inputSchema']
        self.assertIs(esquema['additionalProperties'], False)
        self.assertEqual(set(esquema['properties']['acao']['enum']), ACOES)
        self.assertFalse({'caso', 'rodada', 'conversa', 'organizacao', 'conta', 'url', 'caminho'} & set(esquema['properties']),
                         'o modelo não escolhe caso, rodada nem destino')
        self.assertFalse([n for n in esquema['properties'] if PARA_FORA.search(n)])
        self.assertFalse([a for a in esquema['properties']['acao']['enum'] if PARA_FORA.search(a)])

    def test_a_csp_so_aceita_imagem_do_proprio_site(self):
        fonte = inspect.getsource(interface_pesquisa)
        csp = re.findall(r"Content-Security-Policy', \"([^\"]+)\"", fonte)
        self.assertTrue(csp)
        for politica in csp:
            diretivas = dict(d.strip().split(' ', 1) for d in politica.split(';') if ' ' in d.strip())
            self.assertEqual(diretivas['img-src'], "'self' blob:")
            self.assertEqual(diretivas['default-src'], "'self'")
            self.assertNotIn('http', politica)


class SessaoTest(unittest.TestCase):
    """Na conversa de alpha, o modelo pede beta nos argumentos: o servidor responde só com alpha."""
    setUp = base.CodexIntegrationTest.setUp
    tool = base.CodexIntegrationTest.tool

    def test_caso_e_rodada_vem_da_sessao_nunca_dos_argumentos(self):
        identificador = self.manager.perguntar({'caso': 'alpha', 'pergunta': 'Pergunta técnica sintética.'})['conversa']
        meta = lambda: self.manager.contexts[identificador]['meta']
        esperar(lambda: meta().get('turn_id') or meta()['estado'] not in ACTIVE, PRAZO_DA_PREPARACAO_S)
        self.assertEqual(self.tool(identificador, 'buscar', consulta='Betabetico')['retornados'], 0)
        for extra in ({'caso': 'beta'}, {'rodada': 'R001', 'caso': 'beta'}, {'caso': '../beta'}):
            with self.subTest(extra=extra):
                try:
                    resposta = self.tool(identificador, 'buscar', consulta='Betabetico', **extra)
                except ValueError:
                    continue  # recusar também serve: o que não pode é trazer beta
                self.assertEqual((resposta['caso_id'], resposta['retornados']), ('alpha', 0))
                self.assertFalse(resposta.get('resultados'))
        alpha = self.tool(identificador, 'buscar', consulta='Alfabeto', caso='beta')
        self.assertGreater(alpha['retornados'], 0, 'a busca segue no caso da sessão')
        self.assertTrue(all(r['referencia'] for r in alpha['resultados']))
        self.assertEqual(meta()['caso'], 'alpha')


if __name__ == '__main__':
    unittest.main()
