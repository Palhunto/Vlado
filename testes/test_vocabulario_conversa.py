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
        with patch.dict(sys.modules, {'pypdf': None}):
            fonte = Path(extrair_pdf.__file__).read_text(encoding='utf-8')
        self.assertNotIn('Codex', fonte.split('def ', 1)[0] + fonte, 'a mensagem não manda ninguém ao runtime do Codex')
        self.assertIn('A leitura de PDF não está disponível neste servidor. Peça a quem administra a Mesa para instalar as dependências de `requirements.txt`.', fonte)


if __name__ == '__main__':
    unittest.main()
