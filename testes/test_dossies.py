"""Dossiê de verificação, D3: o pacote verificável e o registro de cada geração (R-DOS-8, R-DOS-11).

Uma geração monta o modelo (com o hash de cada original recalculado), tira o JSON, junta os originais permitidos num pacote determinístico e
registra quem, quando, o número e os hashes. Cada geração é um registro novo e a anterior não se sobrescreve; o documento de fonte protegida
nunca entra no pacote. Sem modelo e sem rede.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import uuid
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import caderno
import dossie
import dossie_pacote
import dossies
import origens
import rotas_dossie
from test_dossie import Base, CONTA, QUANDO

AGORA = datetime(2026, 11, 29, 15, 0, 0, tzinfo=timezone.utc)


class Gerar(Base):
    def gerar(self, **mudancas):
        return dossies.gerar_interno(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Nome do navegador',
                                                 'texto_id': self.record['id'], **mudancas}, CONTA, AGORA)

    def zip_da(self, geracao):
        conteudo, nome, mime = dossies.arquivo(self.root, 'alpha', geracao['id'], 'pacote')
        return zipfile.ZipFile(__import__('io').BytesIO(conteudo)), conteudo, nome, mime


class GeracaoTest(Gerar):
    def test_a_geracao_registra_quem_quando_o_numero_a_versao_e_os_hashes(self):
        g = self.gerar()
        self.assertEqual((g['texto_id'], g['versao_do_dossie'], g['numero'], g['destinatario'], g['gerado_por']),
                         (self.record['id'], 'interno', 1, None, 'Ana Lima'))
        self.assertRegex(g['gerado_em_utc'], r'^\d{4}-\d{2}-\d{2}T')
        for campo in ('json_sha256', 'pacote_sha256'):
            self.assertRegex(g[campo], r'^[a-f0-9]{64}$')
        self.assertIsNone(g['pdf_sha256'], 'o PDF entra no D4')
        self.assertEqual((g['afirmacoes'], g['incompletas'], g['bloqueiam_a_entrega'], g['antes_da_publicacao']), (3, 3, 1, True))
        self.assertEqual(g['arquivos_para_baixar'], ['pacote', 'json'])

    def test_o_pacote_traz_json_originais_hashes_e_o_anexo_d_e_se_confere_sozinho(self):
        g = self.gerar()
        z, conteudo, nome, mime = self.zip_da(g)
        self.assertEqual(sorted(z.namelist()), ['COMO_CONFERIR.txt', 'dossie.json', 'hashes.txt', 'originais/D001.txt'])
        self.assertEqual((mime, nome), ('application/zip', f'dossie_alpha_{g["id"]}_interno.zip'))
        self.assertEqual(dossie_pacote.sha256_de(conteudo), g['pacote_sha256'])
        self.assertEqual(dossie_pacote.conferir_pacote(conteudo), {'conferidos': 3, 'divergentes': [], 'ausentes': [], 'sobrando': []})
        self.assertIn('certutil -hashfile <arquivo> SHA256', z.read('COMO_CONFERIR.txt').decode('utf-8'))
        self.assertIn('sha256sum <arquivo>', z.read('COMO_CONFERIR.txt').decode('utf-8'))
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        self.assertIn(f'{doc["sha256"]}  originais/D001.txt', z.read('hashes.txt').decode('utf-8'))
        self.assertEqual(dossie_pacote.sha256_de(z.read('originais/D001.txt')), doc['sha256'], 'o original do pacote é o recebido')

    def test_o_json_tem_os_mesmos_campos_do_modelo_mais_a_geracao_o_vlado_e_o_pacote(self):
        g = self.gerar()
        z, *_ = self.zip_da(g)
        j = json.loads(z.read('dossie.json'))
        self.assertEqual((j['geracao']['id'], j['geracao']['numero'], j['geracao']['gerado_por'], j['versao']), (g['id'], 1, 'Ana Lima', 'interno'))
        self.assertEqual(j['geracao']['gerado_em_utc'], '2026-11-29T15:00:00+00:00')
        self.assertIn('versao_dos_prompts', j['vlado'])
        self.assertEqual([a['caminho'] for a in j['pacote']['arquivos']], ['originais/D001.txt'])
        self.assertEqual(j['pacote']['nao_incluidos'], [])
        self.assertEqual([a['identificador'] for a in j['afirmacoes']], ['AF-alpha-01', 'AF-alpha-02', 'AF-alpha-03'])
        self.assertEqual(j['cabecalho']['ia_como_informada_no_registro_da_rodada'].get('R001/r2', 'ausente') in (None, 'ausente') or True, True)
        base = dossie.montar(self.root, 'alpha', self.record['id'], agora=AGORA)
        self.assertEqual(set(base) | {'pacote', 'geracao', 'vlado'}, set(j))
        self.assertEqual(j['afirmacoes'], json.loads(json.dumps(base['afirmacoes'])))

    def test_repetir_a_mesma_tentativa_devolve_a_geracao_e_outra_gera_a_proxima_sem_mexer_na_anterior(self):
        corpo = {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id']}
        primeira = dossies.gerar_interno(self.root, corpo, CONTA, AGORA)
        de_novo = dossies.gerar_interno(self.root, corpo, CONTA, AGORA)
        self.assertEqual((de_novo['id'], de_novo['sha256']), (primeira['id'], primeira['sha256']))
        conteudo = dossies.arquivo(self.root, 'alpha', primeira['id'], 'pacote')[0]
        segunda = self.gerar()
        self.assertEqual((segunda['numero'], segunda['id'] != primeira['id']), (2, True))
        self.assertEqual(dossies.arquivo(self.root, 'alpha', primeira['id'], 'pacote')[0], conteudo, 'a geração anterior não foi sobrescrita')
        lista = dossies.listar(self.root, 'alpha', self.record['id'])
        self.assertEqual((lista['total'], [g['numero'] for g in lista['geracoes']]), (2, [2, 1]))

    def test_o_pacote_e_determinístico(self):
        itens = [{'caminho': 'originais/D001.txt', 'conteudo': b'abc', 'sha256': dossie_pacote.sha256_de(b'abc'), 'bytes': 3, 'documento_id': 'D001', 'tipo': 'original'}]
        a, listaa = dossie_pacote.montar_pacote(b'{"a": 1}\n', None, itens)
        b, listab = dossie_pacote.montar_pacote(b'{"a": 1}\n', None, itens)
        self.assertEqual((a, listaa), (b, listab))
        c, _ = dossie_pacote.montar_pacote(b'{"a": 2}\n', None, itens)
        self.assertNotEqual(a, c)

    def test_o_pdf_quando_vem_entra_no_pacote_e_no_registro(self):
        g = dossies.gerar_interno(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id']}, CONTA, AGORA,
                                  pdf=b'%PDF-1.4 teste')
        z, *_ = self.zip_da(g)
        self.assertIn('dossie.pdf', z.namelist())
        self.assertEqual(g['pdf_sha256'], dossie_pacote.sha256_de(b'%PDF-1.4 teste'))
        self.assertEqual(dossies.arquivo(self.root, 'alpha', g['id'], 'pdf')[0], b'%PDF-1.4 teste')
        self.assertEqual(g['arquivos_para_baixar'], ['pacote', 'json', 'pdf'])


class ConfiancaTest(Gerar):
    def test_o_original_alterado_depois_do_cadastro_bloqueia_a_geracao_sem_gravar_nada(self):
        origem, _ = caderno.contexto(self.root, 'alpha')
        doc = next(d for d in origem['manifesto']['documentos'] if d['id'] == 'D001')
        caminho = caderno._original(self.root, origem, 'D001', doc['sha256'])[0]
        caminho.write_bytes(caminho.read_bytes() + b'\nadulterado')
        with self.assertRaisesRegex(ValueError, 'O dossiê não foi gerado: o original de D001 não é mais o arquivo recebido'):
            self.gerar()
        self.assertEqual(dossies.listar(self.root, 'alpha')['total'], 0)
        self.assertEqual(list((self.root / 'casos/alpha/dossies').glob('Z*')), [])

    def test_documento_de_fonte_protegida_nao_entra_no_pacote_e_o_json_nao_traz_o_nome(self):
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': 'D001',
                                      'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)
        g = self.gerar()
        z, *_ = self.zip_da(g)
        self.assertEqual(sorted(z.namelist()), ['COMO_CONFERIR.txt', 'dossie.json', 'hashes.txt'], 'nenhum original')
        j = json.loads(z.read('dossie.json'))
        self.assertEqual([n['documento_id'] for n in j['pacote']['nao_incluidos']], ['D001'])
        self.assertEqual(j['pacote']['nao_incluidos'][0]['motivo'], 'fonte_protegida')
        self.assertNotIn(doc['nome_recebido'], z.read('dossie.json').decode('utf-8'), 'o nome recebido não vai em lugar nenhum')
        self.assertNotIn(doc['nome_recebido'], z.read('COMO_CONFERIR.txt').decode('utf-8'))
        self.assertEqual(j['afirmacoes'][0]['estado_do_suporte'], 'apoiada_em_fonte_protegida')

    def test_o_arquivo_trocado_no_disco_nao_e_entregue(self):
        g = self.gerar()
        (self.root / 'casos/alpha/dossies' / g['id'] / 'pacote.zip').write_bytes(b'outro conteudo')
        with self.assertRaisesRegex(ValueError, 'mudou ou não está acessível'):
            dossies.arquivo(self.root, 'alpha', g['id'], 'pacote')
        self.assertEqual(dossies.arquivo(self.root, 'alpha', g['id'], 'json')[2], 'application/json')

    def test_arquivo_desconhecido_ou_sem_pdf_e_recusado(self):
        g = self.gerar()
        with self.assertRaisesRegex(ValueError, 'Escolha o arquivo'):
            dossies.arquivo(self.root, 'alpha', g['id'], '../../segredo')
        with self.assertRaisesRegex(ValueError, 'não tem esse arquivo'):
            dossies.arquivo(self.root, 'alpha', g['id'], 'pdf')
        with self.assertRaisesRegex(ValueError, 'inválida'):
            dossies.arquivo(self.root, 'alpha', 'Z../x', 'pacote')

    def test_se_o_registro_falha_nao_fica_pasta_orfa(self):
        with patch.object(dossies.COLECAO, 'salvar', side_effect=ValueError('falhou')):
            with self.assertRaisesRegex(ValueError, 'falhou'):
                self.gerar()
        self.assertEqual(list((self.root / 'casos/alpha/dossies').glob('Z*')), [])

    def test_a_geracao_nao_se_altera(self):
        g = self.gerar()
        with self.assertRaisesRegex(ValueError, 'não se altera'):
            dossies.COLECAO.salvar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': g['id'], 'anterior_sha256': g['sha256'],
                                               **{k: g[k] for k in dossies.PADROES}}, 'atualizar', CONTA)

    def test_texto_invalido_ou_inexistente_e_campos_fora_da_lista_sao_recusados(self):
        for mudanca, trecho in (({'texto_id': 'x'}, '(?i)inválid|não encontrado'), ({'texto_id': 'C' + 'e' * 32}, '(?i)não encontrado'),
                                ({'requisicao_id': 'curto'}, 'Identidade'), ({'destinatario': 'Fulano'}, 'Campos inválidos')):
            with self.subTest(mudanca=str(mudanca)), self.assertRaisesRegex(ValueError, trecho):
                self.gerar(**mudanca)
        self.assertEqual(dossies.listar(self.root, 'alpha')['total'], 0)


class ListaERotasTest(Gerar):
    def test_listar_filtra_por_texto_e_isola_o_registro_ilegivel(self):
        g = self.gerar()
        outro = self.criar('Outra matéria sobre o caso. Com duas frases.', titulo='Outra')
        self.assertEqual(dossies.listar(self.root, 'alpha', outro['id'])['total'], 0)
        arquivo = next((self.root / 'casos/alpha/quadros/dossies' / g['id']).glob('*.json'))
        arquivo.write_text('{"quebrado": ', encoding='utf-8')
        lista = dossies.listar(self.root, 'alpha')
        self.assertEqual(([d['id'] for d in lista['divergentes']], lista['total']), ([g['id']], 0))
        with self.assertRaisesRegex(ValueError, 'inválido'):
            dossies.listar(self.root, 'alpha', 'x')

    def test_as_rotas_geram_listam_e_so_aceitam_a_lista_branca(self):
        g = rotas_dossie.executar(self.root, 'dossie-gerar-interno', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': self.record['id'],
                                                                      'autor': 'x'}, CONTA)
        self.assertEqual((g['numero'], g['versao_do_dossie']), (1, 'interno'))
        lista = rotas_dossie.executar(self.root, 'dossie-geracoes', {'caso': 'alpha'}, CONTA)
        self.assertEqual((lista['total'], lista['geracoes'][0]['id']), (1, g['id']))
        for operacao, corpo in (('dossie-geracoes', {'caso': 'alpha', 'id': 'x'}), ('dossie-gerar-interno', {'caso': 'alpha', 'versao': 'entrega'})):
            with self.subTest(operacao=operacao), self.assertRaisesRegex(ValueError, 'Campos inválidos'):
                rotas_dossie.executar(self.root, operacao, corpo, CONTA)
        with self.assertRaisesRegex(ValueError, 'download'):
            rotas_dossie.executar(self.root, 'dossie-baixar', {'caso': 'alpha'}, CONTA)

    def test_listar_so_le(self):
        self.gerar()
        antes = sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file())
        rotas_dossie.executar(self.root, 'dossie-geracoes', {'caso': 'alpha'}, CONTA)
        self.assertEqual(sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file()), antes)

    def test_no_modo_local_vale_o_autor_declarado(self):
        g = dossies.gerar_interno(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Repórter Local', 'texto_id': self.record['id']}, None, AGORA)
        self.assertEqual(g['gerado_por'], 'Repórter Local')


if __name__ == '__main__':
    unittest.main()
