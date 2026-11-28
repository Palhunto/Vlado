"""O nome recebido de um documento de fonte protegida não aparece para ninguém (P56; Coruja sobre o D1(a)).

Marca D001 como protegido e percorre as leituras que apresentam documentos (inventário, caderno, notas, busca, seletor, retomada, diligências, LAI,
dossiê, exportação, o acervo da conversa e o que vai ao modelo): em nenhuma resposta aparece o nome recebido nem o nome do arquivo. O documento
que não é protegido continua com o nome. Sem modelo e sem rede.
"""
import json
from pathlib import Path
import sys
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apuracao
import caderno
import codex_apuracao
import continuidade
import exportar_apuracao
import fonte_protegida
import interface_pesquisa
import origens
from test_dossie import Base, CONTA

OPERACOES = [
    ('inventario', {}), ('analises', {}), ('apuracao-listar', {}), ('apuracao-notas', {}), ('caderno-documentos', {}), ('caderno-listar', {}),
    ('diligencias-listar', {}), ('evidencia-buscar', {'origem': 'tudo', 'texto': '', 'limite': 50}), ('evidencia-buscar', {'origem': 'caderno', 'texto': '', 'limite': 50}),
    ('evidencia-buscar', {'origem': 'ia', 'texto': '', 'limite': 50}), ('hipoteses-quadro', {}), ('mapa-ver', {}), ('linha-tempo-listar', {}),
    ('tabelas-listar', {}), ('sugestoes-listar', {'quadro': 'mapa'}), ('entrevistas-listar', {}), ('lai-listar', {}), ('publicacao-listar', {}),
    ('origem-listar', {}), ('ocr-listar', {}), ('outro-lado-listar', {}), ('redacao-listar', {}), ('redacao-pendencias', {}), ('dossie-geracoes', {}),
    ('buscar', {'rodada': 'R001', 'termo': 'valor'}), ('ler', {'rodada': 'R001'}), ('cobertura', {'rodada': 'R001'}),
]


