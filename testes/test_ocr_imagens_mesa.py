"""PROD-06: o OCR de imagem avulsa pela Mesa.

A caixa "ler o texto das imagens" do envio (``ocr_imagens``, booleano estrito, no pedido e na linha de manifesto do envio em fluxo); o OCR roda na
extração, no trabalhador isolado. Sem o campo, roda quando o OCR está disponível neste computador (decisão do Maestro, 18/12); ``false`` desliga. O inventário traz a sonda "o OCR está disponível neste computador?" para a caixa vir desligada e com
explicação onde ele não há. Sem modelo e sem rede (o motor de OCR é simulado).
"""
import base64
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from PIL import Image

import interface_pesquisa
import rotas_documentos
from fixture_achados import Ambiente


def png_branco() -> bytes:
    saida = io.BytesIO()
    Image.new('RGB', (40, 20), (255, 255, 255)).save(saida, 'PNG')
    return saida.getvalue()


def envio(**extra):
    arquivo = {'nome': 'placa.png', 'base64': base64.b64encode(png_branco()).decode('ascii')}
    return {'caso': 'alpha', 'novo': False, 'arquivos': [arquivo], 'aviso_sigilo': rotas_documentos.VERSAO_AVISO, **extra}


SEM_OCR = {'disponivel': False}
COM_OCR = {'disponivel': True}
FALSO = {'motor': 'tesseract', 'versoes': {'tesseract': '5.x (simulado)'}, 'idiomas': 'por+eng', 'texto': 'Placa sintetica\nNumero 42', 'avisos': []}


class Base(unittest.TestCase):
    def setUp(self):
        env, _ = Ambiente.copia_completa()
        self.addCleanup(env.cleanup)
        self.root = env.root

    def documentos(self):
        manifesto = json.loads((self.root / 'casos/alpha/manifesto.json').read_text(encoding='utf-8'))
        return {d['nome_recebido']: d for d in manifesto['documentos']}


class EnvioComOcrTest(Base):
    def test_sem_o_campo_e_sem_ocr_neste_computador_a_imagem_entra_sem_ocr_como_antes(self):
        with patch('rotas_documentos.ocr_de_imagens', return_value=SEM_OCR), patch('ocr.reconhecer_imagem') as motor:
            recibo = rotas_documentos.receber_documentos(self.root, envio())
        motor.assert_not_called()
        self.assertNotIn('ocr_imagem', self.documentos()['placa.png'])
        self.assertEqual((recibo['ocr_imagens_resumo']['solicitado'], recibo['ocr_imagens_resumo']['sem_ocr']), (False, 1))

    def test_sem_o_campo_e_com_ocr_neste_computador_o_ocr_roda_e_marca_a_origem(self):
        with patch('rotas_documentos.ocr_de_imagens', return_value=COM_OCR), patch('ocr.reconhecer_imagem', return_value=FALSO) as motor:
            recibo = rotas_documentos.receber_documentos(self.root, envio())
        motor.assert_called_once()
        doc = self.documentos()['placa.png']
        self.assertEqual((doc['ocr_imagem']['estado'], doc['ocr_imagem']['origem'], doc['ocr_imagem']['motor']), ('extraido', 'ocr', 'tesseract'))
        self.assertEqual((doc['derivados'][0]['tipo'], doc['derivados'][0]['origem']), ('texto_ocr_imagem', 'ocr'))
        resumo = recibo['ocr_imagens_resumo']
        self.assertEqual((resumo['solicitado'], resumo['extraido'], resumo['decisao']), (True, 1, 'padrao'))
        # R1 da Coruja: o registro não diz que alguém pediu quando ninguém pediu (manifesto e cópia de trabalho)
        self.assertNotIn('pedido', doc['ocr_imagem']['metodo'])
        self.assertNotIn('pedido', (self.root / doc['derivados'][0]['arquivo']).read_text(encoding='utf-8'))

    def test_false_desliga_mesmo_com_ocr_neste_computador(self):
        with patch('rotas_documentos.ocr_de_imagens', return_value=COM_OCR), patch('ocr.reconhecer_imagem') as motor:
            recibo = rotas_documentos.receber_documentos(self.root, envio(ocr_imagens=False))
        motor.assert_not_called()
        self.assertNotIn('ocr_imagem', self.documentos()['placa.png'])
        self.assertEqual(recibo['ocr_imagens_resumo']['solicitado'], False)
        self.assertNotIn('decisao', recibo['ocr_imagens_resumo'])

    def test_com_a_marca_o_ocr_roda_marca_a_origem_e_o_recibo_diz_o_resultado_e_o_aviso(self):
        with patch('ocr.reconhecer_imagem', return_value=FALSO) as motor:
            recibo = rotas_documentos.receber_documentos(self.root, envio(ocr_imagens=True))
        motor.assert_called_once()
        doc = self.documentos()['placa.png']
        self.assertEqual((doc['ocr_imagem']['estado'], doc['ocr_imagem']['origem']), ('extraido', 'ocr'))
        self.assertEqual(doc['derivados'][0]['tipo'], 'texto_ocr_imagem')
        resumo = recibo['ocr_imagens_resumo']
        self.assertEqual((resumo['solicitado'], resumo['extraido'], resumo['pendente'], resumo['decisao']), (True, 1, 0, 'pedido'))
        self.assertIn('conferir no original', resumo['aviso'])

    def test_sem_tesseract_a_imagem_entra_pendente_com_mensagem_e_o_original_fica(self):
        import ocr
        config = {**ocr.configuracao(), 'habilitado': True, 'tesseract': None}
        with patch('ocr.configuracao', return_value=config):
            recibo = rotas_documentos.receber_documentos(self.root, envio(ocr_imagens=True))
        doc = self.documentos()['placa.png']
        self.assertEqual(doc['ocr_imagem']['estado'], 'pendente')
        self.assertIn('Tesseract nao encontrado', doc['ocr_imagem']['mensagem'])
        self.assertEqual(recibo['ocr_imagens_resumo']['pendente'], 1)

    def test_o_campo_e_booleano_estrito_e_nada_e_cadastrado_se_invalido(self):
        antes = (self.root / 'casos/alpha/manifesto.json').read_bytes()
        for valor in ('sim', 1, 0, None, [], 'true'):
            with self.subTest(valor=valor), self.assertRaisesRegex(ValueError, 'OCR de imagens inválida'):
                rotas_documentos.receber_documentos(self.root, envio(ocr_imagens=valor))
        self.assertEqual((self.root / 'casos/alpha/manifesto.json').read_bytes(), antes)

    def test_a_marca_chega_a_fila_de_extracao_que_roda_o_ocr_no_trabalhador_isolado(self):
        fila = MagicMock()
        fila.receber.return_value = 'lote1'
        fila.aguardar.return_value = {'estado': 'publicado'}
        rotas_documentos.receber_documentos(self.root, envio(ocr_imagens=True), fila=fila)
        self.assertIs(fila.receber.call_args.kwargs['ocr_imagens'], True)
        for sonda, esperado in ((SEM_OCR, False), (COM_OCR, True)):
            fila.reset_mock()
            with patch('rotas_documentos.ocr_de_imagens', return_value=sonda):
                rotas_documentos.receber_documentos(self.root, envio(), fila=fila)
            self.assertIs(fila.receber.call_args.kwargs['ocr_imagens'], esperado, 'sem o campo: o OCR roda onde está disponível')
            self.assertIs(fila.receber.call_args.kwargs['ocr_imagens_por_padrao'], True)

    def test_a_marca_vale_tambem_na_linha_de_manifesto_do_envio_em_fluxo(self):
        corpo = envio(ocr_imagens=True)
        arquivo = {'nome': 'placa.png', 'tamanho': len(png_branco())}
        fluxo = MagicMock()
        fluxo.restante = arquivo['tamanho']
        fila = MagicMock()
        fila.receber.return_value = 'lote2'
        fila.aguardar.return_value = {'estado': 'publicado'}
        manifesto = {k: v for k, v in corpo.items() if k != 'arquivos'}
        rotas_documentos.receber_documentos(self.root, {**manifesto, 'arquivos': [arquivo]}, fila=fila, fluxo=fluxo)
        self.assertIs(fila.receber.call_args.kwargs['ocr_imagens'], True)
        with self.assertRaisesRegex(ValueError, 'OCR de imagens inválida'):
            rotas_documentos.receber_documentos(self.root, {**manifesto, 'ocr_imagens': 'sim', 'arquivos': [arquivo]}, fila=fila, fluxo=fluxo)


