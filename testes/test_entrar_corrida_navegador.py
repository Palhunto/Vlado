"""Os formulários com senha da página Entrar não deixam a senha ir na URL, nem com a API lenta.

Achado da Sonda em 12/12, investigando duas falhas intermitentes de login no QA de navegador da candidata 7eb5b1d8
(qa_custo_estimativa.cjs e qa_primeiro_uso.cjs): `entrar.js` só ligava o envio do `#entrar-form` depois de
esperar /api/sessao e /api/entrada, e o form não tinha `method`. Quem enviava antes disso (o teste, ou uma pessoa
rápida ou o preenchimento automático com o servidor lento) disparava o envio nativo do navegador, um GET para
`/entrar?username=...&password=...`: a senha ia para a URL e ficava no histórico do navegador, e o login não
acontecia. Log de acesso e Referer não a guardavam: o Caddy apaga a URI do log, a Mesa não escreve a linha do pedido
e a página usa Referrer-Policy no-referrer. O `#ativar-form` tinha a mesma corrida, atrás de /api/ativacao-consultar.

`qa_entrar_corrida.cjs` serve a interface/ do disco numa origem sintética, simula a API com a rota da página
atrasada e envia logo, como a pessoa rápida. Em cada cenário: nenhum segredo em URL nenhuma (final, navegação
ou pedido) e o envio chega ao fim. Cenários: entrar (clique, com /api/entrada lenta e com /api/sessao lenta;
Enter), segundo fator, ativar, primeiro acesso, redefinir e esqueci a senha. Sem servidor, sem conta, sem rede.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from auxiliar_node import requer_navegador_node

CENARIOS = 8
ATRASO_MS = 1500


@requer_navegador_node
class EntrarComApiLentaTest(unittest.TestCase):
    def test_nenhuma_senha_na_url_e_o_envio_chega_ao_fim(self):
        entrada = {'raiz': str(RAIZ), 'atraso': ATRASO_MS}
        processo = subprocess.run(['node', str(Path(__file__).with_name('qa_entrar_corrida.cjs')), json.dumps(entrada)],
                                  capture_output=True, text=True, encoding='utf-8', timeout=300, cwd=RAIZ,
                                  env={**os.environ, 'NODE_PATH': str(RAIZ / '.ferramentas' / 'node' / 'node_modules')})
        resultados = [json.loads(linha) for linha in processo.stdout.splitlines() if linha.startswith('{"cenario"')]
        self.assertEqual(len(resultados), CENARIOS, (processo.stdout + processo.stderr)[-3000:])
        for resultado in resultados:
            with self.subTest(cenario=resultado['cenario']):
                self.assertEqual(resultado['problemas'], [])
        self.assertEqual(processo.returncode, 0, (processo.stdout + processo.stderr)[-3000:])


if __name__ == '__main__':
    unittest.main()
