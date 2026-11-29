"""Dossiê de verificação, D1(a): de onde veio cada documento (R-DOS-1), em registro à parte.

O manifesto congelado não é reescrito (continua com ``origem_informada: null``). A origem de cada documento é um registro com histórico
imutável; o TSV de downloads, quando existe, é só sugestão. ``fonte_protegida`` não leva nenhum outro dado. Sem modelo e sem rede.
"""
import hashlib
import json
from pathlib import Path
import sys
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_achados import Ambiente
import caderno
import origens
import rotas_dossie

CONTA = {'id': 'conta-rita', 'nome': 'Rita Reporter'}
QUANDO = {'data': '2026-11-12', 'hora': '10:05', 'fuso': 'America/Sao_Paulo'}


class Base(unittest.TestCase):
    def setUp(self):
        env, _ = Ambiente.copia_completa()
        self.addCleanup(env.cleanup)
        self.env, self.root = env, env.root
        self.doc = caderno.documentos(self.root, 'alpha')['documentos'][0]

    def corpo(self, **mudancas):
        return {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': self.doc['documento_id'],
                'documento_sha256': self.doc['sha256'], 'tipo': 'download', 'url': 'https://tce.example/doc/1', 'baixado_em': QUANDO, **mudancas}

    def registrar(self, **mudancas):
        return origens.registrar(self.root, self.corpo(**mudancas), CONTA)


