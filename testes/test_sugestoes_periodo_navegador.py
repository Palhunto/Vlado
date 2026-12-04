"""P98 (a): o período com todas as datas e o motivo de não haver sugestões, num navegador de verdade contra o servidor de verdade.

Sobre a apuração sintética de ``fixture_achados`` com os candidatos da IA gravados como a síntese grava, mais um acontecimento com período (duas datas: o início exato e o fim só com o
ano, aproximado). O Chromium abre a linha do tempo e confere as duas datas no cartão e no painel; depois os três quadros vazios mostram o motivo (o campo ``sem_candidatos`` de
``sugestoes-listar``, que aqui a rota do navegador põe na resposta, com um motivo hostil e uma entrada mais antiga; o caminho da síntese ao quadro, pelo servidor, está em
``test_sugestoes_motivo_navegador``) como texto, sem link, a 1440 e a 375 px, nos dois temas, com contraste AA medido (``qa_sugestoes_periodo.cjs``). Com ``VLADO_SAIDA_CAPTURAS=<pasta>`` as capturas ficam lá. Sem Node ou sem o Playwright, o teste é pulado (e reprova com ``VLADO_EXIGIR_PLAYWRIGHT=1``).
Dados sintéticos, sem modelo e sem rede.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from auxiliar_node import requer_navegador_node
import acesso
import registros_achados
import sugestoes_quadros as sq
from fixture_achados import Ambiente
from fixture_primeiro_uso import ja_passou
from interface_pesquisa import Servidor
from test_sugestoes_quadros import CANDIDATOS

CASO = 'alpha'
PERIODO = {'chave': 'C6', 'tipo': 'acontecimento', 'achado_id': 'A001', 'evidencias': ['E001', 'E003'],
           'campos': {'descricao': 'Vigência do contrato', 'datas': [
               {'tipo': 'vigencia_inicio', 'valor': '2025-03-10', 'fonte': 0},
               {'tipo': 'vigencia_fim', 'valor': '2026', 'aproximada': True, 'fonte': 0, 'observacao': 'o aditivo só dá o ano'}]}}


@requer_navegador_node
class SugestoesPeriodoEMotivoNoNavegadorTest(unittest.TestCase):
    def setUp(self):
        env, _ = Ambiente.copia_completa()
        self.addCleanup(env.cleanup)
        self.root = env.root
        dados, _ = registros_achados.carregar(self.root, CASO, 'R001', 'r2')
        sq.gravar(env.run(), dados, [*CANDIDATOS, PERIODO], '1.3.0')
        ja_passou(self.root)
        ambiente = patch.dict(os.environ, {'VLADO_ACESSO': '', 'VLADO_AMBIENTE': '', 'VLADO_CONFIAR_PROXY': '', 'VLADO_SEGREDOS': ''})
        ambiente.start()
        self.addCleanup(ambiente.stop)
        self.server = Servidor(('127.0.0.1', 0), self.root)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(3)))

    def test_periodo_e_motivo_nos_dois_temas(self):
        entrada = {'porta': self.server.server_port, 'caso': CASO}
        if os.environ.get('VLADO_SAIDA_CAPTURAS'):
            entrada['saida'] = os.environ['VLADO_SAIDA_CAPTURAS']
        with patch.object(acesso, 'TENTATIVAS_IP_MINUTO', 10000):
            processo = subprocess.run(['node', str(Path(__file__).with_name('qa_sugestoes_periodo.cjs')), json.dumps(entrada)],
                                      capture_output=True, text=True, encoding='utf-8', timeout=420, cwd=RAIZ)
        self.assertEqual(processo.returncode, 0, (processo.stdout + processo.stderr)[-3500:])
        resultado = json.loads(processo.stdout.strip().splitlines()[-1])
        self.assertEqual(sorted(resultado['quadros']), ['hipoteses', 'mapa', 'tempo'])
        self.assertGreaterEqual(resultado['menorContraste'], 4.5)


if __name__ == '__main__':
    unittest.main()
