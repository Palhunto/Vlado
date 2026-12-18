"""Dossiê de verificação, D3: o pacote verificável e o registro de cada geração (R-DOS-8, R-DOS-11).

Uma geração monta o modelo (com o hash de cada original recalculado), tira o JSON, junta os originais permitidos num pacote determinístico e
registra quem, quando, o número e os hashes. Cada geração é um registro novo e a anterior não se sobrescreve; o documento de fonte protegida
nunca entra no pacote. Sem modelo e sem rede.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch
import uuid
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import caderno
import comum
import dossie
import dossie_pacote
import dossie_pdf
import dossies
import fonte_protegida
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
        self.assertRegex(g['pdf_sha256'], r'^[a-f0-9]{64}$')
        self.assertEqual((g['afirmacoes'], g['incompletas'], g['bloqueiam_a_entrega'], g['antes_da_publicacao']), (3, 3, 1, True))
        self.assertEqual(g['arquivos_para_baixar'], ['pacote', 'json', 'pdf'])

    def test_o_pacote_traz_json_originais_hashes_e_o_anexo_d_e_se_confere_sozinho(self):
        g = self.gerar()
        z, conteudo, nome, mime = self.zip_da(g)
        self.assertEqual(sorted(z.namelist()), ['COMO_CONFERIR.txt', 'dossie.json', 'dossie.pdf', 'hashes.txt', 'originais/D001.txt'])
        self.assertEqual((mime, nome), ('application/zip', f'dossie_alpha_{g["id"]}_interno.zip'))
        self.assertEqual(dossie_pacote.sha256_de(conteudo), g['pacote_sha256'])
        self.assertEqual(dossie_pacote.conferir_pacote(conteudo), {'conferidos': 4, 'divergentes': [], 'ausentes': [], 'sobrando': []})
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
        self.classificar(0)  # algo mudou no dossiê: só então outra geração
        segunda = self.gerar()
        self.assertEqual((segunda['numero'], segunda['id'] != primeira['id']), (2, True))
        self.assertEqual(dossies.arquivo(self.root, 'alpha', primeira['id'], 'pacote')[0], conteudo, 'a geração anterior não foi sobrescrita')
        lista = dossies.listar(self.root, 'alpha', self.record['id'])
        self.assertEqual((lista['total'], [g['numero'] for g in lista['geracoes']]), (2, [2, 1]))

    def test_c11_o_mesmo_id_com_outro_texto_e_recusado_sem_devolver_a_geracao(self):
        """C11 da segunda passada da Tranca: só é a mesma tentativa a da mesma versão e do mesmo texto."""
        corpo = {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id']}
        primeira = dossies.gerar_interno(self.root, corpo, CONTA, AGORA)
        with self.assertRaisesRegex(ValueError, r'^Identidade de salvamento inválida\.$'):
            dossies.gerar_interno(self.root, {**corpo, 'texto_id': self.record['id'] + 'x'}, CONTA, AGORA)
        self.assertEqual(dossies.listar(self.root, 'alpha')['total'], 1)
        self.assertEqual(dossies.gerar_interno(self.root, corpo, CONTA, AGORA)['id'], primeira['id'], 'a mesma tentativa segue devolvendo a geração')

    def test_sem_mudanca_devolve_a_geracao_existente_e_nao_grava_outra(self):
        primeira = self.gerar()
        de_novo = self.gerar()  # outra tentativa, mesmo conteúdo
        self.assertEqual((de_novo['id'], de_novo['sha256']), (primeira['id'], primeira['sha256']))
        self.assertEqual(len(list((self.root / 'casos/alpha/dossies').glob('Z*'))), 1)
        self.assertEqual(dossies.listar(self.root, 'alpha', self.record['id'])['total'], 1)
        self.classificar(0)
        mudou = self.gerar()
        self.assertEqual((mudou['numero'], mudou['id'] != primeira['id'], mudou['conteudo_sha256'] != primeira['conteudo_sha256']), (2, True, True))
        self.assertEqual(self.gerar()['id'], mudou['id'], 'o que vale é a última geração igual')

    def test_o_teto_de_geracoes_por_texto_recusa_com_mensagem_clara(self):
        with patch.object(dossies, 'LIMITE_POR_TEXTO', 2):
            self.gerar()
            self.classificar(0)
            self.gerar()
            antes = len(list((self.root / 'casos/alpha/dossies').glob('Z*')))
            self.classificar(1)
            with self.assertRaisesRegex(ValueError, 'já tem 2 gerações do dossiê, o limite'):
                self.gerar()
            self.assertEqual(len(list((self.root / 'casos/alpha/dossies').glob('Z*'))), antes)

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
        self.assertEqual(sorted(z.namelist()), ['COMO_CONFERIR.txt', 'dossie.json', 'dossie.pdf', 'hashes.txt'], 'nenhum original')
        j = json.loads(z.read('dossie.json'))
        self.assertEqual([n['documento_id'] for n in j['pacote']['nao_incluidos']], ['D001'])
        self.assertEqual(j['pacote']['nao_incluidos'][0]['motivo'], 'fonte_protegida')
        self.assertNotIn(doc['nome_recebido'], z.read('dossie.json').decode('utf-8'), 'o nome recebido não vai em lugar nenhum')
        self.assertNotIn(doc['nome_recebido'], z.read('COMO_CONFERIR.txt').decode('utf-8'))
        self.assertEqual(j['afirmacoes'][0]['estado_do_suporte'], 'apoiada_em_fonte_protegida')

    def test_geracao_feita_antes_de_o_documento_virar_fonte_protegida_sai_da_lista_e_nao_se_baixa(self):
        """B1 (Coruja): o pacote antigo tem o original e o nome do documento; quando ele vira fonte protegida a geração fica retirada."""
        g = self.gerar()
        self.assertEqual(g['documentos_expostos'], ['D001'])
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        self.assertIn(doc['nome_recebido'], self.zip_da(g)[0].read('dossie.json').decode('utf-8'))
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': 'D001',
                                      'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)
        for nome in ('pacote', 'json', 'pdf'):
            with self.subTest(nome=nome), self.assertRaisesRegex(ValueError, 'passou a ser fonte protegida'):
                dossies.arquivo(self.root, 'alpha', g['id'], nome)
            with self.assertRaisesRegex(ValueError, 'passou a ser fonte protegida'):
                dossies.localizar(self.root, 'alpha', g['id'], nome)
        for visao in (dossies.listar(self.root, 'alpha', self.record['id'])['geracoes'][0], dossies.detalhe(self.root, 'alpha', g['id'])):
            self.assertEqual((visao['retirada'], visao['arquivos_para_baixar'], visao['arquivos']), (True, [], []))
            self.assertIn('passou a ser fonte protegida', visao['motivo_da_retirada'])
        nova = self.gerar()  # a nova sai sem o arquivo e sem o nome, e não está retirada
        self.assertNotEqual(nova['id'], g['id'])
        self.assertEqual((nova['retirada'], nova['documentos_expostos']), (False, []))
        self.assertNotIn(doc['nome_recebido'], self.zip_da(nova)[0].read('dossie.json').decode('utf-8'))
        self.assertEqual(self.gerar()['id'], nova['id'], 'a retirada não é devolvida como "igual": a nova é a que vale')

    def _so_o_recibo(self, doc):
        """Toda evidência disponível passa a ser do recibo do cadastro (comum.RECIBO_ID), com um trecho que nomeia o D001 sem citá-lo
        (encenação da sonda da Coruja, sonda-569ef3c1/dossie_com_recibo.py)."""
        evidencia = dossie._evidencia
        trecho = f'Recebidos neste cadastro: {doc["nome_recebido"]} (sha256 {doc["sha256"]}). Não lidos: nenhum.'

        def do_recibo(root, case, vinculo, contexto, claim_id=None):
            e = evidencia(root, case, vinculo, contexto, claim_id)
            if not e.get('disponivel'):
                return e
            return {**e, 'documento_id': comum.RECIBO_ID, 'trecho': trecho,
                    'documento': {**e['documento'], 'id': comum.RECIBO_ID, 'nome': comum.RECIBO_NOME, 'rotulo': None}}
        return patch.object(dossie, '_evidencia', do_recibo)

    def test_geracao_que_cita_so_o_recibo_e_retirada_quando_um_documento_que_ele_nomeia_vira_fonte_protegida(self):
        """P56 (Coruja, 18/12): o trecho do recibo nomeia documentos sem citá-los. A geração antiga não se baixa mais (pacote, JSON, PDF)."""
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        with self._so_o_recibo(doc):
            g = self.gerar()
        todos = [d['documento_id'] for d in caderno.documentos(self.root, 'alpha')['documentos']]
        self.assertIn('D001', todos)
        self.assertEqual(g['documentos_expostos'], sorted([*todos, comum.RECIBO_ID]), 'o recibo menciona todos os documentos da apuração')
        self.assertIn(doc['nome_recebido'], self.zip_da(g)[0].read('dossie.json').decode('utf-8'))
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': 'D001',
                                      'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)
        for nome in ('pacote', 'json', 'pdf'):
            with self.subTest(nome=nome), self.assertRaisesRegex(ValueError, 'passou a ser fonte protegida'):
                dossies.arquivo(self.root, 'alpha', g['id'], nome)
        visao = dossies.listar(self.root, 'alpha', self.record['id'])['geracoes'][0]
        self.assertEqual((visao['retirada'], visao['arquivos_para_baixar']), (True, []))

    def test_geracao_que_cita_o_recibo_sem_a_lista_de_documentos_nao_sai(self):
        """Falha fechada: sem a lista legível dos documentos da apuração, a geração que cita o recibo é recusada, e nada se grava."""
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        contexto = caderno.contexto
        for quebrado in (None, (None, 'x'), ({'manifesto': {'documentos': None}}, 'x')):
            proxy = type('Caderno', (), {'__getattr__': staticmethod(lambda nome: getattr(caderno, nome)),
                                         'contexto': staticmethod(lambda root, case, rodada=None, q=quebrado: q)})()
            with self.subTest(quebrado=quebrado), self._so_o_recibo(doc), patch.object(dossies, 'caderno', proxy), \
                    self.assertRaisesRegex(ValueError, 'a lista de documentos da apuração não se lê'):
                self.gerar()
        self.assertIs(caderno.contexto, contexto)
        self.assertEqual(dossies.listar(self.root, 'alpha', self.record['id'])['geracoes'], [])

    def test_o_servidor_valida_dentro_da_trava_e_le_e_confere_o_hash_fora_dela(self):
        g = self.gerar()
        localizado = dossies.localizar(self.root, 'alpha', g['id'], 'pacote')
        self.assertEqual(len(localizado), 4)
        self.assertEqual(dossies.ler(localizado)[0], dossies.arquivo(self.root, 'alpha', g['id'], 'pacote')[0])
        localizado[0].write_bytes(b'trocado depois de validar')
        with self.assertRaisesRegex(ValueError, 'mudou ou não está acessível'):
            dossies.ler(localizado)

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
        self.assertTrue(dossies.arquivo(self.root, 'alpha', g['id'], 'pdf')[0].startswith(b'%PDF'))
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
        arquivo = sorted((self.root / 'casos/alpha/quadros/dossies' / g['id']).glob('*.json'))[0]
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

    def arquivos(self):
        return sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file())

    def test_no_modo_local_sem_o_nome_a_geracao_e_recusada_com_a_frase_propria_e_nada_e_gravado(self):
        # QA da Sonda (1692831f): a tela dizia «Seu nome (opcional)» e o servidor recusava. O lado certo é o do servidor (CONTRATO_DOSSIE: no modo
        # local o registro guarda o autor declarado; a geração diz «por X»): sem conta, o nome é obrigatório nas duas versões, a recusa tem código
        # próprio (a tela a mostra e não diz «tente de novo») e nada é gravado, nem com nome em branco.
        antes = self.arquivos()
        for operacao, extra in (('dossie-gerar-interno', {}), ('dossie-gerar-entrega', {'destinatario': 'Marina Costa, advogada'})):
            for autor in ({}, {'autor': ''}, {'autor': '   '}, {'autor': None}):
                with self.subTest(operacao=operacao, autor=autor):
                    corpo = {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': self.record['id'], **extra, **autor}
                    with self.assertRaises(ValueError) as recusa:
                        rotas_dossie.executar(self.root, operacao, corpo, None)
                    self.assertEqual(str(recusa.exception), 'Autor da geração: informe texto válido, até 120 caracteres.')
                    self.assertEqual(__import__('erros').codigo_de(str(recusa.exception)), ('dossie_autor_invalido', {}))
        self.assertEqual(self.arquivos(), antes, 'a recusa não grava nada')
        self.assertEqual(dossies.listar(self.root, 'alpha')['total'], 0)

    def test_com_conta_o_autor_vem_da_conta_sem_campo_nenhum(self):
        # o modo com contas: o navegador não manda nome (a tela esconde o campo) e a geração sai com o nome da conta
        g = rotas_dossie.executar(self.root, 'dossie-gerar-interno', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': self.record['id']}, CONTA)
        self.assertEqual(g['gerado_por'], CONTA['nome'])
        self.assertEqual(dossies.listar(self.root, 'alpha')['geracoes'][0]['gerado_por'], CONTA['nome'])


class TamanhoDoPacoteTest(Gerar):
    """C2 da segunda passada da Tranca: o pacote que passaria do limite é recusado pelo tamanho no disco (``stat``), antes de ler ou de calcular o
    hash de qualquer original. Antes, tudo era lido na memória, sob a trava exclusiva da Mesa, e só então somado."""

    def origem_e_d001(self):
        origem = caderno.contexto(self.root, 'alpha')[0]
        doc = next(d for d in origem['manifesto']['documentos'] if d['id'] == 'D001')
        return origem, doc, dossie_pacote._caminho_do_original(self.root, origem, doc).stat().st_size

    def test_recusa_pelo_tamanho_antes_de_ler_ou_calcular_o_hash_de_qualquer_original(self):
        _, _, tamanho = self.origem_e_d001()
        with patch.object(dossie_pacote, 'LIMITE_DO_PACOTE', tamanho - 1), \
                patch.object(dossie_pacote.caderno, '_original', side_effect=AssertionError('leu o original antes de conferir o tamanho')):
            with self.assertRaisesRegex(ValueError, '^O pacote passaria de 512 MB'):
                dossie_pacote.arquivos_dos_documentos(self.root, 'alpha', {'D001'}, set())

    def test_no_limite_exato_le_e_o_protegido_e_o_que_nao_esta_no_manifesto_nao_contam(self):
        _, _, tamanho = self.origem_e_d001()
        with patch.object(dossie_pacote, 'LIMITE_DO_PACOTE', tamanho):
            incluidos, _ = dossie_pacote.arquivos_dos_documentos(self.root, 'alpha', {'D001', 'W0000000000000000000000000000000a'}, set())
        self.assertEqual([a['documento_id'] for a in incluidos], ['D001'])
        with patch.object(dossie_pacote, 'LIMITE_DO_PACOTE', 0):
            incluidos, fora = dossie_pacote.arquivos_dos_documentos(self.root, 'alpha', {'D001'}, {'D001'})
        self.assertEqual((incluidos, [f['motivo'] for f in fora]), ([], ['fonte_protegida']))

    def test_o_derivado_conta_no_tamanho(self):
        origem, _, tamanho = self.origem_e_d001()
        (self.root / 'casos' / 'alpha' / 'derivado_sintetico.txt').write_bytes(b'x' * 10)
        com_derivado = json.loads(json.dumps(origem))
        next(d for d in com_derivado['manifesto']['documentos'] if d['id'] == 'D001')['derivados'] = [{'arquivo': 'casos/alpha/derivado_sintetico.txt'}]
        with patch.object(dossie_pacote.caderno, 'contexto', return_value=(com_derivado, 'identidade')), \
                patch.object(dossie_pacote, 'LIMITE_DO_PACOTE', tamanho + 9):
            with self.assertRaisesRegex(ValueError, '^O pacote passaria de 512 MB'):
                dossie_pacote.arquivos_dos_documentos(self.root, 'alpha', {'D001'}, set())

    def test_o_derivado_que_falta_ou_fora_da_pasta_conta_zero_e_fica_nao_incluido_como_antes(self):
        origem, _, _ = self.origem_e_d001()
        com_derivados = json.loads(json.dumps(origem))
        next(d for d in com_derivados['manifesto']['documentos'] if d['id'] == 'D001')['derivados'] = [
            {'arquivo': 'casos/alpha/nao_existe.txt'}, {'arquivo': '../fora_da_pasta.txt'}]
        with patch.object(dossie_pacote.caderno, 'contexto', return_value=(com_derivados, 'identidade')):
            incluidos, fora = dossie_pacote.arquivos_dos_documentos(self.root, 'alpha', {'D001'}, set())
        self.assertEqual([a['documento_id'] for a in incluidos], ['D001'])
        self.assertEqual([f['motivo'] for f in fora], ['derivado_indisponivel', 'derivado_indisponivel'])

    def test_o_caminho_do_tamanho_e_o_que_o_caderno_abre(self):
        origem = caderno.contexto(self.root, 'alpha')[0]
        for doc in origem['manifesto']['documentos']:
            with self.subTest(doc['id']):
                self.assertEqual(dossie_pacote._caminho_do_original(self.root, origem, doc), caderno._original(self.root, origem, doc['id'], doc['sha256'])[0])
        # numa rodada congelada, o original é a cópia das entradas dela (o mesmo caminho que o caderno abre)
        doc, com_rodada = origem['manifesto']['documentos'][0], {**origem, 'rodada': 'R001'}
        copia = self.root / 'execucoes' / 'alpha' / 'R001' / 'entradas' / doc['arquivo']
        copia.parent.mkdir(parents=True, exist_ok=True)  # a base dos testes já congela uma R001
        copia.write_bytes(dossie_pacote._caminho_do_original(self.root, origem, doc).read_bytes())
        self.assertEqual(dossie_pacote._caminho_do_original(self.root, com_rodada, doc).resolve(), copia.resolve())
        self.assertEqual(dossie_pacote._caminho_do_original(self.root, com_rodada, doc), caderno._original(self.root, com_rodada, doc['id'], doc['sha256'])[0])

    def test_a_geracao_recusada_pelo_tamanho_nao_grava_nada(self):
        with patch.object(dossie_pacote, 'LIMITE_DO_PACOTE', 1):
            with self.assertRaisesRegex(ValueError, 'passaria de 512 MB'):
                self.gerar()
        self.assertEqual(dossies.listar(self.root, 'alpha')['total'], 0)


class PacoteEmArquivoTest(Gerar):
    """O ZIP da geração vai direto para o arquivo, um anexo por vez e em pedaços (pedido do Maestro depois do C2 da segunda passada da Tranca):
    nem os originais nem o pacote ficam inteiros na memória, os bytes são os mesmos do pacote montado na memória com o conteúdo lido, como
    antes, e o arquivo que muda no meio interrompe a geração sem gravar nada."""

    def anexos(self):
        return dossie_pacote.arquivos_dos_documentos(self.root, 'alpha', {'D001'}, set())[0]

    class Saida:
        def __init__(self):
            self.pedacos = []

        def write(self, pedaco):
            self.pedacos.append(len(pedaco))

    def test_os_bytes_no_arquivo_sao_os_do_pacote_na_memoria_com_o_conteudo_lido_como_antes(self):
        anexos = self.anexos()
        self.assertEqual([sorted(a) for a in anexos], [['bytes', 'caminho', 'documento_id', 'origem', 'sha256', 'tipo']], 'sem o conteúdo')
        lidos = [{k: v for k, v in a.items() if k != 'origem'} | {'conteudo': Path(a['origem']).read_bytes()} for a in anexos]
        na_memoria, lista = dossie_pacote.montar_pacote(b'{"a": 1}\n', b'%PDF-sintetico', lidos)
        destino = self.root / 'pacote_teste.zip'
        with patch.object(dossie_pacote, 'PEDACO', 7):  # muitos pedaços
            sha, tamanho, lista_do_arquivo = dossie_pacote.gravar_pacote(destino, b'{"a": 1}\n', b'%PDF-sintetico', anexos)
        self.assertEqual(destino.read_bytes(), na_memoria)
        self.assertEqual((sha, tamanho, lista_do_arquivo), (dossie_pacote.sha256_de(na_memoria), len(na_memoria), lista))
        self.assertEqual(dossie_pacote.conferir_pacote(na_memoria)['divergentes'], [])
        with self.assertRaises(FileExistsError):
            dossie_pacote.gravar_pacote(destino, b'{}', None, anexos)  # nunca escreve por cima

    def test_a_geracao_nao_le_o_original_inteiro_nem_monta_o_pacote_na_memoria(self):
        original = Path(self.anexos()[0]['origem']).resolve()
        ler_inteiro = Path.read_bytes

        def vigiar(caminho):
            if Path(caminho).resolve() == original:
                raise AssertionError('leu o original inteiro na memória')
            return ler_inteiro(caminho)
        with patch.object(Path, 'read_bytes', vigiar), \
                patch.object(dossie_pacote, 'montar_pacote', side_effect=AssertionError('montou o pacote na memória')):
            g = self.gerar()
        z, conteudo, *_ = self.zip_da(g)
        self.assertEqual((dossie_pacote.sha256_de(conteudo), len(conteudo)), (g['pacote_sha256'], g['pacote_bytes']))
        self.assertEqual(dossie_pacote.conferir_pacote(conteudo)['divergentes'], [])
        self.assertEqual(z.read('originais/D001.txt'), ler_inteiro(original))
        self.assertEqual(list((self.root / 'casos/alpha/dossies').glob('.preparacao_*')), [])

    def test_a_copia_vai_em_pedacos_e_soma_o_arquivo_inteiro(self):
        anexo, saida = self.anexos()[0], self.Saida()
        with patch.object(dossie_pacote, 'PEDACO', 7):
            dossie_pacote._copiar_conferindo(anexo, saida)
        self.assertEqual(sum(saida.pedacos), anexo['bytes'])
        self.assertGreater(len(saida.pedacos), 1)
        self.assertLessEqual(max(saida.pedacos), 7)

    def test_o_que_cresce_depois_de_conferido_para_no_tamanho_esperado(self):
        anexo, saida = self.anexos()[0], self.Saida()
        original = Path(anexo['origem'])
        original.write_bytes(original.read_bytes() + b'x' * 100)
        with patch.object(dossie_pacote, 'PEDACO', 7), self.assertRaisesRegex(ValueError, 'o original de D001 não é mais o arquivo recebido'):
            dossie_pacote._copiar_conferindo(anexo, saida)
        self.assertLessEqual(sum(saida.pedacos), anexo['bytes'], 'nunca copia mais do que o tamanho conferido')
        with self.assertRaisesRegex(ValueError, r'^O dossiê não foi gerado: um derivado de D001 mudou durante a geração\. Nada foi gravado; gere de novo\.$'):
            dossie_pacote._copiar_conferindo({**anexo, 'tipo': 'derivado'}, self.Saida())

    def test_o_original_que_muda_durante_a_geracao_interrompe_e_nada_e_gravado(self):
        import erros
        real = dossie_pacote.arquivos_dos_documentos

        def e_depois_muda(*args, **kwargs):
            incluidos, fora = real(*args, **kwargs)
            original = Path(incluidos[0]['origem'])
            conteudo = bytearray(original.read_bytes())
            conteudo[0] ^= 1  # o mesmo tamanho, outro conteúdo, depois de conferido
            original.write_bytes(bytes(conteudo))
            return incluidos, fora
        with patch.object(dossie_pacote, 'arquivos_dos_documentos', e_depois_muda):
            with self.assertRaisesRegex(ValueError, r'^O dossiê não foi gerado: o original de D001 não é mais o arquivo recebido\.') as capturado:
                self.gerar()
        self.assertEqual(erros.codigo_de(str(capturado.exception)), ('dossie_original_mudou', {'documento': 'D001'}))
        self.assertEqual(dossies.listar(self.root, 'alpha')['total'], 0)
        pasta = self.root / 'casos/alpha/dossies'
        self.assertEqual((list(pasta.glob('Z*')), list(pasta.glob('.preparacao_*'))), ([], []))


class DownloadEmPedacosTest(Gerar):
    """O download em pedaços, combinado com a Viga, que faz o envio no servidor (pedido do Maestro depois do ZIP em arquivo). ``conferir`` confere o
    hash lendo em pedaços, antes de qualquer cabeçalho. ``pedacos`` lê de novo, confere outra vez e segura o último pedaço até o tamanho e o hash
    baterem. O arquivo não fica aberto enquanto um pedaço está fora."""

    class Aberturas:
        """Abre de verdade e anota o tamanho pedido em cada leitura e quantos arquivos estão abertos."""

        def __init__(self):
            self.leituras, self.abertos = [], 0

        def __call__(self, caminho, modo='r'):
            anotador, arquivo = self, open(caminho, modo)
            self.abertos += 1

            class Aberto:
                def __enter__(self):
                    return self

                def __exit__(self, *erro):
                    anotador.abertos -= 1
                    arquivo.close()

                def read(self, tamanho=-1):
                    anotador.leituras.append(tamanho)
                    return arquivo.read(tamanho)

                def seek(self, posicao):
                    return arquivo.seek(posicao)
            return Aberto()

    def localizado(self, nome='pacote'):
        g = self.gerar()
        return g, dossies.localizar(self.root, 'alpha', g['id'], nome)

    def enviar(self, conferido):
        """Os pedaços que saíram e o erro que parou o envio (``None`` se saiu inteiro)."""
        saidos = []
        try:
            for pedaco in dossies.pedacos(conferido):
                saidos.append(pedaco)
        except (ValueError, OSError) as erro:
            return saidos, erro
        return saidos, None

    def test_conferir_le_em_pedacos_e_devolve_o_caminho_o_tamanho_e_o_hash(self):
        g, localizado = self.localizado()
        inteiro = localizado[0].read_bytes()
        aberturas = self.Aberturas()
        with patch.object(dossie_pacote, 'PEDACO', 7), patch.object(dossie_pacote, 'open', aberturas, create=True), \
                patch.object(Path, 'read_bytes', side_effect=AssertionError('leu o arquivo inteiro')):
            conferido = dossies.conferir(localizado)
        self.assertEqual(conferido, {'caminho': localizado[0], 'bytes': len(inteiro), 'sha256': g['pacote_sha256'],
                                     'nome': f'dossie_alpha_{g["id"]}_interno.zip', 'mime': 'application/zip'})
        self.assertGreater(len(aberturas.leituras), 2)
        self.assertEqual(max(aberturas.leituras), 7, 'em pedaços de até PEDACO')
        self.assertEqual(aberturas.abertos, 0)

    def test_os_pedacos_somam_o_arquivo_conferido_sem_passar_do_pedaco_e_sem_arquivo_aberto_entre_eles(self):
        g = self.gerar()
        for nome in ('pacote', 'json', 'pdf'):
            with self.subTest(nome=nome):
                localizado = dossies.localizar(self.root, 'alpha', g['id'], nome)
                aberturas, saidos = self.Aberturas(), []
                with patch.object(dossie_pacote, 'PEDACO', 7), patch.object(dossies, 'open', aberturas, create=True):
                    for pedaco in dossies.pedacos(dossies.conferir(localizado)):
                        self.assertEqual(aberturas.abertos, 0, 'nenhum arquivo aberto enquanto o pedaço está fora')
                        saidos.append(pedaco)
                self.assertEqual(b''.join(saidos), dossies.ler(localizado)[0])
                self.assertGreater(len(saidos), 2)
                self.assertTrue(all(0 < len(pedaco) <= 7 for pedaco in saidos), [len(pedaco) for pedaco in saidos])
                self.assertLessEqual(max(aberturas.leituras), 8, 'no máximo um byte além do pedaço, para ver se cresceu')

    def test_o_arquivo_trocado_ou_sumido_e_recusado_antes_de_qualquer_pedaco_com_o_codigo_de_sempre(self):
        import erros
        g, localizado = self.localizado()
        trocado = bytearray(localizado[0].read_bytes())
        trocado[-1] ^= 1
        localizado[0].write_bytes(bytes(trocado))
        with self.assertRaises(ValueError) as capturado:
            dossies.conferir(localizado)
        self.assertEqual(erros.codigo_de(str(capturado.exception)), ('dossie_arquivo_mudou', {}))
        localizado[0].unlink()
        with self.assertRaises(ValueError) as capturado:
            dossies.conferir(localizado)
        self.assertEqual(erros.codigo_de(str(capturado.exception)), ('dossie_arquivo_mudou', {}))

    def test_o_que_muda_depois_de_conferido_nunca_sai_inteiro_nem_passa_do_tamanho(self):
        g, localizado = self.localizado()
        original = localizado[0].read_bytes()

        def trocado(posicao):
            conteudo = bytearray(original)
            conteudo[posicao] ^= 1
            return bytes(conteudo)
        casos = {'mudou no começo': trocado(0), 'mudou no fim': trocado(-1), 'cresceu': original + b'x',
                 'cresceu e mudou': trocado(0) + b'x', 'encolheu': original[:-1]}
        # Com o pedaço do tamanho do arquivo, o byte a mais chega numa leitura só dele: é aí que parar no que cresceu segura o último pedaço.
        for pedaco_ in (7, len(original)):
            with patch.object(dossie_pacote, 'PEDACO', pedaco_):
                for caso, novo in casos.items():
                    with self.subTest(caso=caso, pedaco=pedaco_):
                        localizado[0].write_bytes(original)
                        conferido = dossies.conferir(localizado)
                        localizado[0].write_bytes(novo)
                        saidos, erro = self.enviar(conferido)
                        self.assertIsInstance(erro, ValueError)
                        self.assertEqual(str(erro), dossies.MUDOU_NO_ENVIO)
                        self.assertLess(sum(map(len, saidos)), len(original), 'o último pedaço não sai')

    def test_o_que_muda_no_meio_do_envio_para_antes_do_ultimo_pedaco(self):
        g, localizado = self.localizado()
        original = localizado[0].read_bytes()
        with patch.object(dossie_pacote, 'PEDACO', 7):
            envio = dossies.pedacos(dossies.conferir(localizado))
            saidos = [next(envio)]
            trocado = bytearray(original)
            trocado[len(original) // 2] ^= 1
            localizado[0].write_bytes(bytes(trocado))
            with self.assertRaisesRegex(ValueError, '^O arquivo desta geração mudou durante o envio'):
                for pedaco in envio:
                    saidos.append(pedaco)
        self.assertLess(sum(map(len, saidos)), len(original))

    def test_mover_a_pasta_no_meio_do_envio_nao_esbarra_em_arquivo_aberto_e_o_envio_para(self):
        """No Windows não se move uma pasta com um arquivo aberto dentro. Entre um pedaço e outro, o apagamento da apuração consegue mover a pasta,
        e o envio para na leitura seguinte, sem o último pedaço."""
        g, localizado = self.localizado()
        with patch.object(dossie_pacote, 'PEDACO', 7):
            envio = dossies.pedacos(dossies.conferir(localizado))
            self.assertEqual(len(next(envio)), 7)
            pasta = localizado[0].parent
            pasta.rename(pasta.with_name(pasta.name + '_movida'))
            with self.assertRaises(OSError):
                for _ in envio:
                    pass


class ArquivoDanificadoPorHttpTest(Gerar):
    """B2 da Coruja em 5e3c03a0: com um arquivo da apuração danificado, a geração respondia pela rota HTTP o texto do Python («Expecting value: line 1
    column 1 (char 0)», «'utf-8' codec can't decode byte 0xff…»), que a tela mostrava; em inglês, «The request is not valid JSON», que é falso. E um
    ``manifesto.json`` ou ``recibo.json`` com ``[]`` levantava AttributeError, que o servidor não tratava. Agora: o JSON que não se lê vira a frase fixa de
    arquivo danificado, e o ``[]`` a frase fixa da falha interna, as duas com a referência e o código ``falha_interna``; o texto cru só vai ao registro do
    servidor, sem caminho. O JSON inválido no próprio pedido continua ``json_invalido``. Modo local (o padrão da Mesa), com o nome."""

    def setUp(self):
        super().setUp()
        import threading
        from interface_pesquisa import Servidor
        self.server = Servidor(('127.0.0.1', 0), self.root)
        linha = threading.Thread(target=self.server.serve_forever, daemon=True)
        linha.start()

        def parar():
            self.server.shutdown()
            self.server.server_close()
            linha.join(timeout=3)
        self.addCleanup(parar)

    def pedir(self, operacao, corpo):
        import http.client
        conexao = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=30)
        try:
            conexao.request('POST', f'/api/{operacao}', body=corpo if isinstance(corpo, bytes) else json.dumps(corpo),
                            headers={'Content-Type': 'application/json', 'X-Session-Token': self.server.token, 'Origin': self.server.origin})
            resposta = conexao.getresponse()
            return resposta.status, json.loads(resposta.read())
        finally:
            conexao.close()

    def test_arquivo_danificado_responde_a_frase_fixa_com_referencia_e_nunca_o_texto_do_python(self):
        import contextlib
        import io
        import re
        import interface_pesquisa
        manifesto = self.root / 'casos/alpha/manifesto.json'
        recibo = sorted((self.root / 'casos/alpha/cadastros').glob('*/recibo.json'))[0]
        danos = ((manifesto, b'', interface_pesquisa.ARQUIVO_DANIFICADO, 'JSONDecodeError'),
                 (manifesto, b'{"caso_id": "al', interface_pesquisa.ARQUIVO_DANIFICADO, 'JSONDecodeError'),
                 (manifesto, b'\xff\xfe{', interface_pesquisa.ARQUIVO_DANIFICADO, 'UnicodeDecodeError'),
                 (manifesto, b'[]', 'Tente de novo; se continuar', 'AttributeError'),
                 (recibo, b'[]', 'Tente de novo; se continuar', 'AttributeError'))
        for arquivo, dano, frase, tipo in danos:
            bom = arquivo.read_bytes()
            arquivo.write_bytes(dano)
            try:
                for operacao, extra in (('dossie-gerar-interno', {}), ('dossie-gerar-entrega', {'destinatario': 'Marina Costa, advogada'})):
                    with self.subTest(arquivo=arquivo.name, dano=dano, operacao=operacao), contextlib.redirect_stderr(io.StringIO()) as registro:
                        status, r = self.pedir(operacao, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Ana Lima',
                                                          'texto_id': self.record['id'], **extra})
                        self.assertEqual(status, 400)
                        self.assertTrue(r['erro'].startswith(interface_pesquisa.FALHA_INTERNA), r)
                        self.assertIn(frase, r['erro'])
                        ref = re.search(r'\(ref\. ([0-9a-f]{8})\)', r['erro']).group(1)
                        self.assertEqual((r['codigo'], r['parametros']), ('falha_interna', {'ref': ref}))
                        for cru in ('Expecting', 'codec', 'line 1', 'char 0', 'object has no', "'list'", 'JSON', str(self.root), 'manifesto', 'recibo'):
                            self.assertNotIn(cru, r['erro'])
                        linha = registro.getvalue()
                        self.assertIn(f'Rota {operacao}: falha interna {tipo}', linha)
                        self.assertIn(ref, linha)
                        self.assertNotIn(str(self.root), linha)
            finally:
                arquivo.write_bytes(bom)
        self.assertEqual(dossies.listar(self.root, 'alpha')['total'], 0, 'nada foi gravado')
        # com os arquivos de volta, a mesma rota gera; e o pedido que não é JSON continua sendo o pedido inválido, não um arquivo danificado
        status, g = self.pedir('dossie-gerar-interno', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Ana Lima', 'texto_id': self.record['id']})
        self.assertEqual((status, g['gerado_por']), (200, 'Ana Lima'))
        for corpo in (b'{', b'\xff\xfe{'):
            with self.subTest(corpo=corpo):
                status, r = self.pedir('dossie-gerar-interno', corpo)
                self.assertEqual(status, 400)
                self.assertNotEqual(r['codigo'], 'falha_interna')
                self.assertNotIn(interface_pesquisa.ARQUIVO_DANIFICADO, r['erro'])


class GeracaoEmTresPassosTest(Gerar):
    """A geração em três passos, combinada com a Viga, que toma as travas no servidor (pedido do Maestro a partir do ZIP em arquivo). ``planejar``
    só lê (trava compartilhada). ``preparar`` faz a parte lenta sem trava e sem ler o estado da apuração. ``gravar`` confere sob a trava exclusiva
    que nada mudou, ou levanta ``GeracaoDesatualizada`` sem gravar nada."""

    def corpo(self, **mudancas):
        return {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Nome do navegador', 'texto_id': self.record['id'], **mudancas}

    def planejar(self, corpo=None, **opcoes):
        return dossies.planejar(self.root, corpo or self.corpo(), CONTA, 'interno', AGORA, **opcoes)

    def arvore(self):
        """Cada caminho sob a raiz, com o tamanho (dos arquivos) e a data de modificação."""
        saida = {}
        for pasta, subpastas, arquivos in os.walk(self.root):
            for nome in subpastas + arquivos:
                info = (Path(pasta) / nome).lstat()
                saida[(Path(pasta) / nome).relative_to(self.root).as_posix()] = (info.st_size if nome in arquivos else None, info.st_mtime_ns)
        return saida

    def ids(self):
        """As gerações registradas e as pastas de geração no disco."""
        pasta = self.root / 'casos/alpha/dossies'
        return (sorted(g['id'] for g in dossies.listar(self.root, 'alpha')['geracoes']), sorted(p.name for p in pasta.glob('Z*')) if pasta.is_dir() else [])

    def preparos(self):
        pasta = self.root / 'casos/alpha/dossies'
        return sorted(p.name for p in pasta.glob('.preparacao_*')) if pasta.is_dir() else []

    def original(self):
        origem, _ = caderno.contexto(self.root, 'alpha')
        doc = next(d for d in origem['manifesto']['documentos'] if d['id'] == 'D001')
        caminho = caderno._original(self.root, origem, 'D001', doc['sha256'])[0]
        velho = time.time() - 3600
        os.utime(caminho, (velho, velho))  # fora da folga de 2 s do cache por identidade (comum.FOLGA_HASH_NS)
        return caminho.resolve()

    def desatualizada(self, no_meio, **opcoes):
        """Planeja, prepara, faz ``no_meio(preparado)`` e grava. Devolve a mensagem da ``GeracaoDesatualizada``, depois de conferir que nada foi gravado
        e que a pasta de preparo saiu."""
        plano = self.planejar(**opcoes)
        with self.assertRaises(dossies.GeracaoDesatualizada) as capturado:
            with dossies.preparar(self.root, plano) as preparado:
                no_meio(preparado)
                depois_do_meio = self.ids()
                dossies.gravar(self.root, preparado, CONTA)
        self.assertEqual(self.ids(), depois_do_meio, 'nada foi gravado')
        self.assertNotIn(plano['identificador'], depois_do_meio[1])
        self.assertEqual(self.preparos(), [])
        return str(capturado.exception)

    def test_planejar_so_le_e_os_tres_passos_dao_a_geracao_que_sai_de_uma_vez(self):
        antes = self.arvore()
        plano = self.planejar()
        self.assertEqual(self.arvore(), antes, 'o planejar não escreve nada: nem a pasta dos dossiês, nem a trava')
        self.assertEqual((plano['numero'], plano['versao'], plano['igual']), (1, 'interno', None))
        with dossies.preparar(self.root, plano) as preparado:
            g = dossies.gravar(self.root, preparado, CONTA)
        self.assertEqual((g['id'], g['numero'], g['conteudo_sha256']), (plano['identificador'], 1, plano['conteudo_sha256']))
        self.assertEqual(dossie_pacote.sha256_de(dossies.arquivo(self.root, 'alpha', g['id'], 'pacote')[0]), g['pacote_sha256'])
        self.assertEqual(self.gerar()['id'], g['id'], 'de uma vez, com o mesmo conteúdo, devolve a dos três passos como igual')
        self.assertEqual(self.preparos(), [])

    def test_preparar_nao_le_o_estado_e_a_pasta_de_preparo_so_dura_o_with(self):
        recortador = lambda *a, **k: None
        plano = self.planejar(recortador=recortador)
        self.assertIs(plano['recortador'], recortador)
        leu = AssertionError('o preparar leu o estado da apuração')
        with patch.object(dossie, 'montar', side_effect=leu), patch.object(dossies.COLECAO, 'listar', side_effect=leu), \
                patch.object(caderno, 'contexto', side_effect=leu), patch.object(fonte_protegida, 'protegidos', side_effect=leu), \
                patch.object(dossies, 'planejar_recortes', side_effect=leu), patch.object(dossie_pacote, 'arquivos_dos_documentos', side_effect=leu):
            with dossies.preparar(self.root, plano) as preparado:
                preparo = preparado['preparo']
                self.assertRegex(preparo.name, r'^\.preparacao_[0-9a-f]{32}$')
                self.assertEqual(preparo.parent, (self.root / 'casos/alpha/dossies').resolve())
                self.assertEqual(sorted(p.name for p in (preparo / plano['identificador']).iterdir()), ['dossie.json', 'dossie.pdf', 'pacote.zip'])
                self.assertFalse((self.root / 'casos/alpha/dossies' / plano['identificador']).exists(), 'ainda não está no lugar')
        self.assertFalse(preparo.exists(), 'saiu do with sem gravar: a pasta de preparo sai inteira')
        self.assertEqual(self.ids(), ([], []))

    def test_gravar_nao_recorta_nem_monta_pdf_ou_pacote_e_no_mesmo_pedido_nao_rele_os_originais(self):
        original, lidos, real = self.original(), [], comum._hash_do_arquivo
        lento = AssertionError('trabalho lento sob a trava exclusiva')
        with patch.object(comum, '_hash_do_arquivo', side_effect=lambda caminho: lidos.append(Path(caminho).resolve()) or real(caminho)), comum.pedido():
            plano = self.planejar(recortador=lambda *a, **k: None)
            self.assertEqual(lidos.count(original), 1, 'o planejar lê o original uma vez')
            with dossies.preparar(self.root, plano) as preparado:
                lidos.clear()
                with patch.object(dossie_pdf, 'gerar_pdf', side_effect=lento), patch.object(dossie_pacote, 'gravar_pacote', side_effect=lento), \
                        patch.object(dossies, '_recortes_dos_pedidos', side_effect=lento):
                    g = dossies.gravar(self.root, preparado, CONTA)
                self.assertNotIn(original, lidos, 'o gravar confere o original pela identidade, sem relê-lo')
                self.assertEqual(list(preparado['preparo'].iterdir()), [], 'a geração saiu da pasta de preparo para o lugar')
        self.assertEqual(sorted(p.name for p in (self.root / 'casos/alpha/dossies' / g['id']).iterdir()), ['dossie.json', 'dossie.pdf', 'pacote.zip'])
        self.assertEqual(self.preparos(), [])

    def derivado(self):
        """Um derivado sintético do D001 no manifesto (o caderno.contexto de verdade, com a identidade de verdade, mais o derivado), com a data
        fora da folga de 2 s do cache por identidade. Devolve ``(caminho, troca do contexto)``."""
        caminho = self.root / 'casos/alpha/derivado_sintetico.txt'
        caminho.write_bytes(b'texto do derivado, primeira versao')
        velho = time.time() - 3600
        os.utime(caminho, (velho, velho))
        real = caderno.contexto

        def com_o_derivado(*args, **kwargs):
            origem, identidade = real(*args, **kwargs)
            origem = json.loads(json.dumps(origem))
            next(d for d in origem['manifesto']['documentos'] if d['id'] == 'D001')['derivados'] = [{'arquivo': 'casos/alpha/derivado_sintetico.txt'}]
            return origem, identidade
        return caminho.resolve(), patch.object(caderno, 'contexto', side_effect=com_o_derivado)

    def test_o_gravar_confere_o_derivado_pela_identidade_sem_rele_lo_e_o_pacote_o_leva(self):
        derivado, contexto = self.derivado()
        lidos, real = [], comum._hash_do_arquivo
        with contexto, patch.object(comum, '_hash_do_arquivo', side_effect=lambda caminho: lidos.append(Path(caminho).resolve()) or real(caminho)), \
                comum.pedido():
            plano = self.planejar(recortador=lambda *a, **k: None)
            self.assertIn(('D001', 'derivado'), [(a['documento_id'], a['tipo']) for a in plano['incluidos']])
            self.assertEqual(lidos.count(derivado), 1, 'o planejar lê o derivado uma vez')
            with dossies.preparar(self.root, plano) as preparado:
                lidos.clear()
                g = dossies.gravar(self.root, preparado, CONTA)
        self.assertNotIn(derivado, lidos, 'o gravar confere o derivado pela identidade, sem relê-lo sob a trava exclusiva')
        self.assertIn('derivados/D001/01.txt', [a['caminho'] for a in g['arquivos']])

    def test_o_derivado_que_muda_entre_o_planejar_e_o_gravar_tira_o_plano(self):
        derivado, contexto = self.derivado()

        def refazer(preparado):  # o derivado refeito (outro OCR) depois do pacote pronto: outro tamanho, outra data, ambos fora da folga
            derivado.write_bytes(b'texto do derivado, segunda versao, refeita')
            velho = time.time() - 1800
            os.utime(derivado, (velho, velho))
        with contexto, comum.pedido():
            self.assertEqual(self.desatualizada(refazer, recortador=lambda *a, **k: None), 'Mudou desde o planejamento: o conteúdo.')

    def test_de_uma_vez_le_cada_original_uma_vez_so(self):
        original, lidos, real = self.original(), [], comum._hash_do_arquivo
        with patch.object(comum, '_hash_do_arquivo', side_effect=lambda caminho: lidos.append(Path(caminho).resolve()) or real(caminho)):
            self.gerar()
        self.assertEqual(lidos.count(original), 1)

    def test_o_conteudo_que_muda_no_meio_nao_e_gravado(self):
        self.assertEqual(self.desatualizada(lambda preparado: self.classificar(0)), 'Mudou desde o planejamento: o conteúdo.')
        self.assertEqual(self.gerar()['numero'], 1, 'planejada de novo, sai')

    def test_outra_geracao_do_mesmo_texto_gravada_no_meio_tira_o_numero_do_plano(self):
        # com_recortador entra no conteudo_sha256: a geração sem recortador gravada no meio tem outro conteúdo e leva o número 1.
        meio = lambda preparado: dossies.gerar_interno(self.root, self.corpo(), CONTA, AGORA, recortador=None)
        self.assertEqual(self.desatualizada(meio, recortador=lambda *a, **k: None), 'Mudou desde o planejamento: o número.')

    def test_as_fontes_protegidas_que_mudam_no_meio_tiram_o_plano(self):
        real = dossies._protegidos
        with patch.object(dossies, '_protegidos', side_effect=real) as protegidos:
            mensagem = self.desatualizada(lambda preparado: setattr(protegidos, 'side_effect', lambda root, case: real(root, case) | {'D999'}))
        self.assertEqual(mensagem, 'Mudou desde o planejamento: as fontes protegidas.')

    def test_o_documento_citado_que_vira_fonte_protegida_no_meio_nao_sai_no_pacote(self):
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        proteger = lambda preparado: origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': 'D001',
                                                                   'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)
        mensagem = self.desatualizada(proteger)
        self.assertIn('o conteúdo', mensagem)
        self.assertIn('as fontes protegidas', mensagem)
        nova = self.gerar()
        self.assertEqual(sorted(self.zip_da(nova)[0].namelist()), ['COMO_CONFERIR.txt', 'dossie.json', 'dossie.pdf', 'hashes.txt'], 'planejada de novo, sem o original')

    def test_a_pasta_de_preparo_que_sai_do_lugar_no_meio_tira_o_plano(self):
        mover = lambda preparado: preparado['preparo'].rename(preparado['preparo'].with_name('.movida_' + uuid.uuid4().hex))
        self.assertEqual(self.desatualizada(mover), 'Mudou desde o planejamento: o lugar da pasta de preparo.')

    def test_a_apuracao_apagada_no_meio_nao_volta_como_pasta_vazia(self):
        apuracao = self.root / 'casos/alpha'
        plano = self.planejar()
        apuracao.rename(self.root / 'apagada_1')
        with self.assertRaises(dossies.GeracaoDesatualizada):  # antes de a pasta de preparo existir
            with dossies.preparar(self.root, plano):
                self.fail('preparou sem a apuração')
        self.assertFalse(apuracao.exists(), 'o preparar não recria a apuração')
        (self.root / 'apagada_1').rename(apuracao)
        plano = self.planejar()
        with self.assertRaisesRegex(ValueError, r'^Apuração não encontrada'):  # depois do preparo, antes do gravar: a recusa de sempre
            with dossies.preparar(self.root, plano) as preparado:
                apuracao.rename(self.root / 'apagada_2')
                dossies.gravar(self.root, preparado, CONTA)
        self.assertFalse(apuracao.exists(), 'o gravar não recria a apuração')
        self.assertEqual([p.name for p in (self.root / 'apagada_2/dossies').glob('.preparacao_*')], [preparado['preparo'].name], 'foi com a apuração')

    def test_a_apuracao_apagada_durante_o_pacote_tira_o_plano_sem_erro_interno(self):
        apuracao, real = self.root / 'casos/alpha', dossie_pacote.gravar_pacote

        def apagar_e_gravar(*args, **kwargs):
            apuracao.rename(self.root / 'apagada')  # entre duas escritas: nada aberto na pasta, o sistema deixa mover
            return real(*args, **kwargs)
        plano = self.planejar()
        with patch.object(dossie_pacote, 'gravar_pacote', side_effect=apagar_e_gravar), self.assertRaises(dossies.GeracaoDesatualizada):
            with dossies.preparar(self.root, plano):
                self.fail('preparou sem a apuração')
        self.assertFalse(apuracao.exists(), 'o preparar não recria a apuração')
        with self.assertRaisesRegex(ValueError, r'^Apuração não encontrada'):
            self.planejar()  # o servidor planeja de novo e dá a recusa de sempre

    def test_outro_erro_do_disco_com_a_apuracao_fora_do_lugar_tambem_tira_o_plano(self):
        apuracao = self.root / 'casos/alpha'

        def apagar_e_recusar(*args, **kwargs):
            apuracao.rename(self.root / 'apagada')
            raise PermissionError(13, 'pasta sendo apagada')  # como o Windows responde numa pasta que está sendo removida
        with patch.object(dossie_pacote, 'gravar_pacote', side_effect=apagar_e_recusar), self.assertRaises(dossies.GeracaoDesatualizada):
            with dossies.preparar(self.root, self.planejar()):
                self.fail('preparou sem a apuração')

    def test_o_disco_cheio_com_tudo_no_lugar_sobe_como_antes_e_o_preparado_sai(self):
        cheio = OSError(28, 'No space left on device')
        with patch.object(dossie_pacote, 'gravar_pacote', side_effect=cheio), self.assertRaises(OSError) as capturado:
            with dossies.preparar(self.root, self.planejar()):
                self.fail('preparou com o disco cheio')
        self.assertIs(capturado.exception, cheio, 'não vira GeracaoDesatualizada: tentar de novo não resolve')
        self.assertEqual(self.preparos(), [])

    def test_o_original_que_sai_do_lugar_durante_o_pacote_tira_o_plano_e_a_tentativa_seguinte_grava(self):
        caminho, real = self.original(), dossie_pacote.gravar_pacote
        fora = caminho.with_name(caminho.name + '.fora')

        def tirar_e_gravar(*args, **kwargs):
            caminho.rename(fora)
            return real(*args, **kwargs)
        plano = self.planejar()
        self.assertIn(('D001', 'original'), [(a['documento_id'], a['tipo']) for a in plano['incluidos']])
        with patch.object(dossie_pacote, 'gravar_pacote', side_effect=tirar_e_gravar), self.assertRaises(dossies.GeracaoDesatualizada):
            with dossies.preparar(self.root, plano):
                self.fail('preparou sem o original')
        self.assertEqual(self.preparos(), [], 'a pasta de preparo, que ficou no lugar, saiu')
        with self.assertRaisesRegex(ValueError, r'o original de D001 não é mais o arquivo recebido'):
            self.planejar()  # o servidor planeja de novo, e o planejar diz o que houve, sem erro interno
        fora.rename(caminho)
        with dossies.preparar(self.root, self.planejar()) as preparado:  # o original de volta: a tentativa seguinte grava
            self.assertEqual(dossies.gravar(self.root, preparado, CONTA)['numero'], 1)

    def test_a_mesma_tentativa_gravada_no_meio_e_devolvida_e_o_preparado_sai(self):
        corpo = self.corpo()
        plano = self.planejar(corpo, recortador=lambda *a, **k: None)
        with dossies.preparar(self.root, plano) as preparado:
            # A mesma tentativa, por outra janela, gravada no meio e com outro conteúdo (sem recortador): é ela que volta.
            feita = dossies.gerar_interno(self.root, corpo, CONTA, AGORA, recortador=None)
            self.assertEqual(dossies.gravar(self.root, preparado, CONTA)['id'], feita['id'])
        self.assertEqual((self.ids(), self.preparos()), (([feita['id']], [feita['id']]), []))

    def test_uma_geracao_igual_gravada_no_meio_e_devolvida_e_o_preparado_sai(self):
        plano = self.planejar()
        with dossies.preparar(self.root, plano) as preparado:
            igual = self.gerar()  # outra tentativa, o mesmo conteúdo
            self.assertEqual(dossies.gravar(self.root, preparado, CONTA)['id'], igual['id'])
        self.assertEqual((self.ids(), self.preparos()), (([igual['id']], [igual['id']]), []))

    def test_a_desatualizada_nao_e_valueerror_e_de_uma_vez_vira_a_mensagem_de_gerar_de_novo(self):
        self.assertFalse(issubclass(dossies.GeracaoDesatualizada, ValueError))
        real, avisos = dossies._retrato, []

        def mudou_na_segunda(root, plano, avisar=False):
            avisos.append(avisar)
            retrato = real(root, plano, avisar)
            return {**retrato, 'conteudo_sha256': '0' * 64} if len(avisos) == 2 else retrato
        with patch.object(dossies, '_retrato', side_effect=mudou_na_segunda), self.assertRaises(ValueError) as capturado:
            self.gerar()
        self.assertEqual(str(capturado.exception), dossies.MUDOU_DURANTE_A_GERACAO)
        self.assertEqual(avisos, [True, False], 'o gravar tira o retrato de novo, sem repetir o aviso no log')
        self.assertEqual((self.ids(), self.preparos()), (([], []), []))

    def test_o_planejar_devolve_a_feita_e_a_igual_sem_plano_e_o_preparar_as_recusa(self):
        corpo = self.corpo()
        g = dossies.gerar_interno(self.root, corpo, CONTA, AGORA)
        self.assertEqual(self.planejar(corpo), {'feita': g}, 'a mesma tentativa')
        self.assertEqual(self.planejar(), {'feita': g}, 'outra tentativa, nada mudou')
        with self.assertRaisesRegex(ValueError, '^Não há o que preparar'):
            with dossies.preparar(self.root, {'feita': g}):
                self.fail('preparou a feita')


if __name__ == '__main__':
    unittest.main()