class RegistroTest(Base):
    def test_download_guarda_o_endereco_e_a_hora_com_o_instante_em_utc(self):
        v = origens.detalhe(self.root, 'alpha', self.registrar()['id'])
        self.assertEqual((v['tipo'], v['rotulo'], v['url'], v['registrada_por']), ('download', 'Download (URL)', 'https://tce.example/doc/1', 'Rita Reporter'))
        self.assertEqual(v['baixado_em'], {**QUANDO, 'utc': '2026-11-12T13:05:00+00:00'})
        self.assertNotIn('protocolo', v, 'só os campos do tipo')

    def test_resposta_de_lai_remetente_e_fonte_protegida(self):
        docs = caderno.documentos(self.root, 'alpha')['documentos']
        self.assertGreaterEqual(len(docs), 1)
        v = origens.detalhe(self.root, 'alpha', self.registrar(tipo='resposta_lai', protocolo='00000.000123/2026-01', respondido_em='2026-11-10',
                                                               url=None, baixado_em=None)['id'])
        self.assertEqual((v['tipo'], v['protocolo'], v['respondido_em']), ('resposta_lai', '00000.000123/2026-01', '2026-11-10'))

    def test_remetente_institucional(self):
        v = origens.detalhe(self.root, 'alpha', self.registrar(tipo='remetente_institucional', remetente='Secretaria de Obras', recebido_em='2026-11-11',
                                                               url=None, baixado_em=None)['id'])
        self.assertEqual((v['tipo'], v['remetente'], v['recebido_em']), ('remetente_institucional', 'Secretaria de Obras', '2026-11-11'))

    def test_fonte_protegida_nao_leva_nenhum_outro_dado(self):
        v = origens.detalhe(self.root, 'alpha', self.registrar(tipo='fonte_protegida', url=None, baixado_em=None)['id'])
        self.assertEqual((v['tipo'], v['rotulo']), ('fonte_protegida', 'Fonte protegida'))
        self.assertEqual({k for k in v} & origens.CAMPOS_DADOS, set())

    def test_fonte_protegida_com_qualquer_campo_e_recusada(self):
        for extra in ({'url': 'https://x.example/a'}, {'remetente': 'Fulano'}, {'observacao': 'Entregue em mãos por…'}, {'protocolo': '1'}):
            with self.subTest(extra=str(extra)), self.assertRaisesRegex(ValueError, 'nada que permita chegar à fonte'):
                self.registrar(**{'tipo': 'fonte_protegida', 'url': None, 'baixado_em': None, **extra})
        self.assertEqual(origens.listar(self.root, 'alpha')['sem_origem'], origens.listar(self.root, 'alpha')['total'])

    def test_a_listagem_nao_mostra_o_nome_recebido_do_documento_de_fonte_protegida(self):
        antes = origens.listar(self.root, 'alpha')['documentos'][0]
        self.assertTrue(antes['nome_recebido'])
        self.registrar(tipo='fonte_protegida', url=None, baixado_em=None)
        depois = origens.listar(self.root, 'alpha')['documentos'][0]
        self.assertIsNone(depois['nome_recebido'])
        self.assertEqual(depois['origem']['tipo'], 'fonte_protegida')

    def test_cada_tipo_exige_o_que_e_dele(self):
        ruins = [({'url': None}, 'falta url'), ({'baixado_em': None}, 'falta baixado_em'), ({'url': 'tce.example/x'}, 'Endereço'),
                 ({'url': 'ftp://tce.example/x'}, 'Endereço'), ({'baixado_em': {'data': '2026-11-12', 'hora': '10:05'}}, 'data, a hora e o fuso'),
                 ({'baixado_em': {**QUANDO, 'fuso': ['x']}}, '(?i)fuso'), ({'baixado_em': {**QUANDO, 'data': '9999-12-31'}}, 'entre 2000 e 2100'),
                 ({'baixado_em': {**QUANDO, 'hora': '99:00'}}, 'hora'), ({'tipo': 'inventado'}, 'Escolha a origem'),
                 ({'tipo': 'resposta_lai', 'url': None, 'baixado_em': None}, 'falta'), ({'protocolo': '1', 'respondido_em': '2026-11-10'}, 'não valem'),
                 ({'tipo': 'resposta_lai', 'url': None, 'baixado_em': None, 'protocolo': '1', 'respondido_em': '2100-12-32'}, 'data'),
                 ({'tipo': 'resposta_lai', 'url': None, 'baixado_em': None, 'protocolo': '1', 'respondido_em': '2026-11-10',
                   'pedido_lai': 'L' + 'a' * 32}, '(?i)não encontrado'),
                 ({'tipo': 'resposta_lai', 'url': None, 'baixado_em': None, 'protocolo': '1', 'respondido_em': '2026-11-10', 'pedido_lai': 'x'}, 'Pedido de LAI'),
                 ({'tipo': 'remetente_institucional', 'url': None, 'baixado_em': None}, 'falta remetente'),
                 ({'observacao': 'x' * 501}, 'Observação')]
        for mudanca, trecho in ruins:
            with self.subTest(mudanca=str(mudanca)[:70]), self.assertRaisesRegex(ValueError, trecho):
                self.registrar(**mudanca)
        self.assertEqual(origens.listar(self.root, 'alpha')['sem_origem'], origens.listar(self.root, 'alpha')['total'], 'nada foi gravado')

    def test_o_documento_e_o_hash_tem_de_ser_do_inventario_da_apuracao(self):
        for mudanca in ({'documento_id': 'D999'}, {'documento_sha256': 'a' * 64}, {'documento_id': None}, {'documento_sha256': 'curto'}):
            with self.subTest(mudanca=str(mudanca)), self.assertRaises(ValueError):
                self.registrar(**mudanca)

    def test_um_documento_tem_uma_origem_e_corrigir_guarda_a_anterior(self):
        primeira = self.registrar()
        with self.assertRaisesRegex(ValueError, 'já tem a origem registrada'):
            self.registrar(url='https://outro.example/x')
        corrigida = origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': primeira['id'],
                                                  'anterior_sha256': primeira['sha256'], 'tipo': 'download', 'url': 'https://tce.example/doc/2',
                                                  'baixado_em': QUANDO}, CONTA)
        v = origens.detalhe(self.root, 'alpha', corrigida['id'])
        self.assertEqual((v['url'], v['versoes']), ('https://tce.example/doc/2', 2))
        historico = origens.COLECAO.detalhe(self.root, 'alpha', primeira['id'])['historico']
        self.assertEqual(historico[0]['estado']['url'], 'https://tce.example/doc/1')
        with self.assertRaisesRegex(ValueError, 'Nada mudou'):
            origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': corrigida['id'],
                                          'anterior_sha256': corrigida['sha256'], 'tipo': 'download', 'url': 'https://tce.example/doc/2', 'baixado_em': QUANDO}, CONTA)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):  # o documento não muda na correção
            origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': corrigida['id'],
                                          'anterior_sha256': corrigida['sha256'], 'tipo': 'download', 'documento_id': 'D002'}, CONTA)

    def test_trocar_de_download_para_fonte_protegida_limpa_os_campos_do_tipo_anterior(self):
        primeira = self.registrar()
        nova = origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': primeira['id'],
                                             'anterior_sha256': primeira['sha256'], 'tipo': 'fonte_protegida'}, CONTA)
        v = origens.detalhe(self.root, 'alpha', nova['id'])
        self.assertEqual(set(v) & origens.CAMPOS_DADOS, set())

    def test_repetir_a_mesma_tentativa_devolve_o_mesmo_registro(self):
        corpo = self.corpo()
        a, b = origens.registrar(self.root, corpo, CONTA), origens.registrar(self.root, corpo, CONTA)
        self.assertEqual(a['sha256'], b['sha256'])

    def test_o_manifesto_congelado_nao_e_reescrito(self):
        manifesto = self.root / 'casos/alpha/manifesto.json'
        antes = hashlib.sha256(manifesto.read_bytes()).hexdigest()
        self.registrar()
        self.assertEqual(hashlib.sha256(manifesto.read_bytes()).hexdigest(), antes)
        docs = json.loads(manifesto.read_text(encoding='utf-8'))['documentos']
        self.assertTrue(all(d.get('origem_informada') is None for d in docs), 'origem_informada segue null: a origem fica à parte')


