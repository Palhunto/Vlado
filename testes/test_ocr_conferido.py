"""Dossiê de verificação, D1(d): a conferência do OCR por trecho (R-DOS-6).

Cada registro liga um documento em PDF, uma página e um trecho (pelo hash do texto) a quem o conferiu no original e quando. A fixture não
traz PDF, então o documento com páginas é simulado onde o teste precisa. Sem modelo e sem rede.
"""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_achados import Ambiente
import caderno
import ocr_conferido
import rotas_dossie

CONTA = {'id': 'conta-ana', 'nome': 'Ana Lima'}
TRECHO = 'Valor do aditivo: R$ 1.234,56 (um mil duzentos e trinta e quatro reais).'


class Base(unittest.TestCase):
    def setUp(self):
        env, _ = Ambiente.copia_completa()
        self.addCleanup(env.cleanup)
        self.env, self.root = env, env.root
        self.doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        # Um PDF de 3 páginas, a 2 lida por OCR (motor e versões como o cadastro grava), as outras com texto do próprio arquivo.
        original = ocr_conferido._documento

        def com_paginas(root, case, documento_id, sha):
            doc = dict(original(root, case, documento_id, sha))
            doc['paginas_pdf'] = 3
            doc['extracao_pdf'] = {'paginas_origem': {'1': 'texto_nativo', '2': 'ocr', '3': 'texto_nativo'}, 'paginas_ocr': [2],
                                   'ocr_motor': {'motor': 'ocrmypdf', 'versoes': {'tesseract': '5.3.0', 'ocrmypdf': '16.1'}}}
            return doc

        agora = patch.object(ocr_conferido, '_documento', com_paginas)
        agora.start()
        self.addCleanup(agora.stop)

    def corpo(self, **mudancas):
        return {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Nome do navegador', 'documento_id': self.doc['documento_id'],
                'documento_sha256': self.doc['sha256'], 'pagina_pdf': 2, 'trecho': TRECHO, **mudancas}

    def conferir(self, **mudancas):
        return ocr_conferido.conferir(self.root, self.corpo(**mudancas), CONTA)


