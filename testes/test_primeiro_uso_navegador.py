"""O primeiro uso e o tour num navegador de verdade contra o servidor de verdade (``primeiro-uso-estado``, ``exemplo-criar``; contrato do primeiro uso).

Uma redação com login (``local-contas``). O Chromium do Playwright entra como o dono (``qa_primeiro_uso.cjs``): o servidor monta a apuração de exemplo no primeiro
acesso, a tela entra nela com a pílula "Exemplo" e o tour começa sozinho; cada um dos seis passos abre o que mostra (a lista de documentos, a conversa semeada, o
achado conferido, a legenda dos sinais com o convite, o botão do dossiê); o Esc do menu Ajuda não pula o tour; "Terminar" grava visto e recarregar não recomeça; "Ver o
tour de novo" fora do exemplo leva ao exemplo. Com ``VLADO_CAPTURAS=<pasta>`` grava os PNGs. Sem Node ou sem o Playwright, o teste é pulado. Sem modelo e sem rede.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from auxiliar_node import requer_navegador_node
import acesso
from comum import escrever_json, ler_json
import exemplo
from fixture_achados import Ambiente
from interface_pesquisa import Servidor
from test_acesso import SENHA, hasher_rapido


@requer_navegador_node
class PrimeiroUsoNoNavegadorTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        Ambiente(self.root)  # os prompts que a montagem do exemplo confere (e um caso real, 'alpha')
        escrever_json(self.root / 'configuracao.json', {**ler_json(self.root / 'configuracao.json'), 'provedor': 'anthropic', 'modelo_preferido': None, 'max_tokens_saida': 4096})
        env = patch.dict(os.environ, {'VLADO_ACESSO': '', 'VLADO_AMBIENTE': '', 'VLADO_CONFIAR_PROXY': '', 'ANTHROPIC_API_KEY': '',
                                      'OPENAI_API_KEY': '', 'VLADO_SEGREDOS': ''})
        env.start()
        self.addCleanup(env.stop)
        hasher_rapido(self)
        acesso.limpar_limites()
        acesso.criar_primeiro_admin(self.root, 'Editora', 'editora', SENHA)

    def servir(self, instalacao_nova=True):
        """``instalacao_nova``: a primeira subida desta versão já gravada como numa instalação sem apuração real, e a conta segue a regra do primeiro acesso. Sem isso, a raiz com o caso
        ``alpha`` é de quem já usava a Mesa, e a conta fica ``dispensado``."""
        if instalacao_nova:
            exemplo.primeira_subida(self.root, [], com_apuracao=False)
        self.server = Servidor(('127.0.0.1', 0), self.root, modo='local-contas')
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(3)))

    def rodar(self, **extra):
        porta = self.server.server_port
        entrada = {'porta': porta, 'origem': f'http://127.0.0.1:{porta}', 'login': 'editora', 'senha': SENHA, **extra}
        if os.environ.get('VLADO_CAPTURAS'):
            entrada['capturas'] = os.environ['VLADO_CAPTURAS']
        with patch.object(acesso, 'TENTATIVAS_IP_MINUTO', 10000):
            processo = subprocess.run(['node', str(Path(__file__).with_name('qa_primeiro_uso.cjs')), json.dumps(entrada)],
                                      capture_output=True, text=True, encoding='utf-8', timeout=420, cwd=RAIZ)
        self.assertEqual(processo.returncode, 0, (processo.stdout + processo.stderr)[-3500:])
        return json.loads(processo.stdout.strip().splitlines()[-1])

    def test_exemplo_e_tour_de_ponta_a_ponta(self):
        self.servir()
        self.assertEqual(set(self.rodar()), {'1440-light', '375-light'})

    def test_quem_escolhe_outra_apuracao_durante_o_preparo_fica_nela(self):
        self.servir()
        self.assertEqual(self.rodar(escolha=True), {'escolha': 'ok'})
        estados = ler_json(self.root / exemplo.ESTADO)['contas']
        self.assertEqual([e.get('tour') for e in estados.values()], ['pulado'])

    def test_quem_ja_usava_a_mesa_nada_abre_sozinho_e_a_ajuda_oferece_o_exemplo_e_o_tour(self):
        self.servir(instalacao_nova=False)
        self.assertEqual(self.rodar(dispensado=True), {'dispensado': 'ok'})
        estados = ler_json(self.root / exemplo.ESTADO)['contas']
        self.assertEqual([(e.get('dispensado'), e.get('tour')) for c, e in estados.items() if c != 'local'], [(None, 'pulado')])


if __name__ == '__main__':
    unittest.main()
