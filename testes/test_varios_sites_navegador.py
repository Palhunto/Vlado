"""Vários sites por apuração num navegador de verdade contra o servidor de verdade (item 12, P63; contrato 5.8.1).

A dona (primeiro admin, modo ``local-contas``) entra no Chromium do Playwright (``qa_varios_sites.cjs``): cria uma apuração «Documentos e sites» com dois sites pelo passo 1, envia o
primeiro documento e, no cartão «Sites da apuração», adiciona, remove (pelo diálogo) e desfaz, e vê a captura de fora da lista recusada. Aqui se confere o que o servidor guardou: a lista, a
versão (4) e o histórico (criada, incluído, removido, incluído), com o autor. Sem Node ou sem o Playwright, o teste é pulado. Sem modelo e sem rede.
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
from fixture_achados import Ambiente
from interface_pesquisa import Servidor
from test_acesso import SENHA, hasher_rapido


@requer_navegador_node
class VariosSitesNoNavegadorTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)   # PROVISÓRIO: o servidor de teste não espera a thread do exemplo (primeiro uso), que ainda usa casos/ ao limpar a pasta (WinError 32); sai quando a Viga fizer o server_close esperá-la
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        Ambiente(self.root)  # os prompts que a criação confere
        escrever_json(self.root / 'configuracao.json', {**ler_json(self.root / 'configuracao.json'), 'provedor': 'anthropic', 'modelo_preferido': None, 'max_tokens_saida': 4096})
        env = patch.dict(os.environ, {'VLADO_ACESSO': '', 'VLADO_AMBIENTE': '', 'VLADO_CONFIAR_PROXY': '', 'ANTHROPIC_API_KEY': '', 'OPENAI_API_KEY': '', 'VLADO_SEGREDOS': ''})
        env.start()
        self.addCleanup(env.stop)
        hasher_rapido(self)
        acesso.limpar_limites()
        acesso.criar_primeiro_admin(self.root, 'Editora', 'editora', SENHA)
        self.server = Servidor(('127.0.0.1', 0), self.root, modo='local-contas')
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(3)))

    def test_a_lista_de_sites_pela_tela(self):
        porta = self.server.server_port
        entrada = {'porta': porta, 'origem': f'http://127.0.0.1:{porta}', 'login': 'editora', 'senha': SENHA}
        if os.environ.get('VLADO_CAPTURAS'):
            entrada['capturas'] = os.environ['VLADO_CAPTURAS']
        with patch.object(acesso, 'TENTATIVAS_IP_MINUTO', 10000):
            processo = subprocess.run(['node', str(Path(__file__).with_name('qa_varios_sites.cjs')), json.dumps(entrada)],
                                      capture_output=True, text=True, encoding='utf-8', timeout=420, cwd=RAIZ)
        self.assertEqual(processo.returncode, 0, (processo.stdout + processo.stderr)[-3500:])
        caso = json.loads(processo.stdout.strip().splitlines()[-1])['caso']
        web = ler_json(self.root / f'casos/{caso}/manifesto.json')['fontes_web']
        self.assertEqual(web['modo'], 'documentos_web')
        self.assertEqual([(s['dominio'], s.get('apelido')) for s in web['sites']],
                         [('vilaserena.sp.gov.br', 'Prefeitura'), ('diariooficial.vilaserena.sp.gov.br', None), ('tce.sp.gov.br', 'Tribunal de Contas')])
        self.assertEqual(web['versao_dos_sites'], 4)
        self.assertEqual([h['acao'] for h in web['historico']], ['criada', 'incluido', 'removido', 'incluido'])
        self.assertEqual({h['por'] for h in web['historico'] if h['acao'] != 'criada'}, {'Editora'}, 'o nome da conta, nunca o que a tela mandou')
        self.assertEqual(web['historico'][0]['dominios'], ['vilaserena.sp.gov.br', 'diariooficial.vilaserena.sp.gov.br'])


if __name__ == '__main__':
    unittest.main()