class Varredura(Base):
    def setUp(self):
        super().setUp()
        self.doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        self.nome = self.doc['nome_recebido']
        self.arquivo = Path(caderno.contexto(self.root, 'alpha')[0]['manifesto']['documentos'][0]['arquivo']).name
        # Antes de protegerem o documento, o nome entra em nota do caderno, na busca e na conversa: o que está guardado também se esconde.
        docs = caderno.documentos(self.root, 'alpha')
        self.nota = caderno.salvar(self.root, {
            'caso': 'alpha', 'origem_id': docs['origem_id'], 'documento_id': 'D001', 'documento_sha256': self.doc['sha256'], 'pagina_pdf': None,
            'localizador': 'Linha 1', 'trecho': 'A fonte declara valor 12.', 'titulo': 'Trecho do documento', 'anotacao': '', 'autor': 'Ana Lima',
            'tipo': 'trecho', 'transcricao_manual': False, 'requisicao_id': uuid.uuid4().hex})
        self.assertIn(self.nome, json.dumps(caderno.documentos(self.root, 'alpha')), 'antes de proteger o nome aparece')
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': 'D001',
                                      'documento_sha256': self.doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)

    def sem_nome(self, resposta, onde):
        texto = json.dumps(resposta, ensure_ascii=False, default=str)
        self.assertNotIn(self.nome, texto, f'{onde}: o nome recebido apareceu')
        self.assertNotIn(self.arquivo, texto, f'{onde}: o nome do arquivo apareceu')

    def test_nenhuma_leitura_traz_o_nome_recebido_nem_o_nome_do_arquivo(self):
        respondidas = []
        for operacao, extra in OPERACOES:
            try:
                resposta = interface_pesquisa.executar(self.root, operacao, {'caso': 'alpha', **extra})
            except ValueError:
                continue  # nem toda leitura serve a esta apuração de teste: o que responde é o que se confere
            respondidas.append(operacao)
            self.sem_nome(resposta, operacao)
        for operacao in ('inventario', 'caderno-documentos', 'caderno-listar', 'apuracao-notas', 'evidencia-buscar', 'origem-listar', 'redacao-listar', 'dossie-geracoes'):
            self.assertIn(operacao, respondidas, f'{operacao} tem de responder nesta apuração de teste')

    def test_o_inventario_do_caderno_mostra_o_nome_publico_e_o_documento_nao_protegido_continua_com_o_nome(self):
        resposta = interface_pesquisa.executar(self.root, 'caderno-documentos', {'caso': 'alpha'})
        por_id = {d['documento_id']: d for d in resposta['documentos']}
        self.assertEqual(por_id['D001']['nome_recebido'], 'Documento de fonte protegida D001')
        outros = [d for i, d in por_id.items() if i != 'D001']
        if outros:
            self.assertTrue(all(d['nome_recebido'] != fonte_protegida.rotulo(d['documento_id']) for d in outros))

    def test_a_nota_do_caderno_guardada_com_o_nome_sai_sem_ele(self):
        notas = interface_pesquisa.executar(self.root, 'caderno-listar', {'caso': 'alpha'})
        self.sem_nome(notas, 'caderno-listar')
        detalhe = interface_pesquisa.executar(self.root, 'caderno-detalhe', {'caso': 'alpha', 'registro_id': self.nota['registro']['id'], 'sha256': self.nota['sha256']})
        self.sem_nome(detalhe, 'caderno-detalhe')
        self.assertIn('Documento de fonte protegida D001', json.dumps(detalhe, ensure_ascii=False))

    def test_a_retomada_a_exportacao_e_a_lai_nao_trazem_o_nome(self):
        self.sem_nome(fonte_protegida.ocultar(self.root, 'alpha', continuidade.executar_resumo(self.root, {'caso': 'alpha'}, None, lambda caso: [])), 'continuidade-resumo')
        estado = fonte_protegida.ocultar(self.root, 'alpha', apuracao.listar(self.root, 'alpha'))
        for formato in ('md', 'csv', 'json'):
            try:
                conteudo, _ = exportar_apuracao.exportar(estado, formato)
            except ValueError:
                continue
            self.sem_nome(conteudo.decode('utf-8', 'replace') if isinstance(conteudo, bytes) else conteudo, f'exportação {formato}')

    def test_o_acervo_e_o_que_vai_ao_modelo_levam_o_nome_publico(self):
        origem, _ = caderno.contexto(self.root, 'alpha')
        conversas = codex_apuracao.Conversas.__new__(codex_apuracao.Conversas)
        conversas.root = self.root
        acervo = conversas._apresentacao(origem['manifesto'])
        self.sem_nome(acervo, 'acervo da conversa')
        self.assertEqual(next(d for d in acervo['documentos'] if d['id'] == 'D001')['nome_recebido'], 'Documento de fonte protegida D001')
        recibo = fonte_protegida.ocultar_campos_de_nome(self.root, 'alpha', {'fontes': [{'documento_id': 'D001', 'nome_documento': self.nome,
                                                                                         'original': 'entradas/' + origem['manifesto']['documentos'][0]['arquivo']}]})
        self.assertEqual(recibo['fontes'][0]['nome_documento'], 'Documento de fonte protegida D001')
        self.assertTrue(recibo['fontes'][0]['original'].startswith('entradas/'), 'o caminho que o corpus congelado confere não muda')

    def test_a_regra_unica_de_nome_publico(self):
        self.assertEqual(origens.nome_publico(self.root, 'alpha', 'D001', self.nome), 'Documento de fonte protegida D001')
        self.assertEqual(origens.nome_publico(self.root, 'alpha', 'D002', 'outro.txt'), 'outro.txt')
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({'D001'}))
        self.assertEqual(fonte_protegida.protegidos(self.root, 'inexistente'), frozenset())
        self.assertEqual(fonte_protegida.ocultar(self.root, None, {'a': self.nome}), {'a': self.nome}, 'sem apuração não há o que esconder')

    def test_o_nome_continua_so_no_manifesto_congelado(self):
        origem, _ = caderno.contexto(self.root, 'alpha')
        self.assertEqual(origem['manifesto']['documentos'][0]['nome_recebido'], self.nome, 'o manifesto não muda')


if __name__ == '__main__':
    unittest.main()