class SondaTest(Base):
    def test_o_inventario_diz_se_o_ocr_de_imagens_esta_disponivel_e_por_que_nao(self):
        indisponivel = {'disponivel': False, 'motivo': 'Tesseract ou idiomas ausentes (por).', 'tesseract': {'disponivel': False}}
        with patch('ocr.diagnostico', return_value=indisponivel):
            resposta = interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})
        sonda = resposta['ocr_imagens']
        self.assertFalse(sonda['disponivel'])
        self.assertIn('As imagens serão guardadas, mas o texto delas não será lido', sonda['motivo'])
        self.assertIn('Tesseract ou idiomas ausentes (por)', sonda['motivo'])
        self.assertNotIn('..', sonda['motivo'])
        self.assertEqual((sonda['motivo_codigo'], sonda['idiomas_ausentes']), ('tesseract_ausente', []))
        self.assertIn('conferir no original', sonda['aviso'])
        with patch('ocr.diagnostico', return_value={'disponivel': True, 'motivo': None}):
            disponivel = interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})['ocr_imagens']
        self.assertEqual((disponivel['disponivel'], disponivel['motivo'], disponivel['motivo_codigo']), (True, None, None))

    def test_cada_motivo_tem_o_seu_codigo_para_a_tela_traduzir(self):
        casos = (({'disponivel': False, 'motivo': 'x', 'tesseract': {'disponivel': False, 'idiomas_ausentes': ['por']}}, 'idioma_ausente', ['por']),
                 ({'disponivel': False, 'motivo': 'x', 'tesseract': {'disponivel': False}}, 'tesseract_ausente', []),
                 ({'disponivel': False, 'motivo': 'x', 'habilitado': False, 'tesseract': {'disponivel': True}}, 'ocr_desligado', []),
                 ({'disponivel': False, 'motivo': 'x', 'tesseract': {'disponivel': True}}, 'sem_motor', []))
        for diagnostico, codigo, ausentes in casos:
            with self.subTest(codigo=codigo), patch('ocr.diagnostico', return_value=diagnostico):
                sonda = interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})['ocr_imagens']
            self.assertEqual((sonda['motivo_codigo'], sonda['idiomas_ausentes'], sonda['disponivel']), (codigo, ausentes, False))

    def test_a_sonda_nunca_derruba_o_inventario(self):
        with patch('ocr.diagnostico', side_effect=RuntimeError('quebrou')):
            sonda = interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})['ocr_imagens']
        self.assertFalse(sonda['disponivel'])
        self.assertIn('Não foi possível verificar o OCR', sonda['motivo'])
        self.assertEqual(sonda['motivo_codigo'], 'nao_verificado')


if __name__ == '__main__':
    unittest.main()
