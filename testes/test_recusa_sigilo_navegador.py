"""A recusa do servidor ao lote sem a confirmação do aviso de sigilo, num navegador de verdade contra o servidor de verdade (item 9; pedido do Maestro).

O caminho normal (a caixa à vista e a área bloqueada antes do envio) tem o seu teste; este é o da recusa: a tela acredita que um aviso de outra versão já foi
confirmado, o lote sai, o servidor recusa com aviso_sigilo_pendente e nada é cadastrado; a caixa volta com o erro, a pessoa a marca e o reenvio é aceito
(``qa_recusa_sigilo.cjs``). Sem Node ou sem o Playwright, o teste é pulado (e reprova com VLADO_EXIGIR_PLAYWRIGHT=1). Sem modelo e sem rede.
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
from comum import escrever_json, ler_json
from fixture_achados import Ambiente
from fixture_primeiro_uso import ja_passou
from interface_pesquisa import Servidor


@requer_navegador_node
class RecusaDeSigiloNoNavegadorTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        Ambiente(self.root)  # os prompts que a montagem confere
        escrever_json(self.root / 'configuracao.json', {**ler_json(self.root / 'configuracao.json'), 'provedor': 'anthropic', 'modelo_preferido': None, 'max_tokens_saida': 4096})
        env = patch.dict(os.environ, {'VLADO_ACESSO': '', 'VLADO_AMBIENTE': '', 'VLADO_CONFIAR_PROXY': '', 'ANTHROPIC_API_KEY': '', 'OPENAI_API_KEY': '', 'VLADO_SEGREDOS': ''})
        env.start()
        self.addCleanup(env.stop)
        ja_passou(self.root)
        self.server = Servidor(('127.0.0.1', 0), self.root)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(3)))

    def test_a_recusa_do_servidor_traz_a_caixa_de_volta_e_o_reenvio_e_aceito(self):
        porta = self.server.server_port
        entrada = {'porta': porta, 'origem': f'http://127.0.0.1:{porta}'}
        processo = subprocess.run(['node', str(Path(__file__).with_name('qa_recusa_sigilo.cjs')), json.dumps(entrada)],
                                  capture_output=True, text=True, encoding='utf-8', timeout=300, cwd=RAIZ)
        self.assertEqual(processo.returncode, 0, (processo.stdout + processo.stderr)[-3500:])
        self.assertEqual(json.loads(processo.stdout.strip().splitlines()[-1]), {'ok': True})


if __name__ == '__main__':
    unittest.main()