class SugestaoDoDownloadTest(Base):
    def escrever_tsv(self, linhas):
        (self.root / 'casos/alpha/procedencia_downloads.tsv').write_text(
            'pauta\tarquivo\turl\tbaixado_em_utc\tbytes\tsha256\n' + '\n'.join('\t'.join(l) for l in linhas) + '\n', encoding='utf-8')

    def test_o_tsv_vira_sugestao_pelo_hash_e_nao_vira_registro(self):
        self.escrever_tsv([('p', 'a.pdf', 'https://tce.example/doc/9', '2026-11-25T03:45:27Z', '10', self.doc['sha256']),
                           ('p', 'b.pdf', 'https://tce.example/doc/10', '2026-11-25T03:45:30Z', '10', 'b' * 64)])
        linha = next(l for l in origens.listar(self.root, 'alpha')['documentos'] if l['documento_id'] == self.doc['documento_id'])
        self.assertEqual(linha['sugestao_do_download'], {'url': 'https://tce.example/doc/9', 'baixado_em_utc': '2026-11-25T03:45:27Z'})
        self.assertIsNone(linha['origem'], 'a sugestão não é registro: a pessoa confirma')
        self.assertEqual(origens.por_documento(self.root, 'alpha'), {})

    def test_com_a_origem_registrada_a_sugestao_some(self):
        self.escrever_tsv([('p', 'a.pdf', 'https://tce.example/doc/9', '2026-11-25T03:45:27Z', '10', self.doc['sha256'])])
        self.registrar()
        linha = next(l for l in origens.listar(self.root, 'alpha')['documentos'] if l['documento_id'] == self.doc['documento_id'])
        self.assertIsNone(linha['sugestao_do_download'])
        self.assertEqual(origens.por_documento(self.root, 'alpha')[self.doc['documento_id']]['url'], 'https://tce.example/doc/1')

    def test_tsv_ausente_ou_ruim_nao_derruba_a_lista(self):
        self.assertEqual(origens.sugestoes_de_download(self.root, 'alpha'), {})
        (self.root / 'casos/alpha/procedencia_downloads.tsv').write_bytes(b'\xff\xfe\x00 lixo \x00\x01')
        self.assertEqual(origens.sugestoes_de_download(self.root, 'alpha'), {})
        self.assertGreaterEqual(origens.listar(self.root, 'alpha')['total'], 1)
        self.escrever_tsv([('p', 'a.pdf', '', '', '1', self.doc['sha256']), ('p', 'a.pdf', 'https://x.example', '', '1', 'curto')])
        self.assertEqual(origens.sugestoes_de_download(self.root, 'alpha'), {}, 'linha sem url ou com hash que não é hash é ignorada')


class RotasTest(Base):
    def test_registrar_e_listar_pela_rota(self):
        corpo = self.corpo()
        visto = rotas_dossie.executar(self.root, 'origem-registrar', corpo, CONTA)
        self.assertEqual((visto['tipo'], visto['url']), ('download', 'https://tce.example/doc/1'))
        lista = rotas_dossie.executar(self.root, 'origem-listar', {'caso': 'alpha'}, CONTA)
        self.assertEqual(lista['sem_origem'], lista['total'] - 1)
        self.assertEqual([t['tipo'] for t in lista['tipos']], list(origens.TIPOS))

    def test_lista_branca_e_a_leitura_so_le(self):
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_dossie.executar(self.root, 'origem-listar', {'caso': 'alpha', 'id': 'x'}, CONTA)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_dossie.executar(self.root, 'origem-registrar', {**self.corpo(), 'nome_recebido': 'x.pdf'}, CONTA)
        antes = sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file())
        rotas_dossie.executar(self.root, 'origem-listar', {'caso': 'alpha'}, CONTA)
        self.assertEqual(sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file()), antes)

    def test_a_listagem_isola_um_registro_ilegivel(self):
        registro = self.registrar()
        arquivo = sorted((self.root / 'casos/alpha/quadros/origens' / registro['id']).glob('*.json'))[0]
        arquivo.write_text('{"quebrado": ', encoding='utf-8')
        lista = origens.listar(self.root, 'alpha')
        self.assertEqual([d['id'] for d in lista['divergentes']], [registro['id']])
        self.assertEqual(lista['sem_origem'], lista['total'])


if __name__ == '__main__':
    unittest.main()