class ConferenciaTest(Base):
    def test_registra_quem_conferiu_e_quando_pelo_servidor_e_a_origem_da_pagina(self):
        v = ocr_conferido.detalhe(self.root, 'alpha', self.conferir()['id'])
        self.assertEqual((v['documento_id'], v['pagina_pdf'], v['trecho'], v['origem_da_pagina']), (self.doc['documento_id'], 2, TRECHO, 'ocr'))
        self.assertEqual(v['conferido_por'], 'Ana Lima', 'o nome do navegador é ignorado')
        self.assertRegex(v['conferido_em_utc'], r'^\d{4}-\d{2}-\d{2}T')
        self.assertEqual(v['ocr_motor']['versoes']['tesseract'], '5.3.0')
        self.assertEqual(v['trecho_sha256'], ocr_conferido.chave_do_trecho(TRECHO))

    def test_a_pagina_de_texto_nativo_tambem_se_registra_mas_diz_que_nao_era_ocr(self):
        v = ocr_conferido.detalhe(self.root, 'alpha', self.conferir(pagina_pdf=1)['id'])
        self.assertEqual((v['origem_da_pagina'], v['ocr_motor']), ('texto_nativo', None))

    def test_o_trecho_e_a_chave_sem_contar_espacos_e_quebras(self):
        self.conferir()
        achada = ocr_conferido.situacao_do_trecho(self.root, 'alpha', self.doc['documento_id'], 2, '  Valor do aditivo:\n R$ 1.234,56   (um mil duzentos e trinta e quatro reais). ')
        self.assertEqual(achada['conferido_por'], 'Ana Lima')
        self.assertIsNone(ocr_conferido.situacao_do_trecho(self.root, 'alpha', self.doc['documento_id'], 3, TRECHO), 'outra página')
        self.assertIsNone(ocr_conferido.situacao_do_trecho(self.root, 'alpha', self.doc['documento_id'], 2, TRECHO + ' a mais'), 'outro trecho')
        self.assertIsNone(ocr_conferido.situacao_do_trecho(self.root, 'alpha', 'D999', 2, TRECHO), 'outro documento')

    def test_o_mesmo_trecho_nao_se_confere_duas_vezes_e_a_conferencia_nao_se_corrige(self):
        primeira = self.conferir()
        with self.assertRaisesRegex(ValueError, 'já foi conferido'):
            self.conferir()
        with self.assertRaisesRegex(ValueError, 'já foi conferido'):
            self.conferir(trecho='Valor do aditivo:   R$ 1.234,56 (um mil duzentos e trinta e quatro reais).')
        self.assertEqual(ocr_conferido.listar(self.root, 'alpha')['total'], 1)
        with self.assertRaisesRegex(ValueError, 'não se corrige'):
            ocr_conferido.COLECAO.salvar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': primeira['id'],
                                                     'anterior_sha256': primeira['sha256'], 'observacao': 'x'}, 'atualizar', CONTA)

    def test_outro_trecho_da_mesma_pagina_e_outra_conferencia(self):
        self.conferir()
        self.conferir(trecho='Contratada: Construtora Exemplo Ltda.')
        self.assertEqual(ocr_conferido.listar(self.root, 'alpha')['total'], 2)

    def test_com_conta_vale_o_nome_da_conta_e_sem_conta_o_autor_declarado_obrigatorio(self):
        """Decisão do Maestro: no modo local (conta nula) a conferência vale com o Autor declarado, gravado como declarado e não como conta."""
        com_conta = ocr_conferido.conferir(self.root, self.corpo(trecho=TRECHO), CONTA)
        v = ocr_conferido.detalhe(self.root, 'alpha', com_conta['id'])
        self.assertEqual((v['conferido_por'], v['origem_autoria']), ('Ana Lima', 'humana_autenticada_pela_conta_da_mesa'))
        local = ocr_conferido.conferir(self.root, self.corpo(trecho='Outro trecho da página.', autor='Rita Reporter'), None)
        v = ocr_conferido.detalhe(self.root, 'alpha', local['id'])
        self.assertEqual((v['conferido_por'], v['origem_autoria']), ('Rita Reporter', 'humana_declarada_na_interface'))
        self.assertTrue(v['conferido_em_utc'], 'a hora é a do servidor')
        for autor in (None, '', '   ', 'x' * 121, 5):
            with self.subTest(autor=autor), self.assertRaises(ValueError):
                ocr_conferido.conferir(self.root, self.corpo(trecho='Mais um trecho.', autor=autor), None)
        sem_campo = self.corpo(trecho='Sem o campo autor.')
        del sem_campo['autor']
        with self.assertRaises(ValueError):
            ocr_conferido.conferir(self.root, sem_campo, None)
        with self.assertRaises(ValueError):
            ocr_conferido.conferir(self.root, self.corpo(trecho='Conta inválida.'), {'id': '', 'nome': 'Sem id'})

    def test_entradas_invalidas_sao_recusadas_sem_gravar(self):
        ruins = [({'pagina_pdf': 0}, 'Página'), ({'pagina_pdf': -1}, 'Página'), ({'pagina_pdf': '2'}, 'Página'), ({'pagina_pdf': True}, 'Página'),
                 ({'pagina_pdf': 4}, '3 páginas'), ({'trecho': ''}, 'Trecho'), ({'trecho': ' '}, 'Trecho'), ({'trecho': 'x' * 2001}, 'Trecho'),
                 ({'documento_id': 'D999'}, 'inventário'), ({'documento_sha256': 'a' * 64}, 'inventário'), ({'observacao': 'y' * 501}, 'Observação'),
                 ({'trecho_sha256': 'a' * 64}, 'Campos inválidos'), ({'conferido_por': 'Outra'}, 'Campos inválidos'), ({'origem_da_pagina': 'ocr'}, 'Campos inválidos')]
        for mudanca, trecho in ruins:
            with self.subTest(mudanca=str(mudanca)[:50]), self.assertRaisesRegex(ValueError, trecho):
                self.conferir(**mudanca)
        self.assertEqual(ocr_conferido.listar(self.root, 'alpha')['total'], 0)

    def test_documento_que_nao_e_pdf_nao_tem_pagina_para_conferir(self):
        with patch.object(ocr_conferido, '_documento', lambda root, case, documento_id, sha: {'id': documento_id, 'sha256': sha, 'paginas_pdf': None}):
            with self.assertRaisesRegex(ValueError, 'página de um PDF'):
                self.conferir()

    def test_pagina_sem_origem_registrada_vira_desconhecida(self):
        with patch.object(ocr_conferido, '_documento', lambda root, case, documento_id, sha: {'id': documento_id, 'sha256': sha, 'paginas_pdf': 3}):
            v = ocr_conferido.detalhe(self.root, 'alpha', self.conferir()['id'])
        self.assertEqual((v['origem_da_pagina'], v['ocr_motor']), ('desconhecida', None))

    def test_o_manifesto_congelado_nao_e_reescrito(self):
        manifesto = self.root / 'casos/alpha/manifesto.json'
        antes = manifesto.read_bytes()
        self.conferir()
        self.assertEqual(manifesto.read_bytes(), antes)


class ListaERotasTest(Base):
    def test_listar_traz_as_conferencias_e_o_resumo_por_documento(self):
        self.conferir()
        self.conferir(pagina_pdf=1, trecho='Outro trecho da primeira página.')
        lista = ocr_conferido.listar(self.root, 'alpha')
        self.assertEqual([(c['pagina_pdf'], c['conferido_por']) for c in lista['conferencias']], [(1, 'Ana Lima'), (2, 'Ana Lima')])
        self.assertEqual((lista['total'], lista['divergentes']), (2, []))

    def test_a_rota_confere_e_lista_com_lista_branca(self):
        visto = rotas_dossie.executar(self.root, 'ocr-conferir', self.corpo(), CONTA)
        self.assertEqual((visto['pagina_pdf'], visto['conferido_por']), (2, 'Ana Lima'))
        lista = rotas_dossie.executar(self.root, 'ocr-listar', {'caso': 'alpha'}, CONTA)
        self.assertEqual(lista['total'], 1)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_dossie.executar(self.root, 'ocr-listar', {'caso': 'alpha', 'id': 'x'}, CONTA)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_dossie.executar(self.root, 'ocr-conferir', {**self.corpo(), 'conferido_em_utc': '2020-01-01T00:00:00+00:00'}, CONTA)

    def test_a_leitura_so_le(self):
        antes = sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file())
        rotas_dossie.executar(self.root, 'ocr-listar', {'caso': 'alpha'}, CONTA)
        self.assertEqual(sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file()), antes)

    def test_a_listagem_isola_um_registro_ilegivel(self):
        registro = self.conferir()
        arquivo = sorted((self.root / 'casos/alpha/quadros/conferencias_ocr' / registro['id']).glob('*.json'))[0]
        arquivo.write_text('{"quebrado": ', encoding='utf-8')
        lista = ocr_conferido.listar(self.root, 'alpha')
        self.assertEqual(([d['id'] for d in lista['divergentes']], lista['total']), ([registro['id']], 0))


if __name__ == '__main__':
    unittest.main()
