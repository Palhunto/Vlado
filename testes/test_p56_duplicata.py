"""P56 e a duplicata: o documento protegido recebido sob mais de um nome (notas da Coruja na sonda da b6008d42, 18/12).

O mesmo conteúdo que chega com dois nomes vira um documento só, e o recibo do lote guarda uma linha por arquivo, cada uma com o seu nome e o
mesmo ``documento_id``. A troca por par (``fonte_protegida._pares``) só conhecia o ``nome_recebido`` do documento; o outro nome passava:
1. em ``fonte_protegida.ocultar`` do recibo do envio;
2. na exportação da apuração inteira (``exportar_caso``), no ``recibo.json`` do lote.
Vale também para o mesmo arquivo reenviado com outro nome num lote seguinte. Só dados sintéticos; sem modelo e sem rede.
"""
import io
import json
from pathlib import Path
import sys
import unittest
import uuid
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cadastrar_documentos as cadastro
import caderno
from comum import ler_json
import exportar_caso
import fonte_protegida
import origens
import test_codex_integracao as integracao

MARCA = 'zefa'  # qualquer pedaço dos nomes sintéticos abaixo
CONTEUDO = 'Relato sintético da fonte: a reunião foi no dia 3, às 10 horas.'


class DuplicataProtegidaTest(unittest.TestCase):
    setUp = integracao.CodexIntegrationTest.setUp

    def enviar(self, *nomes):
        pasta = self.root / f'recebidos_{uuid.uuid4().hex[:8]}'
        pasta.mkdir()
        fontes = []
        for nome in nomes:
            (pasta / nome).write_text(CONTEUDO, encoding='utf-8')
            fontes.append(pasta / nome)
        return cadastro.cadastrar(self.root, 'alpha', fontes, natureza='sinteticos')

    def documento(self):
        return next(d for d in ler_json(self.root / 'casos/alpha/manifesto.json')['documentos'] if MARCA in d['nome_recebido'].lower())

    def proteger(self, documento_id):
        doc = next(d for d in caderno.documentos(self.root, 'alpha')['documentos'] if d['documento_id'] == documento_id)
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': documento_id,
                                      'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'},
                          {'id': 'conta-ana', 'nome': 'Conta Sintetica'})
        self.assertIn(documento_id, fonte_protegida.protegidos(self.root, 'alpha'))

    def exportado(self):
        destino = io.BytesIO()
        exportar_caso.montar(self.root, 'alpha', destino)
        with zipfile.ZipFile(io.BytesIO(destino.getvalue())) as pacote:
            return {nome: pacote.read(nome) for nome in pacote.namelist()}

    def com_a_marca(self, conteudo):
        return sorted(nome for nome, dados in conteudo.items() if MARCA in nome.lower() or MARCA.encode() in dados.lower())

    def test_no_mesmo_lote_o_recibo_trocado_nao_traz_o_outro_nome(self):
        recibo = self.enviar('Relato_da_fonte_Zefa_Ficticia (1).txt', 'Relato_da_fonte_Zefa_Ficticia.txt')
        doc = self.documento()
        self.assertEqual({a['documento_id'] for a in recibo['arquivos']}, {doc['id']})  # um documento, duas linhas
        self.proteger(doc['id'])
        trocado = json.dumps(fonte_protegida.ocultar(self.root, 'alpha', recibo), ensure_ascii=False)
        self.assertNotIn(MARCA, trocado.lower())
        self.assertEqual([a['nome_recebido'] for a in json.loads(trocado)['arquivos']], [fonte_protegida.rotulo(doc['id'])] * 2)

    def test_os_nomes_de_cada_recibo_sao_lidos_uma_vez_por_sha256(self):
        # R2 da Coruja na 7fc72eb9: a troca lia todos os recibos a cada resposta. Guardados pelo SHA-256 que o manifesto traz;
        # recibo regravado (outro SHA-256 no manifesto) é chave nova e é lido de novo.
        from unittest import mock
        recibo = self.enviar('Relato_da_fonte_Zefa_Ficticia (1).txt', 'Relato_da_fonte_Zefa_Ficticia.txt')
        doc = self.documento()
        self.proteger(doc['id'])
        fonte_protegida._NOMES_POR_RECIBO.clear()
        lidos = []
        # Cada recibo é lido em bytes uma vez só, e deles saem os nomes e o hash (desenho da Tranca na c3583cac): conta-se a
        # leitura dos bytes (comum._ler_bytes), não mais a do ler_json.
        import comum
        original = comum._ler_bytes

        def contar(caminho):
            if Path(caminho).name == 'recibo.json':
                lidos.append(Path(caminho))
            return original(caminho)
        recibos = len(ler_json(self.root / 'casos/alpha/manifesto.json')['registros_cadastro'])
        with mock.patch.object(comum, '_ler_bytes', contar):
            for _ in range(3):
                self.assertNotIn(MARCA, json.dumps(fonte_protegida.ocultar(self.root, 'alpha', recibo), ensure_ascii=False).lower())
            self.assertEqual(len(lidos), recibos, 'cada recibo, lido uma vez em três respostas')
            # Invalidação: o manifesto passa a registrar outro SHA-256 para o recibo (regravado com mais um nome).
            manifesto_arq = self.root / 'casos/alpha/manifesto.json'
            manifesto = ler_json(manifesto_arq)
            registro = manifesto['registros_cadastro'][-1]
            caminho = self.root / registro['arquivo']
            dados = ler_json(caminho)
            dados['arquivos'].append({**dados['arquivos'][0], 'nome_recebido': 'Outro_nome_Zefa_regravado.txt'})
            caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding='utf-8')
            registro['sha256'] = 'f' * 64
            manifesto_arq.write_text(json.dumps(manifesto, ensure_ascii=False), encoding='utf-8')
            texto = json.dumps(fonte_protegida.ocultar(self.root, 'alpha', {'n': 'Outro_nome_Zefa_regravado.txt'}), ensure_ascii=False)
            self.assertEqual(lidos[recibos:], [caminho], 'o SHA-256 novo faz ler de novo só esse recibo')
            self.assertNotIn(MARCA, texto.lower())

    def test_recibo_fora_do_formato_fica_de_fora_sem_quebrar_a_resposta(self):
        # N2 da Coruja na 7fc72eb9: recibo que se lê, mas com «arquivos» que não é lista ou documento_id que não é texto, levantava
        # TypeError e toda resposta da apuração falhava. Agora fica de fora, como o recibo que não se lê.
        self.enviar('Relato_da_fonte_Zefa_Ficticia.txt')
        self.proteger(self.documento()['id'])
        caminho = self.root / ler_json(self.root / 'casos/alpha/manifesto.json')['registros_cadastro'][-1]['arquivo']
        for estragado in ({'arquivos': {'x': 1}}, {'arquivos': [{'documento_id': ['D001'], 'nome_recebido': 'x'}]}, ['lista'],
                          {'arquivos': [None, 3, {'documento_id': None}]}):
            with self.subTest(estragado=estragado):
                caminho.write_text(json.dumps(estragado), encoding='utf-8')
                fonte_protegida._NOMES_POR_RECIBO.clear()
                self.assertEqual(fonte_protegida.ocultar(self.root, 'alpha', {'n': 'público'}), {'n': 'público'})

    def test_no_mesmo_lote_a_exportacao_nao_traz_o_outro_nome(self):
        self.enviar('Relato_da_fonte_Zefa_Ficticia (1).txt', 'Relato_da_fonte_Zefa_Ficticia.txt')
        self.proteger(self.documento()['id'])
        conteudo = self.exportado()
        self.assertTrue(any(nome.endswith('recibo.json') for nome in conteudo))
        self.assertEqual(self.com_a_marca(conteudo), [])

    def test_reenviado_com_outro_nome_num_lote_seguinte(self):
        self.enviar('Relato_da_fonte_Zefa_Ficticia.txt')
        segundo = self.enviar('copia_do_relato_Zefa.txt')
        self.assertEqual(segundo['arquivos'][0]['estado'], 'duplicado')
        self.proteger(self.documento()['id'])
        self.assertNotIn(MARCA, json.dumps(fonte_protegida.ocultar(self.root, 'alpha', segundo), ensure_ascii=False).lower())
        self.assertEqual(self.com_a_marca(self.exportado()), [])

    def test_o_nome_de_um_documento_nao_protegido_fica(self):
        recibo = self.enviar('Relato_da_fonte_Zefa_Ficticia (1).txt', 'Relato_da_fonte_Zefa_Ficticia.txt')
        self.assertEqual(fonte_protegida.ocultar(self.root, 'alpha', recibo), recibo)


if __name__ == '__main__':
    unittest.main()
