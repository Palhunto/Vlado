"""A mudança da lista de sites fica presa à apuração em que nasceu (B1 da Coruja sobre o 9bab65d; item 12, P63), num navegador de verdade contra o servidor de verdade.

Duas apurações «Documentos e sites» (alfa e beta, dois sites cada); o navegador segura a resposta de ``fontes-web-sites`` (o servidor já aplicou a mudança) enquanto a pessoa troca de apuração
(``qa_varios_sites_troca.cjs``). Aqui se confere o que o servidor guardou: cada mudança foi para a apuração de onde o clique saiu, e nenhuma caiu na outra. Sem Node ou sem o Playwright, o
teste é pulado. Sem modelo e sem rede.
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
import cadastrar_documentos as cadastro
from comum import escrever_json, ler_json
from fixture_achados import Ambiente
from interface_pesquisa import Servidor
from test_acesso import SENHA, hasher_rapido


@requer_navegador_node
class VariosSitesTrocaDeApuracaoTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)   # PROVISÓRIO: o servidor de teste não espera a thread do exemplo (primeiro uso), que ainda usa casos/ ao limpar a pasta (WinError 32); sai quando a Viga fizer o server_close esperá-la
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        Ambiente(self.root)
        escrever_json(self.root / 'configuracao.json', {**ler_json(self.root / 'configuracao.json'), 'provedor': 'anthropic', 'modelo_preferido': None, 'max_tokens_saida': 4096})
        env = patch.dict(os.environ, {'VLADO_ACESSO': '', 'VLADO_AMBIENTE': '', 'VLADO_CONFIAR_PROXY': '', 'ANTHROPIC_API_KEY': '', 'OPENAI_API_KEY': '', 'VLADO_SEGREDOS': ''})
        env.start()
        self.addCleanup(env.stop)
        hasher_rapido(self)
        acesso.limpar_limites()
        conta = acesso.criar_primeiro_admin(self.root, 'Editora', 'editora', SENHA)
        fonte = self.root / 'fonte_sintetica.txt'
        fonte.write_text('Relatório sintético. Valor 123.\n', encoding='utf-8')
        for caso, rotulo in (('alfa', 'Alfa'), ('beta', 'Beta')):
            cadastro.cadastrar(self.root, caso, [fonte], novo=True, titulo=f'Apuração {rotulo}', natureza='sinteticos', modo_fontes='documentos_web',
                               dominio_permitido=[f'{caso}.exemplo.gov.br', f'{caso}2.exemplo.gov.br'])
            acesso.registrar_caso(self.root, caso, conta['id'])   # a apuração é da Editora, como se ela a tivesse criado pela Mesa
        self.server = Servidor(('127.0.0.1', 0), self.root, modo='local-contas')
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(3)))

    def sites(self, caso):
        return [s['dominio'] for s in ler_json(self.root / f'casos/{caso}/manifesto.json')['fontes_web']['sites']]

    def test_a_resposta_atrasada_nao_cai_na_outra_apuracao(self):
        porta = self.server.server_port
        entrada = {'porta': porta, 'origem': f'http://127.0.0.1:{porta}', 'login': 'editora', 'senha': SENHA}
        with patch.object(acesso, 'TENTATIVAS_IP_MINUTO', 10000):
            processo = subprocess.run(['node', str(Path(__file__).with_name('qa_varios_sites_troca.cjs')), json.dumps(entrada)],
                                      capture_output=True, text=True, encoding='utf-8', timeout=420, cwd=RAIZ)
        self.assertEqual(processo.returncode, 0, (processo.stdout + processo.stderr)[-3500:])
        # Cada mudança foi para a apuração de onde o clique saiu: Alfa ganhou alfa3 e a perdeu; Beta perdeu beta2 e ganhou beta3
        self.assertEqual(self.sites('alfa'), ['alfa.exemplo.gov.br', 'alfa2.exemplo.gov.br'])
        self.assertEqual(self.sites('beta'), ['beta.exemplo.gov.br', 'beta3.exemplo.gov.br'])
        for caso in ('alfa', 'beta'):
            historico = ler_json(self.root / f'casos/{caso}/manifesto.json')['fontes_web']['historico']
            self.assertTrue(all(h['dominio'] is None or h['dominio'].startswith(caso) for h in historico), historico)


if __name__ == '__main__':
    unittest.main()
