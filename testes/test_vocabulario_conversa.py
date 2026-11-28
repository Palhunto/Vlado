"""Item 10 (PROD-11), a parte do servidor: o destino do convidado depois de entrar e a mensagem do recibo de cadastro sem "Codex" (componentes.md#vocabulario).

O endereço antigo continua abrindo na tela (testes/vocabulario_conversa.cjs); aqui só o que o servidor devolve para a pessoa ler ou seguir.
"""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import autorizacao
import extrair_pdf


class VocabularioConversaTest(unittest.TestCase):
    def test_destino_do_convidado_e_a_conversa(self):
        for papel in autorizacao.RESTRITOS:
            self.assertEqual(autorizacao.destino_inicial({'papel': papel, 'casos': ['alfa']}), '/?area=conversa&caso=alfa', papel)
            self.assertEqual(autorizacao.destino_inicial({'papel': papel, 'casos': []}), '/?area=conversa', papel)
            self.assertEqual(autorizacao.destino_inicial({'papel': papel, 'casos': ['alfa', 'beta']}), '/?area=conversa', 'com mais de uma apuração, ela escolhe')
        self.assertEqual(autorizacao.destino_inicial({'papel': 'dono', 'casos': ['alfa']}), '/')

    def test_apuracao_com_caracteres_especiais_segue_escapada(self):
        self.assertEqual(autorizacao.destino_inicial({'papel': 'leitor', 'casos': ['a b&c']}), '/?area=conversa&caso=a%20b%26c')

    def test_mensagem_do_leitor_de_pdf_ausente_fala_a_lingua_da_pessoa(self):
        """O caminho de verdade: extrair_pdf sem o pypdf (ImportError) devolve a mensagem que a pessoa lê no recibo, sem "Codex" nem nome de módulo."""
        import tempfile
        with tempfile.TemporaryDirectory() as pasta:
            origem = Path(pasta) / 'sem_leitor.pdf'
            origem.write_bytes(b'%PDF-1.4 bytes sinteticos so para exercitar a dependencia ausente')
            destino = Path(pasta) / 'derivados'     # a pasta dos derivados nasce na extração
            with patch.dict(sys.modules, {'pypdf': None}):    # import pypdf -> ImportError
                resultado = extrair_pdf.extrair_pdf(origem, 'D001', destino)
        mensagem = resultado['mensagem']
        self.assertEqual(mensagem, 'A leitura de PDF não está disponível neste servidor. Peça a quem administra a Mesa para instalar as dependências de `requirements.txt`.')
        for palavra in ('Codex', 'codex', 'pypdf', 'runtime', 'Python'):
            self.assertNotIn(palavra, mensagem, palavra)
        self.assertEqual(resultado.get('paginas_pdf'), None)


if __name__ == '__main__':
    unittest.main()
